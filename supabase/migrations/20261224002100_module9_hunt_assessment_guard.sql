-- Isolated development only. Drain application and worker DB sessions before
-- transactional migration: old invoked function bodies may outlive replacement.
-- Reuse 018's unknown/legacy/enforced HUNT cutover; no new gate is created.
-- This covers four signed-user RPCs only. Service finalize/fail and bulk
-- workers retain existing authorization and recovery semantics.
-- Lock assessment gate before HUNT gate, per-job advisory lock and original
-- owner/session/candidate locks. Never enable remote environments.
ALTER FUNCTION public.get_hunt_assessment(uuid,uuid,uuid,integer,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_hunt_assessment(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_hunt_assessment(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_offset integer DEFAULT 0,p_assessment_id uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.get_hunt_assessment(p_client_id,p_job_id,p_candidate_id,p_offset,p_assessment_id);
END $$;
REVOKE ALL ON FUNCTION public.get_hunt_assessment(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_hunt_assessment(uuid,uuid,uuid,integer,uuid) TO authenticated;

ALTER FUNCTION public.list_hunt_assessments(uuid,uuid,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.list_hunt_assessments(uuid,uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.list_hunt_assessments(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.list_hunt_assessments(p_client_id,p_job_id,p_candidate_id,p_offset);
END $$;
REVOKE ALL ON FUNCTION public.list_hunt_assessments(uuid,uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_hunt_assessments(uuid,uuid,uuid,integer) TO authenticated;

ALTER FUNCTION public.override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.override_hunt_competency_score(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_expected_assessment_id uuid,
 p_competency_name text,p_expected_score integer,p_expected_event_id bigint,p_new_score integer,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.override_hunt_competency_score(p_client_id,p_job_id,p_candidate_id,p_expected_assessment_id,
  p_competency_name,p_expected_score,p_expected_event_id,p_new_score,p_reason);
END $$;
REVOKE ALL ON FUNCTION public.override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) TO authenticated;

ALTER FUNCTION public.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.reserve_hunt_assessment(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_request_id uuid,
 p_evidence_text text,p_evidence_attested boolean,p_not_search_snippet boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.reserve_hunt_assessment(p_client_id,p_job_id,p_candidate_id,p_request_id,p_evidence_text,p_evidence_attested,p_not_search_snippet);
END $$;
REVOKE ALL ON FUNCTION public.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean) TO authenticated;
