-- HUNT records are separate from applications. Search snippets are not evidence.
-- Unicode control and format characters are not meaningful audit reasons and can
-- visually spoof a sourced title. Keep this check at the database boundary: the
-- authenticated RPCs are callable independently of the application server.
-- PostgreSQL text cannot contain U+0000. Ranges cover Unicode Cc/Cf characters.
CREATE FUNCTION talent_private.hunt_has_forbidden_controls(p_value text) RETURNS boolean
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $function$
  SELECT p_value ~ U&'[\0001-\001F\007F-\009F\00AD\0600-\0605\061C\06DD\070F\0890-\0891\08E2\180E\200B-\200F\202A-\202E\2060-\2064\2066-\206F\FEFF\FFF9-\FFFB\+0110BD\+0110CD\+013430-\+01343F\+01BCA0-\+01BCA3\+01D173-\+01D17A\+0E0001\+0E0020-\+0E007F]'
$function$;
REVOKE ALL ON FUNCTION talent_private.hunt_has_forbidden_controls(text) FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE public.talent_hunt_candidates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
    source_url text NOT NULL CHECK (source_url ~ '^https://www\.linkedin\.com/in/[a-z0-9][a-z0-9_-]{0,99}/$'),
    source_title text NOT NULL CHECK (char_length(btrim(source_title)) BETWEEN 1 AND 200
        AND source_title !~ '[@]' AND NOT talent_private.hunt_has_forbidden_controls(source_title) AND source_title ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'),
    source_provider text NOT NULL CHECK (source_provider = 'recruiter_submitted'),
    status text NOT NULL DEFAULT 'Hunted' CHECK (status IN ('Hunted','Under Review','Interview','Shortlist','Offer','Hired','Rejected')),
    linked_application_id uuid REFERENCES public.talent_applications(id) ON DELETE RESTRICT,
    link_revision bigint NOT NULL DEFAULT 0 CHECK (link_revision BETWEEN 0 AND 9007199254740991),
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (job_id, source_url)
);
CREATE INDEX hunt_candidates_job_idx ON public.talent_hunt_candidates(job_id, created_at DESC, id DESC);
CREATE TABLE public.talent_hunt_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    candidate_id uuid NOT NULL REFERENCES public.talent_hunt_candidates(id) ON DELETE RESTRICT,
    actor_id uuid NOT NULL,
    action text NOT NULL CHECK (action IN ('stage','link_application')),
    previous_value text, updated_value text,
    reason text NOT NULL CHECK (char_length(reason) <= 1000 AND NOT talent_private.hunt_has_forbidden_controls(reason) AND reason ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX hunt_events_candidate_idx ON public.talent_hunt_events(candidate_id,id DESC);
ALTER TABLE public.talent_hunt_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.talent_hunt_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.talent_hunt_candidates, public.talent_hunt_events FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON SEQUENCE public.talent_hunt_events_id_seq FROM PUBLIC, anon, authenticated, service_role;

-- All operations lock an active session and the owned active requisition.
CREATE FUNCTION talent_private.lock_hunt_job(p_client_id uuid, p_job_id uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actor uuid;
BEGIN
  actor := talent_private.lock_candidate_review_actor();
  PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id
    AND r.owner_id=actor AND r.status='Active' FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
  RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_hunt_job(uuid,uuid) FROM PUBLIC, anon, authenticated, service_role;

-- A single transaction lock makes the rolling budget shared across all API
-- workers and replicas. It is held only during this RPC, never a provider call.
-- At most 30 successful reservations can exist; expired rows are pruned on use.
CREATE TABLE talent_private.hunt_search_quota (
    actor_id uuid NOT NULL,
    reserved_at timestamptz NOT NULL
);
REVOKE ALL ON talent_private.hunt_search_quota FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION public.consume_hunt_search_quota(p_client_id uuid, p_job_id uuid)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  actor uuid; checked_at timestamptz;
  actor_count bigint; global_count bigint; actor_oldest timestamptz; global_oldest timestamptz;
  actor_retry integer := 0; global_retry integer := 0;
BEGIN
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  PERFORM pg_advisory_xact_lock(1786089476, 1213546068);
  checked_at := clock_timestamp();
  DELETE FROM talent_private.hunt_search_quota WHERE reserved_at <= checked_at - interval '60 seconds';
  SELECT count(*) FILTER (WHERE actor_id=actor), count(*),
         min(reserved_at) FILTER (WHERE actor_id=actor), min(reserved_at)
    INTO actor_count, global_count, actor_oldest, global_oldest FROM talent_private.hunt_search_quota;
  IF actor_count >= 5 THEN
    actor_retry := least(60, greatest(1, ceil(extract(epoch FROM (actor_oldest + interval '60 seconds' - checked_at)))::integer));
  END IF;
  IF global_count >= 30 THEN
    global_retry := least(60, greatest(1, ceil(extract(epoch FROM (global_oldest + interval '60 seconds' - checked_at)))::integer));
  END IF;
  IF actor_retry > 0 OR global_retry > 0 THEN RETURN greatest(actor_retry, global_retry); END IF;
  INSERT INTO talent_private.hunt_search_quota(actor_id,reserved_at) VALUES(actor,checked_at);
  RETURN 0;
END $$;
REVOKE ALL ON FUNCTION public.consume_hunt_search_quota(uuid,uuid) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.consume_hunt_search_quota(uuid,uuid) TO authenticated;

CREATE FUNCTION public.list_hunt_candidates(p_client_id uuid, p_job_id uuid, p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean;
BEGIN
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset < 0 OR p_offset > 1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.created_at DESC,x.id DESC),'[]'::jsonb) INTO items
  FROM (SELECT id,job_id,source_url,source_title,source_provider,status,linked_application_id,link_revision,created_by,created_at
        FROM public.talent_hunt_candidates WHERE job_id=p_job_id ORDER BY created_at DESC,id DESC LIMIT 25 OFFSET p_offset) x;
  SELECT EXISTS(SELECT 1 FROM public.talent_hunt_candidates WHERE job_id=p_job_id ORDER BY created_at DESC,id DESC OFFSET p_offset+25 LIMIT 1) INTO more;
  RETURN jsonb_build_object('candidates',items,'has_more',more);
END $$;

CREATE FUNCTION public.save_hunt_candidate(p_client_id uuid,p_job_id uuid,p_source_url text,p_source_title text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actor uuid; c public.talent_hunt_candidates%ROWTYPE; inserted boolean := false;
BEGIN
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_source_url IS NULL OR p_source_url !~ '^https://www\.linkedin\.com/in/[a-z0-9][a-z0-9_-]{0,99}/$'
     OR p_source_title IS NULL OR char_length(btrim(p_source_title)) NOT BETWEEN 1 AND 200
     OR p_source_title ~ '[@]' OR talent_private.hunt_has_forbidden_controls(p_source_title) OR p_source_title !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'
     THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid profile.'; END IF;
  INSERT INTO public.talent_hunt_candidates(job_id,source_url,source_title,source_provider,created_by)
    VALUES(p_job_id,p_source_url,btrim(p_source_title),'recruiter_submitted',actor)
    ON CONFLICT(job_id,source_url) DO NOTHING RETURNING * INTO c;
  inserted := FOUND;
  IF NOT inserted THEN SELECT * INTO c FROM public.talent_hunt_candidates WHERE job_id=p_job_id AND source_url=p_source_url; END IF;
  RETURN jsonb_build_object('candidate',to_jsonb(c),'created',inserted);
END $$;

CREATE FUNCTION public.get_hunt_history(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean;
BEGIN
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset < 0 OR p_offset > 1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.id DESC),'[]'::jsonb) INTO items
    FROM (SELECT id,action,previous_value,updated_value,reason,actor_id,created_at FROM public.talent_hunt_events
          WHERE candidate_id=p_candidate_id ORDER BY id DESC LIMIT 50 OFFSET p_offset) x;
  SELECT EXISTS(SELECT 1 FROM public.talent_hunt_events WHERE candidate_id=p_candidate_id ORDER BY id DESC OFFSET p_offset+50 LIMIT 1) INTO more;
  RETURN jsonb_build_object('events',items,'has_more',more);
END $$;

CREATE FUNCTION public.change_hunt_stage(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_expected_stage text,p_new_stage text,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actor uuid; old_stage text; event_id bigint;
BEGIN
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_expected_stage IS NULL OR p_new_stage IS NULL OR p_reason IS NULL OR char_length(p_reason)>1000
     OR talent_private.hunt_has_forbidden_controls(p_reason) OR p_reason !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'
     THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage request.'; END IF;
  SELECT status INTO old_stage FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  IF old_stage IS DISTINCT FROM p_expected_stage THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate changed; reload.'; END IF;
  IF NOT ((old_stage='Hunted' AND p_new_stage IN ('Under Review','Rejected'))
       OR (old_stage='Under Review' AND p_new_stage IN ('Interview','Rejected'))
       OR (old_stage='Interview' AND p_new_stage IN ('Shortlist','Rejected'))
       OR (old_stage='Shortlist' AND p_new_stage IN ('Offer','Rejected'))
       OR (old_stage='Offer' AND p_new_stage IN ('Hired','Rejected'))) THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Invalid stage transition.'; END IF;
  UPDATE public.talent_hunt_candidates SET status=p_new_stage WHERE id=p_candidate_id;
  INSERT INTO public.talent_hunt_events(candidate_id,actor_id,action,previous_value,updated_value,reason)
  VALUES(p_candidate_id,actor,'stage',old_stage,p_new_stage,btrim(p_reason)) RETURNING id INTO event_id;
  RETURN jsonb_build_object('stage',p_new_stage,'event_id',event_id);
END $$;

CREATE FUNCTION public.link_hunt_application(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_expected_application_id uuid,p_expected_link_revision bigint,p_application_id uuid,p_reason text,p_confirmed_same_person boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE actor uuid; old_id uuid; old_revision bigint; event_id bigint;
BEGIN
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF (p_application_id IS NOT NULL AND p_confirmed_same_person IS DISTINCT FROM true)
     OR p_expected_link_revision IS NULL OR p_expected_link_revision < 0 OR p_reason IS NULL OR char_length(p_reason)>1000 OR talent_private.hunt_has_forbidden_controls(p_reason) OR p_reason !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'
     THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid link request.'; END IF;
  SELECT linked_application_id,link_revision INTO old_id,old_revision FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  IF old_id IS DISTINCT FROM p_expected_application_id OR old_revision IS DISTINCT FROM p_expected_link_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate changed; reload.'; END IF;
  IF old_id IS NOT DISTINCT FROM p_application_id THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Link unchanged.'; END IF;
  IF p_application_id IS NOT NULL THEN
    PERFORM 1 FROM public.talent_applications WHERE id=p_application_id AND job_id=p_job_id FOR SHARE;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Application unavailable.'; END IF;
  END IF;
  UPDATE public.talent_hunt_candidates SET linked_application_id=p_application_id,link_revision=old_revision+1 WHERE id=p_candidate_id;
  INSERT INTO public.talent_hunt_events(candidate_id,actor_id,action,previous_value,updated_value,reason)
  VALUES(p_candidate_id,actor,'link_application',old_id::text,p_application_id::text,btrim(p_reason)) RETURNING id INTO event_id;
  RETURN jsonb_build_object('linked_application_id',p_application_id,'link_revision',old_revision+1,'event_id',event_id);
END $$;

REVOKE ALL ON FUNCTION public.list_hunt_candidates(uuid,uuid,integer), public.save_hunt_candidate(uuid,uuid,text,text),
 public.get_hunt_history(uuid,uuid,uuid,integer), public.change_hunt_stage(uuid,uuid,uuid,text,text,text),
 public.link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.list_hunt_candidates(uuid,uuid,integer), public.save_hunt_candidate(uuid,uuid,text,text),
 public.get_hunt_history(uuid,uuid,uuid,integer), public.change_hunt_stage(uuid,uuid,uuid,text,text,text),
 public.link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean) TO authenticated;
