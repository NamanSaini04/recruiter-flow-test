-- Candidate decisions are made by authenticated recruiters. Existing AI
-- assessments and their evidence remain immutable and separate from overrides.
ALTER TABLE public.talent_applications DROP CONSTRAINT talent_applications_status_check;
ALTER TABLE public.talent_applications ADD CONSTRAINT talent_applications_status_check
    CHECK (status IN ('Applied', 'Screening', 'Under Review', 'Interview', 'Shortlist', 'Offer', 'Hired', 'Rejected'));
REVOKE INSERT, UPDATE, DELETE ON public.talent_applications FROM PUBLIC, anon, authenticated;

CREATE TABLE public.talent_candidate_review_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES public.talent_applications(id) ON DELETE RESTRICT,
    actor_id uuid NOT NULL,
    action text NOT NULL CHECK (action IN ('stage', 'score_override')),
    assessment_id uuid REFERENCES public.talent_application_assessments(id) ON DELETE RESTRICT,
    competency_name text,
    previous_value jsonb NOT NULL,
    updated_value jsonb NOT NULL,
    reason text NOT NULL CHECK (char_length(reason) <= 1000 AND reason ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((action = 'stage' AND assessment_id IS NULL AND competency_name IS NULL)
        OR (action = 'score_override' AND assessment_id IS NOT NULL
            AND char_length(btrim(competency_name)) BETWEEN 1 AND 120))
);
CREATE INDEX candidate_review_events_application_idx
    ON public.talent_candidate_review_events(application_id, id DESC);
CREATE INDEX candidate_review_events_override_idx
    ON public.talent_candidate_review_events(application_id, assessment_id, competency_name, id DESC)
    WHERE action = 'score_override';
ALTER TABLE public.talent_candidate_review_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.talent_candidate_review_events FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON SEQUENCE public.talent_candidate_review_events_id_seq FROM PUBLIC, anon, authenticated, service_role;

-- Take a shared lock on the verified session for the transaction, so a
-- concurrent sign-out cannot be committed before this decision is recorded.
CREATE FUNCTION talent_private.lock_candidate_review_actor() RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_actor uuid; v_session uuid;
BEGIN
    IF talent_private.active_recruiter_session() IS DISTINCT FROM TRUE THEN
        RAISE SQLSTATE 'PT401' USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;
    v_actor := auth.uid();
    v_session := (auth.jwt() ->> 'session_id')::uuid;
    PERFORM 1 FROM auth.sessions s
        WHERE s.id = v_session AND s.user_id = v_actor
          AND (s.not_after IS NULL OR s.not_after > statement_timestamp()) FOR SHARE;
    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT401' USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;
    RETURN v_actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_candidate_review_actor() FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.get_candidate_review(p_client_id uuid, p_job_id uuid, p_application_id uuid,
                                             p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_actor uuid; v_stage text; v_assessment uuid; v_events jsonb; v_overrides jsonb; v_more boolean;
BEGIN
    v_actor := talent_private.lock_candidate_review_actor();
    IF p_client_id IS NULL OR p_job_id IS NULL OR p_application_id IS NULL
       OR p_offset IS NULL OR p_offset < 0 OR p_offset > 1000000 THEN
        RAISE SQLSTATE 'PT422' USING MESSAGE = 'Invalid review request.';
    END IF;
    SELECT a.status INTO v_stage FROM public.talent_applications a
      JOIN public.talent_roles r ON r.id = a.job_id
      WHERE a.id = p_application_id AND a.job_id = p_job_id
        AND r.client_id = p_client_id AND r.owner_id = v_actor AND r.status = 'Active'
      FOR SHARE OF a, r;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE = 'Application unavailable.'; END IF;
    SELECT id INTO v_assessment FROM public.talent_application_assessments
      WHERE application_id = p_application_id ORDER BY generated_at DESC, id DESC LIMIT 1;
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.id DESC), '[]'::jsonb) INTO v_events
      FROM (SELECT id, action, assessment_id, competency_name, previous_value, updated_value, reason, actor_id, created_at
            FROM public.talent_candidate_review_events WHERE application_id = p_application_id
            ORDER BY id DESC LIMIT 50 OFFSET p_offset) x;
    SELECT EXISTS(SELECT 1 FROM public.talent_candidate_review_events
                  WHERE application_id = p_application_id ORDER BY id DESC OFFSET p_offset + 50 LIMIT 1) INTO v_more;
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.competency_name), '[]'::jsonb) INTO v_overrides
      FROM (SELECT DISTINCT ON (competency_name) competency_name, updated_value AS score, id AS event_id
            FROM public.talent_candidate_review_events
            WHERE application_id = p_application_id AND assessment_id = v_assessment AND action = 'score_override'
            ORDER BY competency_name, id DESC) x;
    RETURN jsonb_build_object('application_id', p_application_id, 'job_id', p_job_id, 'stage', v_stage, 'assessment_id', v_assessment,
                              'overrides', v_overrides, 'events', v_events, 'has_more', v_more);
END $$;

