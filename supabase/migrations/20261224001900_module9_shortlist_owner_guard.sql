-- Apply as one transaction with all application traffic fully quiesced.
-- Isolated development only; never activate remotely. This covers only the
-- named owner RPCs, not manager, psychometric, assessment or other APIs.
-- Old pre-migration function bodies can outlive replacement, so a full drain
-- before installation is required. No private evidence or snapshots change.
CREATE TABLE talent_private.m9_owner_shortlist_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false, activated boolean NOT NULL DEFAULT false,
 CHECK(NOT enabled OR activated)
);
INSERT INTO talent_private.m9_owner_shortlist_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_owner_shortlist_gate FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_owner_shortlist_gate_transition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF OLD.activated AND NOT NEW.activated THEN RAISE EXCEPTION 'Shortlist enforcement cannot be reset.'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_shortlist_gate_transition() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_owner_shortlist_gate_transition BEFORE UPDATE ON talent_private.m9_owner_shortlist_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_owner_shortlist_gate_transition();
CREATE FUNCTION talent_private.m9_owner_shortlist_gate_no_delete() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN RAISE EXCEPTION 'Shortlist enforcement gate cannot be removed.'; END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_shortlist_gate_no_delete() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_owner_shortlist_gate_no_delete BEFORE DELETE ON talent_private.m9_owner_shortlist_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_owner_shortlist_gate_no_delete();
CREATE TRIGGER m9_owner_shortlist_gate_no_truncate BEFORE TRUNCATE ON talent_private.m9_owner_shortlist_gate FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_owner_shortlist_gate_no_delete();
CREATE FUNCTION talent_private.m9_owner_shortlist_activate() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_owner_shortlist_gate SET enabled=true,activated=true WHERE singleton
$$;
CREATE FUNCTION talent_private.m9_owner_shortlist_pause() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_owner_shortlist_gate SET enabled=false,activated=true WHERE singleton
$$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_shortlist_activate(),talent_private.m9_owner_shortlist_pause() FROM PUBLIC,anon,authenticated,service_role;
-- Lock capture gates before owner and job locks, matching 006 and 017.
CREATE FUNCTION talent_private.m9_owner_shortlist_guard(p_client uuid,p_job uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE active boolean; latched boolean;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 SELECT enabled,activated INTO active,latched FROM talent_private.m9_owner_shortlist_gate WHERE singleton FOR SHARE;
 IF NOT FOUND OR (latched AND NOT active) THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Shortlist unavailable.'; END IF;
 IF NOT active THEN RETURN false; END IF;
 IF p_job IS NOT NULL THEN PERFORM pg_advisory_xact_lock(hashtextextended(p_job::text,734115)); END IF;
 IF public.m9_access_check(p_client,p_job,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Shortlist unavailable.'; END IF;
 PERFORM talent_private.lock_hunt_job(p_client,p_job);
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_shortlist_guard(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
-- Service arguments cannot prove signed-user assurance. Once activated, neither
-- preview nor attestation may execute, including while the owner gate is paused.
CREATE FUNCTION talent_private.m9_owner_shortlist_service_guard() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE latched boolean;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 SELECT activated INTO latched FROM talent_private.m9_owner_shortlist_gate WHERE singleton FOR SHARE;
 IF NOT FOUND OR latched THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Enhanced shortlist capture unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_shortlist_service_guard() FROM PUBLIC,anon,authenticated,service_role;

ALTER FUNCTION public.get_shortlist_draft(uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_shortlist_draft(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_shortlist_draft(p_client_id uuid,p_job_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.get_shortlist_draft(p_client_id,p_job_id);
END $$;
REVOKE ALL ON FUNCTION public.get_shortlist_draft(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_shortlist_draft(uuid,uuid) TO authenticated;

ALTER FUNCTION public.save_shortlist_draft(uuid,uuid,bigint,text,jsonb) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.save_shortlist_draft(uuid,uuid,bigint,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.save_shortlist_draft(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_note text,p_items jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.save_shortlist_draft(p_client_id,p_job_id,p_expected_revision,p_note,p_items);
END $$;
REVOKE ALL ON FUNCTION public.save_shortlist_draft(uuid,uuid,bigint,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.save_shortlist_draft(uuid,uuid,bigint,text,jsonb) TO authenticated;

ALTER FUNCTION public.release_shortlist(uuid,uuid,bigint,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.release_shortlist(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.release_shortlist(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE guarded boolean; interview_enabled boolean; psych_enabled boolean;
BEGIN
 guarded:=talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 IF guarded THEN
  SELECT enabled INTO interview_enabled FROM talent_private.interview_dev_gate WHERE singleton;
  SELECT enabled INTO psych_enabled FROM talent_private.psych_dev_gate WHERE singleton;
  IF interview_enabled IS NULL OR psych_enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Shortlist unavailable.'; END IF;
  -- Replays of existing releases still use the original authorization and
  -- snapshot-gate checks. A pre-cutover attestation cannot authorize a new
  -- enhanced release once the service path is disabled.
  IF (interview_enabled OR psych_enabled) AND NOT EXISTS (
    SELECT 1 FROM talent_private.shortlist_releases s WHERE s.request_id=p_request_id AND s.client_id=p_client_id
     AND s.job_id=p_job_id AND s.actor_id=auth.uid() AND s.draft_revision=p_expected_revision
  ) THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Enhanced shortlist capture unavailable.'; END IF;
 END IF;
 RETURN talent_private.release_shortlist(p_client_id,p_job_id,p_expected_revision,p_request_id);
END $$;
REVOKE ALL ON FUNCTION public.release_shortlist(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.release_shortlist(uuid,uuid,bigint,uuid) TO authenticated;

ALTER FUNCTION public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.reconcile_shortlist_release(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.reconcile_shortlist_release(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.reconcile_shortlist_release(p_client_id,p_job_id,p_expected_revision,p_request_id);
END $$;
REVOKE ALL ON FUNCTION public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) TO authenticated;

ALTER FUNCTION public.list_shortlist_releases(uuid,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.list_shortlist_releases(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.list_shortlist_releases(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.list_shortlist_releases(p_client_id,p_job_id,p_offset);
END $$;
REVOKE ALL ON FUNCTION public.list_shortlist_releases(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_shortlist_releases(uuid,uuid,integer) TO authenticated;

ALTER FUNCTION public.get_shortlist_release(uuid,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_shortlist_release(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_shortlist_release(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.get_shortlist_release(p_client_id,p_job_id,p_version);
END $$;
REVOKE ALL ON FUNCTION public.get_shortlist_release(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_shortlist_release(uuid,uuid,integer) TO authenticated;

ALTER FUNCTION public.get_shortlist_history(uuid,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_shortlist_history(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_shortlist_history(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.get_shortlist_history(p_client_id,p_job_id,p_offset);
END $$;
REVOKE ALL ON FUNCTION public.get_shortlist_history(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_shortlist_history(uuid,uuid,integer) TO authenticated;

ALTER FUNCTION public.get_shortlist_request_result(uuid,uuid,bigint,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_shortlist_request_result(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_shortlist_request_result(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 RETURN talent_private.get_shortlist_request_result(p_client_id,p_job_id,p_expected_revision,p_request_id);
END $$;
REVOKE ALL ON FUNCTION public.get_shortlist_request_result(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_shortlist_request_result(uuid,uuid,bigint,uuid) TO authenticated;

ALTER FUNCTION public.shortlist_capture_capabilities(uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.shortlist_capture_capabilities(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.shortlist_capture_capabilities(p_client_id uuid,p_job_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE guarded boolean; interview_enabled boolean; psych_enabled boolean;
BEGIN
 guarded:=talent_private.m9_owner_shortlist_guard(p_client_id,p_job_id);
 IF guarded THEN
  SELECT enabled INTO interview_enabled FROM talent_private.interview_dev_gate WHERE singleton;
  SELECT enabled INTO psych_enabled FROM talent_private.psych_dev_gate WHERE singleton;
  IF interview_enabled IS NULL OR psych_enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Shortlist unavailable.'; END IF;
  IF interview_enabled OR psych_enabled THEN
   RETURN talent_private.shortlist_capture_capabilities(p_client_id,p_job_id) || jsonb_build_object('guarded_unavailable',true);
  END IF;
 END IF;
 RETURN talent_private.shortlist_capture_capabilities(p_client_id,p_job_id);
END $$;
REVOKE ALL ON FUNCTION public.shortlist_capture_capabilities(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.shortlist_capture_capabilities(uuid,uuid) TO authenticated;

ALTER FUNCTION public.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.shortlist_capture_preflight(p_client_id uuid,p_job_id uuid,p_actor_id uuid,p_session_id uuid,p_expected_revision bigint) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_service_guard();
 RETURN talent_private.shortlist_capture_preflight(p_client_id,p_job_id,p_actor_id,p_session_id,p_expected_revision);
END $$;
REVOKE ALL ON FUNCTION public.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint) TO service_role;

ALTER FUNCTION public.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.shortlist_attest_capture(p_client_id uuid,p_job_id uuid,p_actor_id uuid,p_session_id uuid,p_request_id uuid,p_expected_revision bigint,p_fingerprint jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_shortlist_service_guard();
 RETURN talent_private.shortlist_attest_capture(p_client_id,p_job_id,p_actor_id,p_session_id,p_request_id,p_expected_revision,p_fingerprint);
END $$;
REVOKE ALL ON FUNCTION public.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb) TO service_role;
