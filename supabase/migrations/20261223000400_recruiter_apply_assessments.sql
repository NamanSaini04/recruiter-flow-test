-- Opt-in API orchestration for APPLY. Existing assessment tables and the
-- service-only save function retain their grants and source validation.
-- A request identifier is a permanent, owner-bound idempotency key.
-- Validate the backend's service credential before any paid dispatch. The
-- gate remains authoritative even when the key is valid.
CREATE FUNCTION public.check_recruiter_assessment_service() RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM talent_private.require_assessment_dev_enabled();
    RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.check_recruiter_assessment_service() FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.check_recruiter_assessment_service() TO service_role;

CREATE TABLE talent_private.apply_assessment_requests (
    request_id uuid PRIMARY KEY,
    client_id uuid NOT NULL,
    job_id uuid NOT NULL,
    application_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    session_id uuid NOT NULL,
    competency_revision integer NOT NULL,
    screening_revision integer NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','completed','failed')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz
);
CREATE UNIQUE INDEX apply_assessment_one_pending
    ON talent_private.apply_assessment_requests(application_id) WHERE state='pending';
REVOKE ALL ON talent_private.apply_assessment_requests FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.reserve_recruiter_application_assessment(
    p_client_id uuid, p_job_id uuid, p_application_id uuid, p_request_id uuid,
    p_expected_competency_revision integer, p_expected_screening_revision integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    actor uuid; sid uuid; context_row record; old talent_private.apply_assessment_requests%ROWTYPE;
    now_time timestamptz; actor_count bigint; global_count bigint;
BEGIN
    PERFORM talent_private.require_assessment_dev_enabled();
    actor := talent_private.lock_candidate_review_actor();
    sid := (auth.jwt()->>'session_id')::uuid;
    IF p_client_id IS NULL OR p_job_id IS NULL OR p_application_id IS NULL OR p_request_id IS NULL
       OR p_expected_competency_revision IS NULL OR p_expected_competency_revision < 0
       OR p_expected_screening_revision IS NULL OR p_expected_screening_revision < 1 THEN
        RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assessment request.';
    END IF;
    -- Serialize requests per application before examining any request state.
    PERFORM 1 FROM public.talent_applications a JOIN public.talent_roles r ON r.id=a.job_id
      WHERE a.id=p_application_id AND a.job_id=p_job_id AND r.client_id=p_client_id
        AND r.owner_id=actor AND r.status='Active' FOR UPDATE OF a FOR SHARE OF r;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Application unavailable.'; END IF;
    SELECT c.competency_revision,c.screening_revision,a.screening_revision AS submitted_revision INTO context_row
      FROM public.talent_application_assessment_contexts c JOIN public.talent_applications a ON a.id=c.application_id
      WHERE c.application_id=p_application_id FOR SHARE OF c;
    IF NOT FOUND OR context_row.competency_revision IS DISTINCT FROM p_expected_competency_revision
       OR context_row.screening_revision IS DISTINCT FROM p_expected_screening_revision
       OR context_row.screening_revision IS DISTINCT FROM context_row.submitted_revision THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment context unavailable or changed.';
    END IF;
    SELECT * INTO old FROM talent_private.apply_assessment_requests WHERE request_id=p_request_id FOR UPDATE;
    IF FOUND THEN
      IF old.actor_id<>actor OR old.client_id<>p_client_id OR old.job_id<>p_job_id
         OR old.application_id<>p_application_id OR old.competency_revision<>p_expected_competency_revision
         OR old.screening_revision<>p_expected_screening_revision THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request identifier conflict.';
      END IF;
      RETURN jsonb_build_object('state',CASE WHEN old.state='completed' THEN 'complete'
                                WHEN old.state='failed' THEN 'failed'
                                ELSE 'pending' END,
                                'assessment_id',CASE WHEN old.state='completed' THEN p_request_id ELSE NULL END);
    END IF;
    -- Do not reclaim an uncertain request by age: a timed-out provider call
    -- can still be running. Pending blocks until a confirmed finalization or
    -- a safely recorded pre-dispatch failure.
    IF EXISTS(SELECT 1 FROM talent_private.apply_assessment_requests WHERE application_id=p_application_id AND state='pending') THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment generation already in progress.';
    END IF;
    -- Shared across APPLY and HUNT, all workers and replicas on this database.
    PERFORM pg_advisory_xact_lock(1786089476,1213546069);
    -- A different application can acquire its row lock while this request ID
    -- is still uncommitted. Recheck after serialization, before the quota
    -- check, so a committed conflicting ID always produces a conflict.
    IF EXISTS(SELECT 1 FROM talent_private.apply_assessment_requests WHERE request_id=p_request_id) THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request identifier conflict.';
    END IF;
    now_time := clock_timestamp();
    DELETE FROM talent_private.assessment_generation_quota WHERE reserved_at <= now_time-interval '60 seconds';
    SELECT count(*) FILTER (WHERE actor_id=actor),count(*) INTO actor_count,global_count
      FROM talent_private.assessment_generation_quota;
    IF actor_count>=3 OR global_count>=10 THEN
        RAISE SQLSTATE 'PT429' USING MESSAGE='Assessment capacity temporarily unavailable.';
    END IF;
    INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at) VALUES(actor,now_time);
    INSERT INTO talent_private.apply_assessment_requests(request_id,client_id,job_id,application_id,actor_id,session_id,
      competency_revision,screening_revision,state)
      VALUES(p_request_id,p_client_id,p_job_id,p_application_id,actor,sid,
      p_expected_competency_revision,p_expected_screening_revision,'pending')
      ON CONFLICT(request_id) DO NOTHING RETURNING * INTO old;
    IF NOT FOUND THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request identifier conflict.';
    END IF;
    RETURN jsonb_build_object('state','created','assessment_id',NULL);
