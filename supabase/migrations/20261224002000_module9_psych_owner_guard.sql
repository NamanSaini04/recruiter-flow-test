-- Apply transactionally with all relevant sessions fully drained. Isolated
-- development only; never activate remotely. This covers only named owner
-- APIs. Candidate capability and unrelated capture flows keep their existing
-- separate checks. Activation does not revoke any already-issued capability.
CREATE TABLE talent_private.m9_owner_psych_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false, activated boolean NOT NULL DEFAULT false,
 CHECK(NOT enabled OR activated)
);
INSERT INTO talent_private.m9_owner_psych_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_owner_psych_gate FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_owner_psych_gate_transition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN IF OLD.activated AND NOT NEW.activated THEN RAISE EXCEPTION 'Psychometric enforcement cannot be reset.'; END IF; RETURN NEW; END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_psych_gate_transition() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_owner_psych_gate_transition BEFORE UPDATE ON talent_private.m9_owner_psych_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_owner_psych_gate_transition();
CREATE FUNCTION talent_private.m9_owner_psych_gate_no_delete() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN RAISE EXCEPTION 'Psychometric enforcement gate cannot be removed.'; END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_psych_gate_no_delete() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_owner_psych_gate_no_delete BEFORE DELETE ON talent_private.m9_owner_psych_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_owner_psych_gate_no_delete();
CREATE TRIGGER m9_owner_psych_gate_no_truncate BEFORE TRUNCATE ON talent_private.m9_owner_psych_gate FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_owner_psych_gate_no_delete();
CREATE FUNCTION talent_private.m9_owner_psych_activate() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_owner_psych_gate SET enabled=true,activated=true WHERE singleton
$$;
CREATE FUNCTION talent_private.m9_owner_psych_pause() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_owner_psych_gate SET enabled=false,activated=true WHERE singleton
$$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_psych_activate(),talent_private.m9_owner_psych_pause() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_owner_psych_guard(p_client uuid,p_job uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE active boolean; latched boolean;
BEGIN
 -- Capture/assessment gates precede the psych gate, job and actor locks.
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_psych_dev();
 SELECT enabled,activated INTO active,latched FROM talent_private.m9_owner_psych_gate WHERE singleton FOR SHARE;
 IF NOT FOUND OR (latched AND NOT active) THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Psychometric assessment unavailable.'; END IF;
 IF NOT active THEN RETURN; END IF;
 IF p_job IS NOT NULL THEN PERFORM pg_advisory_xact_lock(hashtextextended(p_job::text,734115)); END IF;
 IF public.m9_access_check(p_client,p_job,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Psychometric assessment unavailable.'; END IF;
 PERFORM talent_private.lock_hunt_job(p_client,p_job);
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_psych_guard(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_owner_psych_service_guard() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE latched boolean;
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_psych_dev();
 SELECT activated INTO latched FROM talent_private.m9_owner_psych_gate WHERE singleton FOR SHARE;
 IF NOT FOUND OR latched THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Psychometric operation unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_owner_psych_service_guard() FROM PUBLIC,anon,authenticated,service_role;

ALTER FUNCTION public.psych_list_templates(uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_list_templates(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_list_templates(p_client_id uuid,p_job_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_guard(p_client_id,p_job_id);
 RETURN talent_private.psych_list_templates(p_client_id,p_job_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_list_templates(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_list_templates(uuid,uuid) TO authenticated;

ALTER FUNCTION public.psych_list_assignments(uuid,uuid,text,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_list_assignments(uuid,uuid,text,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_list_assignments(p_client_id uuid,p_job_id uuid,p_candidate_kind text,p_candidate_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_guard(p_client_id,p_job_id);
 RETURN talent_private.psych_list_assignments(p_client_id,p_job_id,p_candidate_kind,p_candidate_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_list_assignments(uuid,uuid,text,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_list_assignments(uuid,uuid,text,uuid) TO authenticated;

ALTER FUNCTION public.psych_revoke(uuid,uuid,uuid,bigint,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_revoke(uuid,uuid,uuid,bigint,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_revoke(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,p_expected_revision bigint,p_expected_response_version integer) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_guard(p_client_id,p_job_id);
 RETURN talent_private.psych_revoke(p_client_id,p_job_id,p_assignment_id,p_expected_revision,p_expected_response_version);
END $$;
REVOKE ALL ON FUNCTION public.psych_revoke(uuid,uuid,uuid,bigint,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_revoke(uuid,uuid,uuid,bigint,integer) TO authenticated;

ALTER FUNCTION public.psych_get_assignment(uuid,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_get_assignment(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_get_assignment(p_client_id uuid,p_job_id uuid,p_assignment_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_guard(p_client_id,p_job_id);
 RETURN talent_private.psych_get_assignment(p_client_id,p_job_id,p_assignment_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_get_assignment(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_get_assignment(uuid,uuid,uuid) TO authenticated;

ALTER FUNCTION public.psych_get_history(uuid,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_get_history(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_get_history(p_client_id uuid,p_job_id uuid,p_assignment_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_guard(p_client_id,p_job_id);
 RETURN talent_private.psych_get_history(p_client_id,p_job_id,p_assignment_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_get_history(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_get_history(uuid,uuid,uuid) TO authenticated;

ALTER FUNCTION public.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_save_template(p_client_id uuid,p_job_id uuid,p_template_id uuid,p_expected_version integer,p_kind text,p_label text,p_spec jsonb,p_actor_id uuid,p_session_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_service_guard();
 RETURN talent_private.psych_save_template(p_client_id,p_job_id,p_template_id,p_expected_version,p_kind,p_label,p_spec,p_actor_id,p_session_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid) TO service_role;

ALTER FUNCTION public.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_assign(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,p_candidate_kind text,p_candidate_id uuid,p_template_id uuid,p_template_version integer,p_capability_hash text,p_actor_id uuid,p_session_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_service_guard();
 RETURN talent_private.psych_assign(p_client_id,p_job_id,p_assignment_id,p_candidate_kind,p_candidate_id,p_template_id,p_template_version,p_capability_hash,p_actor_id,p_session_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid) TO service_role;

ALTER FUNCTION public.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.psych_rotate_capability(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,p_capability_hash text,p_expected_revision bigint,p_expected_response_version integer,p_actor_id uuid,p_session_id uuid) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_owner_psych_service_guard();
 RETURN talent_private.psych_rotate_capability(p_client_id,p_job_id,p_assignment_id,p_capability_hash,p_expected_revision,p_expected_response_version,p_actor_id,p_session_id);
END $$;
REVOKE ALL ON FUNCTION public.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid) TO service_role;

-- Opaque, role-independent offboarding is deliberately restricted to the
-- signed, confirmed *current job owner*. It never supplies candidate,
-- template, question, response, score, or capability data. Existing links
-- are not revoked automatically when a role or gate changes.
CREATE TABLE talent_private.m9_psych_offboarding_receipts(
 request_id uuid PRIMARY KEY, client_id uuid NOT NULL, job_id uuid NOT NULL,
 actor_id uuid NOT NULL, assignment_id uuid NOT NULL, expected_revision bigint NOT NULL,
 expected_response_version integer NOT NULL, changed boolean NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX m9_psych_offboarding_receipts_job ON talent_private.m9_psych_offboarding_receipts(client_id,job_id);
REVOKE ALL ON talent_private.m9_psych_offboarding_receipts FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_psych_offboarding_owner(p_client uuid,p_job uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE latched boolean; actor uuid;
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM 1 FROM talent_private.psych_dev_gate WHERE singleton FOR SHARE;
 SELECT activated INTO latched FROM talent_private.m9_owner_psych_gate WHERE singleton FOR SHARE;
 IF latched IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Psychometric offboarding unavailable.'; END IF;
 IF p_client IS NULL OR p_job IS NULL THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offboarding scope.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job::text,734115));
 actor:=talent_private.m9_lock_actor();
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734111));
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN PERFORM talent_private.m9_lock_admin(); END IF;
 -- Closed jobs remain eligible for revocation so reactivation does not revive
 -- an unwanted link; this helper is never used to read assessment contents.
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job AND r.client_id=p_client AND r.owner_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Psychometric offboarding unavailable.'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_psych_offboarding_owner(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_psych_offboarding_list(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; row record; items jsonb:='[]'::jsonb; n integer:=0;
BEGIN
 actor:=talent_private.m9_psych_offboarding_owner(p_client_id,p_job_id);
 IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offboarding offset.'; END IF;
 FOR row IN SELECT a.id,a.status,a.link_revision,a.response_version FROM talent_private.psych_assignments a
  WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor ORDER BY a.id LIMIT 51 OFFSET p_offset LOOP
  n:=n+1; IF n<=50 THEN items:=items||jsonb_build_array(to_jsonb(row)); END IF;
 END LOOP;
 RETURN jsonb_build_object('items',items,'has_more',n>50);
END $$;
REVOKE ALL ON FUNCTION public.m9_psych_offboarding_list(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_psych_offboarding_list(uuid,uuid,integer) TO authenticated;

CREATE FUNCTION public.m9_psych_offboarding_revoke(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,
 p_expected_revision bigint,p_expected_response_version integer,p_request_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.psych_assignments%ROWTYPE; prior talent_private.m9_psych_offboarding_receipts%ROWTYPE; changed boolean:=false;
BEGIN
 actor:=talent_private.m9_psych_offboarding_owner(p_client_id,p_job_id);
 IF p_assignment_id IS NULL OR p_assignment_id='00000000-0000-0000-0000-000000000000'::uuid
  OR p_request_id IS NULL OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid
  OR p_expected_revision IS NULL OR p_expected_revision<0
  OR p_expected_revision>9007199254740991 OR p_expected_response_version IS NULL OR p_expected_response_version<0 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offboarding request.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,982699));
 SELECT * INTO prior FROM talent_private.m9_psych_offboarding_receipts r WHERE r.request_id=p_request_id FOR SHARE;
 IF FOUND THEN
  IF prior.client_id=p_client_id AND prior.job_id=p_job_id AND prior.actor_id=actor AND
    (prior.assignment_id IS DISTINCT FROM p_assignment_id OR prior.expected_revision IS DISTINCT FROM p_expected_revision
     OR prior.expected_response_version IS DISTINCT FROM p_expected_response_version) THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Offboarding request conflict.';
  END IF;
  RETURN jsonb_build_object('outcome','unconfirmed');
 END IF;
 SELECT * INTO a FROM talent_private.psych_assignments WHERE id=p_assignment_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor FOR UPDATE;
 IF FOUND AND a.status<>'revoked' AND a.link_revision=p_expected_revision AND a.response_version=p_expected_response_version THEN
  IF a.link_revision>=9007199254740991 OR (SELECT count(*) FROM talent_private.psych_events e WHERE e.assignment_id=a.id)>=200 THEN
   RAISE SQLSTATE 'PT429' USING MESSAGE='Offboarding capacity unavailable.'; END IF;
  UPDATE talent_private.psych_assignments SET status='revoked',link_revision=link_revision+1 WHERE id=a.id;
  INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) VALUES(a.id,'revoked',actor);
  changed:=true;
 END IF;
 -- A bounded pool of no-op receipts prevents trivial unbounded receipt growth.
 -- Exhaustion cannot block a matching live revoke: successful revocations
 -- always receive a durable receipt. Service-side rotation is unavailable once
 -- this cutover is latched. A full no-op pool requires operator intervention.
 IF NOT changed AND (SELECT count(*) FROM talent_private.m9_psych_offboarding_receipts r
    WHERE r.client_id=p_client_id AND r.job_id=p_job_id AND NOT r.changed)>=1000 THEN
  RAISE SQLSTATE 'PT429' USING MESSAGE='Offboarding capacity unavailable.'; END IF;
 INSERT INTO talent_private.m9_psych_offboarding_receipts(request_id,client_id,job_id,actor_id,assignment_id,expected_revision,expected_response_version,changed)
 VALUES(p_request_id,p_client_id,p_job_id,actor,p_assignment_id,p_expected_revision,p_expected_response_version,changed);
 RETURN jsonb_build_object('outcome','unconfirmed');
END $$;
REVOKE ALL ON FUNCTION public.m9_psych_offboarding_revoke(uuid,uuid,uuid,bigint,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_psych_offboarding_revoke(uuid,uuid,uuid,bigint,integer,uuid) TO authenticated;
