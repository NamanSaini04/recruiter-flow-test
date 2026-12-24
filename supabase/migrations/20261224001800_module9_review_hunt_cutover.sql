-- Apply the whole migration in one transaction, with application traffic
-- quiesced. Isolated development only; never enable on a remote database.
-- Existing disabled gates have UNKNOWN history: they deny requests until a
-- trusted DBA makes a per-gate decision. This also applies to fresh databases;
-- their provenance cannot be inferred from database gate state. A fresh
-- initialization is an assertion, not a database-verified fact.
-- No grants are created and unrelated paths remain outside these guards.
-- The old `enabled` bit remains true for unknown/enforced/paused states so
-- a pinned legacy function body still requires an exact recruiter grant.
-- A full session drain is essential: pinned old bodies cannot enforce PT503.

ALTER TABLE talent_private.m9_apply_review_gate ADD COLUMN cutover text NOT NULL DEFAULT 'unknown', ADD COLUMN access_enabled boolean NOT NULL DEFAULT false, ADD COLUMN provenance text;
ALTER TABLE talent_private.m9_hunt_rpc_gate ADD COLUMN cutover text NOT NULL DEFAULT 'unknown', ADD COLUMN access_enabled boolean NOT NULL DEFAULT false, ADD COLUMN provenance text;
UPDATE talent_private.m9_apply_review_gate SET cutover=CASE WHEN enabled THEN 'enforced' ELSE 'unknown' END,access_enabled=enabled,enabled=true;
UPDATE talent_private.m9_hunt_rpc_gate SET cutover=CASE WHEN enabled THEN 'enforced' ELSE 'unknown' END,access_enabled=enabled,enabled=true;
ALTER TABLE talent_private.m9_apply_review_gate ADD CONSTRAINT m9_apply_cutover_valid CHECK
 (cutover IN ('unknown','legacy','enforced') AND enabled=(cutover<>'legacy') AND (NOT access_enabled OR cutover='enforced')
  AND (cutover<>'legacy' OR (provenance IS NOT NULL AND provenance ~ '^[A-Za-z0-9][A-Za-z0-9._:/ -]{0,127}$')));
ALTER TABLE talent_private.m9_hunt_rpc_gate ADD CONSTRAINT m9_hunt_cutover_valid CHECK
 (cutover IN ('unknown','legacy','enforced') AND enabled=(cutover<>'legacy') AND (NOT access_enabled OR cutover='enforced')
  AND (cutover<>'legacy' OR (provenance IS NOT NULL AND provenance ~ '^[A-Za-z0-9][A-Za-z0-9._:/ -]{0,127}$')));

CREATE TABLE talent_private.m9_guard_cutover_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 gate_name text NOT NULL CHECK(gate_name IN ('apply_review','hunt_rpc')),
 actor text NOT NULL, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 previous_cutover text, new_cutover text NOT NULL, previous_enabled boolean, new_enabled boolean NOT NULL,
 previous_access_enabled boolean, new_access_enabled boolean NOT NULL, provenance text
);
REVOKE ALL ON talent_private.m9_guard_cutover_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.m9_guard_cutover_events_id_seq FROM PUBLIC,anon,authenticated,service_role;
INSERT INTO talent_private.m9_guard_cutover_events(gate_name,actor,previous_cutover,new_cutover,previous_enabled,new_enabled,previous_access_enabled,new_access_enabled,provenance)
 SELECT 'apply_review',session_user,NULL,cutover,access_enabled,enabled,NULL,access_enabled,provenance FROM talent_private.m9_apply_review_gate;
INSERT INTO talent_private.m9_guard_cutover_events(gate_name,actor,previous_cutover,new_cutover,previous_enabled,new_enabled,previous_access_enabled,new_access_enabled,provenance)
 SELECT 'hunt_rpc',session_user,NULL,cutover,access_enabled,enabled,NULL,access_enabled,provenance FROM talent_private.m9_hunt_rpc_gate;