END $$;
REVOKE ALL ON FUNCTION public.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer)
 FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer) TO authenticated;

-- Only the backend service role can finalize; the existing saver checks the
-- session, ownership, captured context and deterministic database score.
CREATE FUNCTION public.finalize_recruiter_application_assessment(
    p_assessment_id uuid, p_client_id uuid, p_job_id uuid, p_application_id uuid,
    p_recruiter_id uuid, p_session_id uuid, p_expected_competency_revision integer,
    p_expected_screening_revision integer, p_model_id text, p_rubric_version text,
    p_assessment_result jsonb, p_cv_text_available boolean
) RETURNS SETOF public.talent_application_assessments
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE req talent_private.apply_assessment_requests%ROWTYPE; saved public.talent_application_assessments%ROWTYPE;
BEGIN
    PERFORM talent_private.require_assessment_dev_enabled();
    PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=p_recruiter_id
      AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session expired or invalid.'; END IF;
    PERFORM 1 FROM public.talent_applications a JOIN public.talent_roles r ON r.id=a.job_id
      WHERE a.id=p_application_id AND a.job_id=p_job_id AND r.client_id=p_client_id
        AND r.owner_id=p_recruiter_id AND r.status='Active' FOR UPDATE OF a FOR SHARE OF r;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Application unavailable.'; END IF;
    SELECT * INTO req FROM talent_private.apply_assessment_requests WHERE request_id=p_assessment_id FOR UPDATE;
    IF NOT FOUND OR req.actor_id IS DISTINCT FROM p_recruiter_id OR req.session_id IS DISTINCT FROM p_session_id
       OR req.client_id IS DISTINCT FROM p_client_id OR req.job_id IS DISTINCT FROM p_job_id
       OR req.application_id IS DISTINCT FROM p_application_id
       OR req.competency_revision IS DISTINCT FROM p_expected_competency_revision
       OR req.screening_revision IS DISTINCT FROM p_expected_screening_revision
       OR req.state NOT IN ('pending','completed') THEN
        RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment reservation unavailable.';
    END IF;
    SELECT * INTO STRICT saved FROM public.save_application_assessment(
      p_assessment_id,p_client_id,p_job_id,p_application_id,p_recruiter_id,p_session_id,
      p_expected_competency_revision,p_expected_screening_revision,p_model_id,p_rubric_version,
      p_assessment_result,p_cv_text_available);
    IF req.state='pending' THEN
      UPDATE talent_private.apply_assessment_requests SET state='completed',completed_at=clock_timestamp()
        WHERE request_id=p_assessment_id;
    END IF;
    RETURN NEXT saved;
