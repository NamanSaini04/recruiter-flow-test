-- Apply in one transaction. Isolated development only. The independent gate
-- adds an exact recruiter-grant requirement to the six HUNT RPCs below. The
-- original active owner, input, quota and audit checks remain in force. This
-- does not delegate to non-owners, protect other HUNT/assessment/interview/
-- bulk/shortlist/manager operations, or constitute an RBAC cutover. Never
-- enable this gate on a remote database.
CREATE TABLE talent_private.m9_hunt_rpc_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.m9_hunt_rpc_gate(singleton) VALUES (true);
REVOKE ALL ON talent_private.m9_hunt_rpc_gate FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_guard_hunt_rpc(p_client_id uuid,p_job_id uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE enabled boolean;
BEGIN
 SELECT g.enabled INTO enabled FROM talent_private.m9_hunt_rpc_gate g WHERE g.singleton FOR SHARE;
 IF enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='HUNT unavailable.'; END IF;
 IF enabled THEN
  -- Same key/order as the APPLY guard. When both independent gates are on,
  -- guarded HUNT and APPLY operations serialize for this job through commit.
  -- Other operations, including either path with its gate off, are not
  -- covered by this serialization.
  IF p_job_id IS NOT NULL THEN
   PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734115));
  END IF;
  IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
   RAISE SQLSTATE 'PT404' USING MESSAGE='HUNT unavailable.';
  END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_hunt_rpc(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

ALTER FUNCTION public.consume_hunt_search_quota(uuid,uuid) SET SCHEMA talent_private;
ALTER FUNCTION public.list_hunt_candidates(uuid,uuid,integer) SET SCHEMA talent_private;
ALTER FUNCTION public.save_hunt_candidate(uuid,uuid,text,text) SET SCHEMA talent_private;
ALTER FUNCTION public.get_hunt_history(uuid,uuid,uuid,integer) SET SCHEMA talent_private;
ALTER FUNCTION public.change_hunt_stage(uuid,uuid,uuid,text,text,text) SET SCHEMA talent_private;
ALTER FUNCTION public.link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.consume_hunt_search_quota(uuid,uuid),
 talent_private.list_hunt_candidates(uuid,uuid,integer),talent_private.save_hunt_candidate(uuid,uuid,text,text),
 talent_private.get_hunt_history(uuid,uuid,uuid,integer),talent_private.change_hunt_stage(uuid,uuid,uuid,text,text,text),
 talent_private.link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean)
 FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.consume_hunt_search_quota(p_client_id uuid,p_job_id uuid)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.consume_hunt_search_quota(p_client_id,p_job_id);
END $$;
CREATE FUNCTION public.list_hunt_candidates(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.list_hunt_candidates(p_client_id,p_job_id,p_offset);
END $$;
CREATE FUNCTION public.save_hunt_candidate(p_client_id uuid,p_job_id uuid,p_source_url text,p_source_title text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.save_hunt_candidate(p_client_id,p_job_id,p_source_url,p_source_title);
END $$;
CREATE FUNCTION public.get_hunt_history(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.get_hunt_history(p_client_id,p_job_id,p_candidate_id,p_offset);
END $$;
CREATE FUNCTION public.change_hunt_stage(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_expected_stage text,p_new_stage text,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.change_hunt_stage(p_client_id,p_job_id,p_candidate_id,p_expected_stage,p_new_stage,p_reason);
END $$;
CREATE FUNCTION public.link_hunt_application(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_expected_application_id uuid,p_expected_link_revision bigint,p_application_id uuid,p_reason text,p_confirmed_same_person boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 RETURN talent_private.link_hunt_application(p_client_id,p_job_id,p_candidate_id,p_expected_application_id,p_expected_link_revision,p_application_id,p_reason,p_confirmed_same_person);
END $$;
REVOKE ALL ON FUNCTION public.consume_hunt_search_quota(uuid,uuid), public.list_hunt_candidates(uuid,uuid,integer),
 public.save_hunt_candidate(uuid,uuid,text,text), public.get_hunt_history(uuid,uuid,uuid,integer),
 public.change_hunt_stage(uuid,uuid,uuid,text,text,text), public.link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.consume_hunt_search_quota(uuid,uuid), public.list_hunt_candidates(uuid,uuid,integer),
 public.save_hunt_candidate(uuid,uuid,text,text), public.get_hunt_history(uuid,uuid,uuid,integer),
 public.change_hunt_stage(uuid,uuid,uuid,text,text,text), public.link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean) TO authenticated;