CREATE FUNCTION public.change_candidate_stage(p_client_id uuid, p_job_id uuid, p_application_id uuid,
    p_expected_stage text, p_new_stage text, p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_actor uuid; v_stage text; v_event bigint;
BEGIN
    v_actor := talent_private.lock_candidate_review_actor();
    IF p_client_id IS NULL OR p_job_id IS NULL OR p_application_id IS NULL OR p_expected_stage IS NULL
       OR p_new_stage IS NULL OR p_reason IS NULL OR char_length(p_reason) > 1000
       OR p_reason !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]' THEN
        RAISE SQLSTATE 'PT422' USING MESSAGE = 'Invalid stage change.';
    END IF;
    SELECT a.status INTO v_stage FROM public.talent_applications a
      JOIN public.talent_roles r ON r.id = a.job_id
      WHERE a.id = p_application_id AND a.job_id = p_job_id
        AND r.client_id = p_client_id AND r.owner_id = v_actor AND r.status = 'Active'
      FOR UPDATE OF a, r;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE = 'Application unavailable.'; END IF;
    IF v_stage IS DISTINCT FROM p_expected_stage THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Application changed; reload.';
    END IF;
    IF NOT ((v_stage = 'Applied' AND p_new_stage IN ('Screening', 'Rejected'))
        OR (v_stage = 'Screening' AND p_new_stage IN ('Under Review', 'Rejected'))
        OR (v_stage = 'Under Review' AND p_new_stage IN ('Interview', 'Rejected'))
        OR (v_stage = 'Interview' AND p_new_stage IN ('Shortlist', 'Rejected'))
        OR (v_stage = 'Shortlist' AND p_new_stage IN ('Offer', 'Rejected'))
        OR (v_stage = 'Offer' AND p_new_stage IN ('Hired', 'Rejected'))) THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Invalid stage transition.';
    END IF;
    UPDATE public.talent_applications SET status = p_new_stage WHERE id = p_application_id;
    INSERT INTO public.talent_candidate_review_events(application_id, actor_id, action, previous_value, updated_value, reason)
      VALUES (p_application_id, v_actor, 'stage', to_jsonb(v_stage), to_jsonb(p_new_stage), btrim(p_reason)) RETURNING id INTO v_event;
    RETURN jsonb_build_object('stage', p_new_stage, 'event_id', v_event);
END $$;

CREATE FUNCTION public.override_candidate_score(p_client_id uuid, p_job_id uuid, p_application_id uuid,
    p_assessment_id uuid, p_competency_name text, p_expected_score integer, p_expected_event_id bigint, p_new_score integer, p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_actor uuid; v_assessment uuid; v_result jsonb; v_ai_score jsonb; v_previous integer; v_previous_event bigint; v_event bigint;
BEGIN
    v_actor := talent_private.lock_candidate_review_actor();
    IF p_client_id IS NULL OR p_job_id IS NULL OR p_application_id IS NULL OR p_assessment_id IS NULL
       OR p_competency_name IS NULL OR char_length(btrim(p_competency_name)) NOT BETWEEN 1 AND 120
       OR p_new_score IS NULL OR p_new_score NOT BETWEEN 0 AND 100
       OR (p_expected_score IS NOT NULL AND p_expected_score NOT BETWEEN 0 AND 100)
       OR (p_expected_event_id IS NOT NULL AND p_expected_event_id < 1)
       OR p_reason IS NULL OR char_length(p_reason) > 1000
       OR p_reason !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]' THEN
        RAISE SQLSTATE 'PT422' USING MESSAGE = 'Invalid score override.';
    END IF;
    PERFORM 1 FROM public.talent_applications a JOIN public.talent_roles r ON r.id = a.job_id
      WHERE a.id = p_application_id AND a.job_id = p_job_id
        AND r.client_id = p_client_id AND r.owner_id = v_actor AND r.status = 'Active'
      FOR UPDATE OF a, r;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE = 'Application unavailable.'; END IF;
    SELECT id, assessment_result INTO v_assessment, v_result FROM public.talent_application_assessments
      WHERE application_id = p_application_id ORDER BY generated_at DESC, id DESC LIMIT 1;
    IF v_assessment IS DISTINCT FROM p_assessment_id THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Assessment changed; reload.';
    END IF;
    SELECT item -> 'score' INTO v_ai_score FROM jsonb_array_elements(v_result -> 'competencies') item
      WHERE item ->> 'competency_name' = p_competency_name;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT422' USING MESSAGE = 'Unknown competency.'; END IF;
    SELECT (updated_value #>> '{}')::integer, id INTO v_previous, v_previous_event
      FROM public.talent_candidate_review_events
      WHERE application_id = p_application_id AND assessment_id = p_assessment_id
        AND action = 'score_override' AND competency_name = p_competency_name ORDER BY id DESC LIMIT 1;
    IF NOT FOUND THEN v_previous := (v_ai_score #>> '{}')::integer; END IF;
    IF v_previous IS DISTINCT FROM p_expected_score OR v_previous_event IS DISTINCT FROM p_expected_event_id THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Score changed; reload.';
    END IF;
    IF v_previous IS NOT DISTINCT FROM p_new_score THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE = 'Score is unchanged.';
    END IF;
    INSERT INTO public.talent_candidate_review_events(application_id, actor_id, action, assessment_id, competency_name, previous_value, updated_value, reason)
      VALUES (p_application_id, v_actor, 'score_override', p_assessment_id, p_competency_name,
              COALESCE(to_jsonb(v_previous), 'null'::jsonb), to_jsonb(p_new_score), btrim(p_reason)) RETURNING id INTO v_event;
    RETURN jsonb_build_object('assessment_id', p_assessment_id, 'competency_name', p_competency_name,
                              'score', p_new_score, 'event_id', v_event);
END $$;

REVOKE ALL ON FUNCTION public.get_candidate_review(uuid, uuid, uuid, integer) FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION public.change_candidate_stage(uuid, uuid, uuid, text, text, text) FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION public.override_candidate_score(uuid, uuid, uuid, uuid, text, integer, bigint, integer, text) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.get_candidate_review(uuid, uuid, uuid, integer) TO authenticated;
GRANT EXECUTE ON FUNCTION public.change_candidate_stage(uuid, uuid, uuid, text, text, text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.override_candidate_score(uuid, uuid, uuid, uuid, text, integer, bigint, integer, text) TO authenticated;