END $$;
REVOKE ALL ON FUNCTION public.finalize_recruiter_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean)
 FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.finalize_recruiter_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean) TO service_role;

CREATE FUNCTION public.fail_recruiter_application_assessment(p_request_id uuid,p_recruiter_id uuid,p_session_id uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE req talent_private.apply_assessment_requests%ROWTYPE;
BEGIN
    PERFORM talent_private.require_assessment_dev_enabled();
    PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=p_recruiter_id
      AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session expired or invalid.'; END IF;
    SELECT * INTO req FROM talent_private.apply_assessment_requests WHERE request_id=p_request_id;
    IF NOT FOUND OR req.actor_id IS DISTINCT FROM p_recruiter_id OR req.session_id IS DISTINCT FROM p_session_id THEN
      RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment request unavailable.';
    END IF;
    PERFORM 1 FROM public.talent_applications a JOIN public.talent_roles r ON r.id=a.job_id
      WHERE a.id=req.application_id AND a.job_id=req.job_id AND r.client_id=req.client_id
        AND r.owner_id=p_recruiter_id AND r.status='Active' FOR UPDATE OF a FOR SHARE OF r;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Application unavailable.'; END IF;
    UPDATE talent_private.apply_assessment_requests SET state='failed',completed_at=clock_timestamp()
      WHERE request_id=p_request_id AND actor_id=p_recruiter_id AND session_id=p_session_id AND state='pending';
    RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION public.fail_recruiter_application_assessment(uuid,uuid,uuid) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.fail_recruiter_application_assessment(uuid,uuid,uuid) TO service_role;

-- Historical metadata is bounded and uses the existing owner/session context.
CREATE FUNCTION public.list_recruiter_application_assessments(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE items jsonb; more boolean;
BEGIN
    PERFORM talent_private.require_assessment_dev_enabled();
    PERFORM talent_private.lock_candidate_review_actor();
    IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
    PERFORM * FROM public.get_application_assessment_context(p_client_id,p_job_id,p_application_id);
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.generated_at DESC,x.assessment_id DESC),'[]'::jsonb) INTO items
      FROM (SELECT id AS assessment_id,generated_at,model_id,rubric_version,overall_score,coverage,generated_by
            FROM public.talent_application_assessments WHERE application_id=p_application_id
            ORDER BY generated_at DESC,id DESC LIMIT 25 OFFSET p_offset) x;
    SELECT EXISTS(SELECT 1 FROM public.talent_application_assessments WHERE application_id=p_application_id
                  ORDER BY generated_at DESC,id DESC OFFSET p_offset+25 LIMIT 1) INTO more;
    RETURN jsonb_build_object('assessments',items,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.list_recruiter_application_assessments(uuid,uuid,uuid,integer) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.list_recruiter_application_assessments(uuid,uuid,uuid,integer) TO authenticated;

CREATE FUNCTION public.get_recruiter_application_assessment_version(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_assessment_id uuid)
RETURNS TABLE(assessment_id uuid,application_id uuid,job_id uuid,competency_revision integer,screening_revision integer,
  model_id text,rubric_version text,assessment_result jsonb,overall_score numeric,coverage numeric,cv_text_available boolean,
  generated_by uuid,generated_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ctx record;
BEGIN
    PERFORM talent_private.require_assessment_dev_enabled();
    PERFORM talent_private.lock_candidate_review_actor();
    SELECT c.* INTO ctx FROM public.get_application_assessment_context(p_client_id,p_job_id,p_application_id) c;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment context unavailable.'; END IF;
    RETURN QUERY SELECT a.id,a.application_id,ctx.job_id,ctx.competency_revision,ctx.screening_revision,
      a.model_id,a.rubric_version,a.assessment_result,a.overall_score,a.coverage,a.cv_text_available,a.generated_by,a.generated_at
      FROM public.talent_application_assessments a WHERE a.id=p_assessment_id AND a.application_id=p_application_id;
END $$;
REVOKE ALL ON FUNCTION public.get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid) TO authenticated;