CREATE FUNCTION talent_private.m9_guard_cutover_transition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF OLD.cutover='enforced' AND NEW.cutover IS DISTINCT FROM 'enforced' THEN
  RAISE EXCEPTION 'Enforced access cannot be reset.'; END IF;
 IF OLD.cutover='legacy' AND NEW.cutover='unknown' THEN
  RAISE EXCEPTION 'Initialized access cannot become unknown.'; END IF;
 IF OLD.cutover<>'unknown' AND NEW.provenance IS DISTINCT FROM OLD.provenance THEN
  RAISE EXCEPTION 'Initialization provenance cannot be changed.'; END IF;
 -- Preserve the old bit as a safety fence for already-invoked 011/014 bodies.
 IF NEW.access_enabled THEN NEW.cutover:='enforced'; END IF;
 NEW.enabled:=(NEW.cutover<>'legacy');
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_cutover_transition() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_guard_cutover_record() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE gate text;
BEGIN
 gate:=CASE TG_TABLE_NAME WHEN 'm9_apply_review_gate' THEN 'apply_review' WHEN 'm9_hunt_rpc_gate' THEN 'hunt_rpc' ELSE NULL END;
 IF gate IS NULL THEN RAISE EXCEPTION 'Unknown cutover gate.'; END IF;
 IF NEW.cutover IS DISTINCT FROM OLD.cutover OR NEW.enabled IS DISTINCT FROM OLD.enabled OR NEW.access_enabled IS DISTINCT FROM OLD.access_enabled OR NEW.provenance IS DISTINCT FROM OLD.provenance THEN
  INSERT INTO talent_private.m9_guard_cutover_events(gate_name,actor,previous_cutover,new_cutover,previous_enabled,new_enabled,previous_access_enabled,new_access_enabled,provenance)
  VALUES(gate,session_user,OLD.cutover,NEW.cutover,OLD.enabled,NEW.enabled,OLD.access_enabled,NEW.access_enabled,NEW.provenance);
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_cutover_record() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_guard_cutover_no_direct_enabled() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN RAISE EXCEPTION 'Use the explicit cutover operations.'; END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_cutover_no_direct_enabled() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_guard_cutover_no_delete() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN RAISE EXCEPTION 'Cutover history cannot be removed.'; END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_cutover_no_delete() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_guard_events_no_update BEFORE UPDATE OR DELETE ON talent_private.m9_guard_cutover_events FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_no_delete();
CREATE TRIGGER m9_guard_events_no_truncate BEFORE TRUNCATE ON talent_private.m9_guard_cutover_events FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_guard_cutover_no_delete();

CREATE TRIGGER m9_apply_review_no_direct_enabled BEFORE UPDATE OF enabled ON talent_private.m9_apply_review_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_no_direct_enabled();
CREATE TRIGGER m9_apply_review_cutover_transition BEFORE UPDATE ON talent_private.m9_apply_review_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_transition();
CREATE TRIGGER m9_apply_review_cutover_record AFTER UPDATE ON talent_private.m9_apply_review_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_record();
CREATE TRIGGER m9_apply_review_no_delete BEFORE DELETE ON talent_private.m9_apply_review_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_no_delete();
CREATE TRIGGER m9_apply_review_no_truncate BEFORE TRUNCATE ON talent_private.m9_apply_review_gate FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_guard_cutover_no_delete();
-- The reference identifies external provenance evidence; it does not prove it.
-- Never put credentials, applicant data or private candidate evidence in it.
CREATE FUNCTION talent_private.m9_apply_review_initialize_fresh(p_reference text) RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_reference IS NULL OR p_reference !~ '^[A-Za-z0-9][A-Za-z0-9._:/ -]{0,127}$' THEN RAISE EXCEPTION 'Invalid provenance reference.'; END IF;
 UPDATE talent_private.m9_apply_review_gate SET cutover='legacy',provenance=p_reference WHERE singleton AND cutover='unknown' AND NOT access_enabled;
 IF NOT FOUND THEN RAISE EXCEPTION 'Gate is already initialized.'; END IF;
END $$;
CREATE FUNCTION talent_private.m9_apply_review_initialize_restricted() RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 UPDATE talent_private.m9_apply_review_gate SET cutover='enforced',access_enabled=false WHERE singleton AND cutover='unknown' AND NOT access_enabled;
 IF NOT FOUND THEN RAISE EXCEPTION 'Gate is already initialized.'; END IF;
END $$;
CREATE FUNCTION talent_private.m9_apply_review_activate() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_apply_review_gate SET access_enabled=true WHERE singleton
$$;
CREATE FUNCTION talent_private.m9_apply_review_pause() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_apply_review_gate SET cutover='enforced',access_enabled=false WHERE singleton
$$;
REVOKE ALL ON FUNCTION talent_private.m9_apply_review_initialize_fresh(text),talent_private.m9_apply_review_initialize_restricted(),talent_private.m9_apply_review_activate(),talent_private.m9_apply_review_pause() FROM PUBLIC,anon,authenticated,service_role;

