-- Isolated development only: apply this entire migration in a single transaction.
-- Explicitly activated owner-interview narrowing.
-- Never enable remotely. Does not guard shortlist capture or delegated RPCs.
CREATE TABLE talent_private.m9_owner_interview_gate(
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false,activated boolean NOT NULL DEFAULT false,
 CHECK(NOT enabled OR activated)
);
INSERT INTO talent_private.m9_owner_interview_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_owner_interview_gate FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_owner_interview_gate_transition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF OLD.activated AND NOT NEW.activated THEN RAISE EXCEPTION 'Interview enforcement cannot be reset.'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_interview_gate_transition() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_owner_interview_gate_transition BEFORE UPDATE ON talent_private.m9_owner_interview_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_owner_interview_gate_transition();
CREATE FUNCTION talent_private.m9_owner_interview_gate_no_delete() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN RAISE EXCEPTION 'Interview enforcement gate cannot be removed.'; END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_interview_gate_no_delete() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_owner_interview_gate_no_delete BEFORE DELETE ON talent_private.m9_owner_interview_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_owner_interview_gate_no_delete();
CREATE TRIGGER m9_owner_interview_gate_no_truncate BEFORE TRUNCATE ON talent_private.m9_owner_interview_gate FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_owner_interview_gate_no_delete();
CREATE FUNCTION talent_private.m9_owner_interview_activate() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_owner_interview_gate SET enabled=true,activated=true WHERE singleton
$$;
CREATE FUNCTION talent_private.m9_owner_interview_pause() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_owner_interview_gate SET enabled=false WHERE singleton
$$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_interview_activate(),talent_private.m9_owner_interview_pause() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_owner_interview_guard(p_client_id uuid,p_job_id uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE active boolean; latched boolean;
BEGIN
 -- Match legacy and assigned-interviewer order before job/grant locks.
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_interview_dev();
 SELECT enabled,activated INTO active,latched FROM talent_private.m9_owner_interview_gate WHERE singleton FOR SHARE;
 IF NOT FOUND OR (latched AND NOT active) THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Interview workspace unavailable.'; END IF;
 IF NOT active THEN RETURN; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734115));
 IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_interview_guard(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

ALTER FUNCTION public.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.create_interview(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_candidate_kind text,p_candidate_id uuid,p_expected_competency_revision integer,p_scheduled_at text,p_duration_minutes integer,p_interviewer_name text,p_questions jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_interview_guard(p_client_id,p_job_id);
 RETURN talent_private.create_interview(p_client_id,p_job_id,p_interview_id,p_candidate_kind,p_candidate_id,p_expected_competency_revision,p_scheduled_at,p_duration_minutes,p_interviewer_name,p_questions);
END $$;
REVOKE ALL ON FUNCTION public.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb) TO authenticated;

ALTER FUNCTION public.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.update_interview(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_expected_revision integer,p_request_id uuid,p_status text,p_scheduled_at text,p_duration_minutes integer,p_interviewer_name text,p_notes text,p_answers jsonb,p_evaluations jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_interview_guard(p_client_id,p_job_id);
 RETURN talent_private.update_interview(p_client_id,p_job_id,p_interview_id,p_expected_revision,p_request_id,p_status,p_scheduled_at,p_duration_minutes,p_interviewer_name,p_notes,p_answers,p_evaluations);
END $$;
REVOKE ALL ON FUNCTION public.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb) TO authenticated;

ALTER FUNCTION public.list_interviews(uuid,uuid,text,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.list_interviews(uuid,uuid,text,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.list_interviews(p_client_id uuid,p_job_id uuid,p_candidate_kind text,p_candidate_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_interview_guard(p_client_id,p_job_id);
 RETURN talent_private.list_interviews(p_client_id,p_job_id,p_candidate_kind,p_candidate_id,p_offset);
END $$;
REVOKE ALL ON FUNCTION public.list_interviews(uuid,uuid,text,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_interviews(uuid,uuid,text,uuid,integer) TO authenticated;

ALTER FUNCTION public.get_interview(uuid,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_interview(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_interview(p_client_id uuid,p_job_id uuid,p_interview_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_interview_guard(p_client_id,p_job_id);
 RETURN talent_private.get_interview(p_client_id,p_job_id,p_interview_id);
END $$;
REVOKE ALL ON FUNCTION public.get_interview(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_interview(uuid,uuid,uuid) TO authenticated;

ALTER FUNCTION public.get_interview_history(uuid,uuid,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_interview_history(uuid,uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_interview_history(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_interview_guard(p_client_id,p_job_id);
 RETURN talent_private.get_interview_history(p_client_id,p_job_id,p_interview_id,p_offset);
END $$;
REVOKE ALL ON FUNCTION public.get_interview_history(uuid,uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_interview_history(uuid,uuid,uuid,integer) TO authenticated;
