-- Apply this migration in one transaction. Isolated development only:
-- optionally require a job-scoped recruiter grant
-- for the three existing APPLY candidate-review RPCs. This is additive: the
-- original owner, active-job, session and input checks remain in force. It
-- does not authorize delegates, protect other APIs/tables, or constitute an
-- RBAC cutover. Never enable this gate on a remote database.
CREATE TABLE talent_private.m9_apply_review_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.m9_apply_review_gate(singleton) VALUES (true);
REVOKE ALL ON talent_private.m9_apply_review_gate FROM PUBLIC,anon,authenticated,service_role;

-- The gate row and the scope/session/grant rows selected by m9_access_check
-- remain share-locked until transaction end, serializing gate closure, account
-- changes, revocation and job reassignment with an in-flight review.
CREATE FUNCTION talent_private.m9_guard_apply_review(p_client_id uuid,p_job_id uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE enabled boolean;
BEGIN
 SELECT g.enabled INTO enabled FROM talent_private.m9_apply_review_gate g WHERE g.singleton FOR SHARE;
 IF enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Candidate review unavailable.'; END IF;
 IF enabled THEN
  -- The legacy review RPCs take application and job row locks in different
  -- modes. Serialize all enabled same-job review transactions before
  -- m9_access_check takes a job SHARE lock. This trades per-job throughput
  -- for a consistent order; it does not serialize different jobs.
  IF p_job_id IS NOT NULL THEN
   PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734115));
  END IF;
  IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
   RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate review unavailable.';
  END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_apply_review(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Keep the original implementations and their owner checks intact, but remove
-- all application-role access to them before exposing the guarded wrappers.
ALTER FUNCTION public.get_candidate_review(uuid,uuid,uuid,integer) SET SCHEMA talent_private;
ALTER FUNCTION public.change_candidate_stage(uuid,uuid,uuid,text,text,text) SET SCHEMA talent_private;
ALTER FUNCTION public.override_candidate_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_candidate_review(uuid,uuid,uuid,integer),
 talent_private.change_candidate_stage(uuid,uuid,uuid,text,text,text),
 talent_private.override_candidate_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text)
 FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.get_candidate_review(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 RETURN talent_private.get_candidate_review(p_client_id,p_job_id,p_application_id,p_offset);
END $$;
CREATE FUNCTION public.change_candidate_stage(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_expected_stage text,p_new_stage text,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 RETURN talent_private.change_candidate_stage(p_client_id,p_job_id,p_application_id,p_expected_stage,p_new_stage,p_reason);
END $$;
CREATE FUNCTION public.override_candidate_score(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_assessment_id uuid,
 p_competency_name text,p_expected_score integer,p_expected_event_id bigint,p_new_score integer,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 RETURN talent_private.override_candidate_score(p_client_id,p_job_id,p_application_id,p_assessment_id,p_competency_name,p_expected_score,p_expected_event_id,p_new_score,p_reason);
END $$;
REVOKE ALL ON FUNCTION public.get_candidate_review(uuid,uuid,uuid,integer),
 public.change_candidate_stage(uuid,uuid,uuid,text,text,text),
 public.override_candidate_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_candidate_review(uuid,uuid,uuid,integer),
 public.change_candidate_stage(uuid,uuid,uuid,text,text,text),
 public.override_candidate_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) TO authenticated;