CREATE TRIGGER m9_hunt_rpc_no_direct_enabled BEFORE UPDATE OF enabled ON talent_private.m9_hunt_rpc_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_no_direct_enabled();
CREATE TRIGGER m9_hunt_rpc_cutover_transition BEFORE UPDATE ON talent_private.m9_hunt_rpc_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_transition();
CREATE TRIGGER m9_hunt_rpc_cutover_record AFTER UPDATE ON talent_private.m9_hunt_rpc_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_record();
CREATE TRIGGER m9_hunt_rpc_no_delete BEFORE DELETE ON talent_private.m9_hunt_rpc_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_guard_cutover_no_delete();
CREATE TRIGGER m9_hunt_rpc_no_truncate BEFORE TRUNCATE ON talent_private.m9_hunt_rpc_gate FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_guard_cutover_no_delete();
-- The reference identifies external provenance evidence; it does not prove it.
-- Never put credentials, applicant data or private candidate evidence in it.
CREATE FUNCTION talent_private.m9_hunt_rpc_initialize_fresh(p_reference text) RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_reference IS NULL OR p_reference !~ '^[A-Za-z0-9][A-Za-z0-9._:/ -]{0,127}$' THEN RAISE EXCEPTION 'Invalid provenance reference.'; END IF;
 UPDATE talent_private.m9_hunt_rpc_gate SET cutover='legacy',provenance=p_reference WHERE singleton AND cutover='unknown' AND NOT access_enabled;
 IF NOT FOUND THEN RAISE EXCEPTION 'Gate is already initialized.'; END IF;
END $$;
CREATE FUNCTION talent_private.m9_hunt_rpc_initialize_restricted() RETURNS void LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 UPDATE talent_private.m9_hunt_rpc_gate SET cutover='enforced',access_enabled=false WHERE singleton AND cutover='unknown' AND NOT access_enabled;
 IF NOT FOUND THEN RAISE EXCEPTION 'Gate is already initialized.'; END IF;
END $$;
CREATE FUNCTION talent_private.m9_hunt_rpc_activate() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_hunt_rpc_gate SET access_enabled=true WHERE singleton
$$;
CREATE FUNCTION talent_private.m9_hunt_rpc_pause() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_hunt_rpc_gate SET cutover='enforced',access_enabled=false WHERE singleton
$$;
REVOKE ALL ON FUNCTION talent_private.m9_hunt_rpc_initialize_fresh(text),talent_private.m9_hunt_rpc_initialize_restricted(),talent_private.m9_hunt_rpc_activate(),talent_private.m9_hunt_rpc_pause() FROM PUBLIC,anon,authenticated,service_role;

CREATE OR REPLACE FUNCTION talent_private.m9_guard_apply_review(p_client_id uuid,p_job_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE is_enabled boolean; phase text;
BEGIN
 SELECT g.access_enabled,g.cutover INTO is_enabled,phase FROM talent_private.m9_apply_review_gate g WHERE g.singleton FOR SHARE;
 IF NOT FOUND OR phase='unknown' OR (phase='enforced' AND NOT is_enabled) THEN
  RAISE SQLSTATE 'PT503' USING MESSAGE='Candidate review unavailable.'; END IF;
 IF phase='enforced' THEN
  IF p_job_id IS NOT NULL THEN PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734115)); END IF;
  IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
   RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate review unavailable.'; END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_apply_review(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE OR REPLACE FUNCTION talent_private.m9_guard_hunt_rpc(p_client_id uuid,p_job_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE is_enabled boolean; phase text;
BEGIN
 SELECT g.access_enabled,g.cutover INTO is_enabled,phase FROM talent_private.m9_hunt_rpc_gate g WHERE g.singleton FOR SHARE;
 IF NOT FOUND OR phase='unknown' OR (phase='enforced' AND NOT is_enabled) THEN
  RAISE SQLSTATE 'PT503' USING MESSAGE='HUNT unavailable.'; END IF;
 IF phase='enforced' THEN
  IF p_job_id IS NOT NULL THEN PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734115)); END IF;
  IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
   RAISE SQLSTATE 'PT404' USING MESSAGE='HUNT unavailable.'; END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_guard_hunt_rpc(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
