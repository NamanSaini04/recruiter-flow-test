-- Isolated development only. Apply transactionally; never enable remotely.
-- This narrows 007 manager access; it does not implement universal RBAC/MFA.
CREATE TABLE talent_private.m9_manager_role_gate(
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false,activated boolean NOT NULL DEFAULT false,
 CHECK(NOT enabled OR activated)
);
INSERT INTO talent_private.m9_manager_role_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_manager_role_gate FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_manager_gate_transition() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF OLD.activated AND NOT NEW.activated THEN RAISE EXCEPTION 'Manager enforcement cannot be reset.'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_gate_transition() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_gate_transition BEFORE UPDATE ON talent_private.m9_manager_role_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_gate_transition();
CREATE FUNCTION talent_private.m9_manager_gate_no_delete() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 RAISE EXCEPTION 'Manager enforcement gate cannot be removed.';
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_gate_no_delete() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_gate_no_delete BEFORE DELETE ON talent_private.m9_manager_role_gate FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_gate_no_delete();
CREATE TRIGGER m9_manager_gate_no_truncate BEFORE TRUNCATE ON talent_private.m9_manager_role_gate FOR EACH STATEMENT EXECUTE FUNCTION talent_private.m9_manager_gate_no_delete();
CREATE FUNCTION talent_private.m9_manager_activate() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_manager_role_gate SET enabled=true,activated=true WHERE singleton
$$;
CREATE FUNCTION talent_private.m9_manager_pause() RETURNS void LANGUAGE sql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
 UPDATE talent_private.m9_manager_role_gate SET enabled=false WHERE singleton
$$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_activate(),talent_private.m9_manager_pause() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_manager_gate() RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE active boolean; latched boolean;
BEGIN
 SELECT enabled,activated INTO active,latched FROM talent_private.m9_manager_role_gate WHERE singleton FOR SHARE;
 IF NOT FOUND OR (latched AND NOT active) THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Manager workspace unavailable.'; END IF;
 IF active THEN PERFORM talent_private.m9_lock_gate(); END IF;
 RETURN active;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_gate() FROM PUBLIC,anon,authenticated,service_role;
CREATE TABLE talent_private.m9_manager_bindings(
 invitation_id uuid PRIMARY KEY REFERENCES talent_private.manager_access(id) ON DELETE RESTRICT,
 client_id uuid NOT NULL,job_id uuid NOT NULL,version integer NOT NULL CHECK(version>0),
 owner_id uuid NOT NULL,manager_id uuid NOT NULL,
 owner_grant_id uuid NOT NULL,owner_grant_ref uuid REFERENCES talent_private.m9_grants(id) ON DELETE SET NULL,
 manager_grant_id uuid NOT NULL,manager_grant_ref uuid REFERENCES talent_private.m9_grants(id) ON DELETE SET NULL,
 owner_ref uuid REFERENCES auth.users(id) ON DELETE SET NULL,manager_ref uuid REFERENCES auth.users(id) ON DELETE SET NULL,
 job_ref uuid REFERENCES public.talent_roles(id) ON DELETE SET NULL,
 release_request_id uuid NOT NULL,release_ref uuid REFERENCES talent_private.shortlist_releases(request_id) ON DELETE SET NULL,
 live boolean NOT NULL DEFAULT true,scope_valid boolean NOT NULL DEFAULT true,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(owner_grant_ref IS NULL OR owner_grant_ref=owner_grant_id),
 CHECK(manager_grant_ref IS NULL OR manager_grant_ref=manager_grant_id),
 CHECK(owner_ref IS NULL OR owner_ref=owner_id),CHECK(manager_ref IS NULL OR manager_ref=manager_id),
 CHECK(job_ref IS NULL OR job_ref=job_id),CHECK(release_ref IS NULL OR release_ref=release_request_id)
);
CREATE INDEX m9_manager_binding_owner_grant ON talent_private.m9_manager_bindings(owner_grant_ref);
CREATE INDEX m9_manager_binding_manager_grant ON talent_private.m9_manager_bindings(manager_grant_ref);
CREATE INDEX m9_manager_binding_job ON talent_private.m9_manager_bindings(job_ref);
CREATE TABLE talent_private.m9_manager_binding_events(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,invitation_id uuid NOT NULL,
 client_id uuid NOT NULL,job_id uuid NOT NULL,version integer NOT NULL,owner_id uuid NOT NULL,manager_id uuid NOT NULL,
 action text NOT NULL CHECK(action IN ('bound','scope_detached')),actor_id uuid,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((action='bound' AND actor_id IS NOT NULL) OR (action='scope_detached' AND actor_id IS NULL))
);
CREATE INDEX m9_manager_binding_events_scope ON talent_private.m9_manager_binding_events(client_id,job_id,version,id DESC);
REVOKE ALL ON talent_private.m9_manager_bindings,talent_private.m9_manager_binding_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.m9_manager_binding_events_id_seq FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_manager_audit_detach() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.invitation_id IS DISTINCT FROM OLD.invitation_id OR NEW.client_id IS DISTINCT FROM OLD.client_id
  OR NEW.job_id IS DISTINCT FROM OLD.job_id OR NEW.version IS DISTINCT FROM OLD.version
  OR NEW.owner_id IS DISTINCT FROM OLD.owner_id OR NEW.manager_id IS DISTINCT FROM OLD.manager_id
  OR NEW.owner_grant_id IS DISTINCT FROM OLD.owner_grant_id OR NEW.manager_grant_id IS DISTINCT FROM OLD.manager_grant_id
  OR NEW.release_request_id IS DISTINCT FROM OLD.release_request_id OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
  RAISE EXCEPTION 'Manager binding scope is immutable.'; END IF;
 IF (NOT OLD.live AND NEW.live) OR (NOT OLD.scope_valid AND NEW.scope_valid)
  OR (OLD.owner_grant_ref IS NULL AND NEW.owner_grant_ref IS NOT NULL) OR (OLD.manager_grant_ref IS NULL AND NEW.manager_grant_ref IS NOT NULL)
  OR (OLD.owner_ref IS NULL AND NEW.owner_ref IS NOT NULL) OR (OLD.manager_ref IS NULL AND NEW.manager_ref IS NOT NULL)
  OR (OLD.job_ref IS NULL AND NEW.job_ref IS NOT NULL) OR (OLD.release_ref IS NULL AND NEW.release_ref IS NOT NULL) THEN
  RAISE EXCEPTION 'Manager binding cannot be reactivated.'; END IF;
 IF (OLD.live AND NOT NEW.live) OR (OLD.scope_valid AND NOT NEW.scope_valid) OR (OLD.owner_grant_ref IS NOT NULL AND NEW.owner_grant_ref IS NULL)
  OR (OLD.manager_grant_ref IS NOT NULL AND NEW.manager_grant_ref IS NULL)
  OR (OLD.owner_ref IS NOT NULL AND NEW.owner_ref IS NULL) OR (OLD.manager_ref IS NOT NULL AND NEW.manager_ref IS NULL)
  OR (OLD.job_ref IS NOT NULL AND NEW.job_ref IS NULL) OR (OLD.release_ref IS NOT NULL AND NEW.release_ref IS NULL) THEN
  INSERT INTO talent_private.m9_manager_binding_events(invitation_id,client_id,job_id,version,owner_id,manager_id,action)
   VALUES(OLD.invitation_id,OLD.client_id,OLD.job_id,OLD.version,OLD.owner_id,OLD.manager_id,'scope_detached');
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_audit_detach() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_audit_detach BEFORE UPDATE
 ON talent_private.m9_manager_bindings FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_audit_detach();
CREATE FUNCTION talent_private.m9_manager_detach_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.state<>'active' OR NEW.subject_ref IS NULL OR NEW.job_ref IS NULL OR NEW.role_name IS DISTINCT FROM OLD.role_name
  OR NEW.client_id IS DISTINCT FROM OLD.client_id OR NEW.job_id IS DISTINCT FROM OLD.job_id
  OR NEW.subject_id IS DISTINCT FROM OLD.subject_id OR NEW.release_version IS DISTINCT FROM OLD.release_version
  OR NEW.release_job_ref IS DISTINCT FROM OLD.release_job_ref OR NEW.release_version_ref IS DISTINCT FROM OLD.release_version_ref THEN
  UPDATE talent_private.m9_manager_bindings SET owner_grant_ref=CASE WHEN owner_grant_ref=OLD.id THEN NULL ELSE owner_grant_ref END,
   manager_grant_ref=CASE WHEN manager_grant_ref=OLD.id THEN NULL ELSE manager_grant_ref END
   WHERE owner_grant_ref=OLD.id OR manager_grant_ref=OLD.id;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_detach_grant() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_detach_grant AFTER UPDATE OF state,subject_ref,job_ref,role_name,client_id,job_id,subject_id,release_version,release_job_ref,release_version_ref
 ON talent_private.m9_grants FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_detach_grant();
CREATE FUNCTION talent_private.m9_manager_detach_job() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.client_id IS DISTINCT FROM OLD.client_id OR NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
  UPDATE talent_private.m9_manager_bindings SET job_ref=NULL WHERE job_ref=OLD.id;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_detach_job() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_detach_job AFTER UPDATE OF client_id,owner_id ON public.talent_roles FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_detach_job();
CREATE FUNCTION talent_private.m9_manager_detach_access() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.client_id IS DISTINCT FROM OLD.client_id OR NEW.job_id IS DISTINCT FROM OLD.job_id
  OR NEW.version IS DISTINCT FROM OLD.version OR NEW.owner_id IS DISTINCT FROM OLD.owner_id OR NEW.manager_id IS DISTINCT FROM OLD.manager_id
  OR NEW.token_digest IS DISTINCT FROM OLD.token_digest OR NEW.created_at IS DISTINCT FROM OLD.created_at OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
  UPDATE talent_private.m9_manager_bindings SET live=false,scope_valid=false WHERE invitation_id=OLD.id AND (live OR scope_valid);
 ELSIF NEW.state='revoked' OR (OLD.state='active' AND NEW.state='pending') OR (OLD.state='revoked' AND NEW.state<>'revoked') THEN
  UPDATE talent_private.m9_manager_bindings SET live=false WHERE invitation_id=OLD.id AND live;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_detach_access() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_detach_access AFTER UPDATE OF state,client_id,job_id,version,owner_id,manager_id,token_digest,created_at,expires_at
 ON talent_private.manager_access FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_detach_access();
CREATE FUNCTION talent_private.m9_manager_detach_release() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW IS DISTINCT FROM OLD THEN
  UPDATE talent_private.m9_manager_bindings SET release_ref=NULL WHERE release_ref=OLD.request_id;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_detach_release() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_manager_detach_release AFTER UPDATE
 ON talent_private.shortlist_releases FOR EACH ROW EXECUTE FUNCTION talent_private.m9_manager_detach_release();
-- 007 service RPCs receive trusted-backend actor/session IDs, not a user's
-- signed JWT. A registered Admin therefore cannot use those service paths;
-- no caller-supplied assurance value is accepted as a substitute.
CREATE FUNCTION talent_private.m9_manager_service_actor(p_actor uuid,p_session uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.manager_service_session(p_actor,p_session);
 IF talent_private.m9_lock_account(p_actor) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_actor::text,734111));
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=p_actor) THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_service_actor(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_manager_grant(p_subject uuid,p_client uuid,p_job uuid,p_role text,p_version integer) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE grant_id uuid;
BEGIN
 SELECT g.id INTO grant_id FROM talent_private.m9_grants g WHERE g.subject_id=p_subject AND g.subject_ref=p_subject
  AND g.client_id=p_client AND g.job_id=p_job AND g.job_ref=p_job AND g.role_name=p_role
  AND g.release_version IS NOT DISTINCT FROM p_version AND g.state='active'
  AND (p_role<>'hiring_manager' OR (g.release_job_ref=p_job AND g.release_version_ref=p_version)) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 RETURN grant_id;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_grant(uuid,uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_manager_signed_actor(p_actor uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid;
BEGIN
 actor:=talent_private.m9_lock_actor();
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734111));
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN PERFORM talent_private.m9_lock_admin(); END IF;
 IF actor IS DISTINCT FROM p_actor THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_signed_actor(uuid) FROM PUBLIC,anon,authenticated,service_role;
-- Metadata/offboarding survives a role-gate pause, but never skips signed
-- Admin assurance after the irreversible activation latch has been set.
CREATE OR REPLACE FUNCTION talent_private.manager_lock_owner_job(p_client_id uuid,p_job_id uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; latched boolean;
BEGIN
 actor:=talent_private.lock_candidate_review_actor();
 SELECT activated INTO latched FROM talent_private.m9_manager_role_gate WHERE singleton FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Manager workspace unavailable.'; END IF;
 IF latched THEN PERFORM talent_private.m9_manager_signed_actor(actor); END IF;
 IF talent_private.manager_owner_available(actor) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.manager_lock_owner_job(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
-- Retain the original service-only implementations, but guard their public
-- entrypoints. Direct application roles never gain access to either function.
ALTER FUNCTION public.manager_create_invite(uuid,uuid,integer,uuid,uuid,text,uuid,uuid) SET SCHEMA talent_private;
ALTER FUNCTION public.manager_redeem_invite(uuid,text,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.manager_create_invite(uuid,uuid,integer,uuid,uuid,text,uuid,uuid),
 talent_private.manager_redeem_invite(uuid,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.manager_create_invite(p_client_id uuid,p_job_id uuid,p_version integer,p_invite_id uuid,
 p_manager_id uuid,p_digest text,p_actor_id uuid,p_session_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE gated boolean; owner_grant uuid; manager_grant uuid; release_id uuid; result jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); gated:=talent_private.m9_manager_gate();
 IF NOT gated THEN RETURN talent_private.manager_create_invite(p_client_id,p_job_id,p_version,p_invite_id,p_manager_id,p_digest,p_actor_id,p_session_id); END IF;
 PERFORM talent_private.m9_manager_service_actor(p_actor_id,p_session_id);
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_version IS NULL OR p_version<1 OR p_invite_id IS NULL OR p_manager_id IS NULL OR p_manager_id=p_actor_id THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid manager invitation.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=p_actor_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 owner_grant:=talent_private.m9_manager_grant(p_actor_id,p_client_id,p_job_id,'recruiter',NULL);
 IF talent_private.m9_lock_account(p_manager_id) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 manager_grant:=talent_private.m9_manager_grant(p_manager_id,p_client_id,p_job_id,'hiring_manager',p_version);
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.job_id=p_job_id AND s.version=p_version
  AND s.client_id=p_client_id AND s.actor_id=p_actor_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 -- Serialize before testing old rows. An invitation issued before activation
 -- is never retroactively bound merely because the UUID or role is reused.
 PERFORM pg_advisory_xact_lock(hashtextextended(p_invite_id::text,734100));
 IF EXISTS(SELECT 1 FROM talent_private.manager_access WHERE id=p_invite_id)
    AND NOT EXISTS(SELECT 1 FROM talent_private.m9_manager_bindings WHERE invitation_id=p_invite_id) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Invitation request conflict.'; END IF;
 result:=talent_private.manager_create_invite(p_client_id,p_job_id,p_version,p_invite_id,p_manager_id,p_digest,p_actor_id,p_session_id);
 INSERT INTO talent_private.m9_manager_bindings(invitation_id,client_id,job_id,version,owner_id,manager_id,
  owner_grant_id,owner_grant_ref,manager_grant_id,manager_grant_ref,owner_ref,manager_ref,job_ref,release_request_id,release_ref)
 VALUES(p_invite_id,p_client_id,p_job_id,p_version,p_actor_id,p_manager_id,owner_grant,owner_grant,manager_grant,manager_grant,
  p_actor_id,p_manager_id,p_job_id,release_id,release_id) ON CONFLICT(invitation_id) DO NOTHING;
 IF FOUND THEN
  INSERT INTO talent_private.m9_manager_binding_events(invitation_id,client_id,job_id,version,owner_id,manager_id,action,actor_id)
  VALUES(p_invite_id,p_client_id,p_job_id,p_version,p_actor_id,p_manager_id,'bound',p_actor_id);
 END IF;
 PERFORM 1 FROM talent_private.m9_manager_bindings b WHERE b.invitation_id=p_invite_id AND b.client_id=p_client_id AND b.job_id=p_job_id
  AND b.version=p_version AND b.owner_id=p_actor_id AND b.manager_id=p_manager_id AND b.live AND b.scope_valid
  AND b.owner_grant_id=owner_grant AND b.owner_grant_ref=owner_grant AND b.manager_grant_id=manager_grant AND b.manager_grant_ref=manager_grant
  AND b.owner_ref=p_actor_id AND b.manager_ref=p_manager_id AND b.job_ref=p_job_id AND b.release_request_id=release_id AND b.release_ref=release_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Invitation request conflict.'; END IF;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION public.manager_create_invite(uuid,uuid,integer,uuid,uuid,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_create_invite(uuid,uuid,integer,uuid,uuid,text,uuid,uuid) TO service_role;
CREATE FUNCTION public.manager_redeem_invite(p_invite_id uuid,p_digest text,p_actor_id uuid,p_session_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE gated boolean; a talent_private.manager_access%ROWTYPE; b talent_private.m9_manager_bindings%ROWTYPE;
 owner_grant uuid; manager_grant uuid; release_id uuid;
BEGIN
 PERFORM talent_private.lock_manager_gates(); gated:=talent_private.m9_manager_gate();
 IF NOT gated THEN RETURN talent_private.manager_redeem_invite(p_invite_id,p_digest,p_actor_id,p_session_id); END IF;
 PERFORM talent_private.m9_manager_service_actor(p_actor_id,p_session_id);
 IF p_invite_id IS NULL OR p_digest IS NULL OR p_digest !~ '^[0-9a-f]{64}$' THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid manager invitation.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_invite_id AND manager_id=p_actor_id AND token_digest=p_digest;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 IF talent_private.m9_lock_account(a.owner_id) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 owner_grant:=talent_private.m9_manager_grant(a.owner_id,a.client_id,a.job_id,'recruiter',NULL);
 manager_grant:=talent_private.m9_manager_grant(p_actor_id,a.client_id,a.job_id,'hiring_manager',a.version);
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.job_id=a.job_id AND s.version=a.version
  AND s.client_id=a.client_id AND s.actor_id=a.owner_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM 1 FROM talent_private.manager_access x WHERE x.id=a.id AND x.manager_id=p_actor_id AND x.client_id=a.client_id
  AND x.job_id=a.job_id AND x.version=a.version AND x.owner_id=a.owner_id AND x.token_digest=p_digest FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 SELECT * INTO b FROM talent_private.m9_manager_bindings x WHERE x.invitation_id=a.id AND x.client_id=a.client_id AND x.job_id=a.job_id
  AND x.version=a.version AND x.owner_id=a.owner_id AND x.manager_id=p_actor_id AND x.live AND x.scope_valid
  AND x.owner_grant_id=owner_grant AND x.owner_grant_ref=owner_grant AND x.manager_grant_id=manager_grant AND x.manager_grant_ref=manager_grant
  AND x.owner_ref=a.owner_id AND x.manager_ref=p_actor_id AND x.job_ref=a.job_id AND x.release_request_id=release_id AND x.release_ref=release_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 RETURN talent_private.manager_redeem_invite(p_invite_id,p_digest,p_actor_id,p_session_id);
END $$;
REVOKE ALL ON FUNCTION public.manager_redeem_invite(uuid,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_redeem_invite(uuid,text,uuid,uuid) TO service_role;
-- Both signed manager access and the original invitation remain necessary.
CREATE OR REPLACE FUNCTION talent_private.lock_manager_access(p_id uuid,p_actor uuid) RETURNS talent_private.manager_access
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE gated boolean; a talent_private.manager_access%ROWTYPE; locked talent_private.manager_access%ROWTYPE;
 b talent_private.m9_manager_bindings%ROWTYPE; owner_grant uuid; manager_grant uuid; release_id uuid;
BEGIN
 gated:=talent_private.m9_manager_gate();
 IF gated THEN PERFORM talent_private.m9_manager_signed_actor(p_actor); END IF;
 IF talent_private.manager_account_available(p_actor) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_id AND manager_id=p_actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 IF talent_private.manager_owner_available(a.owner_id) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 IF gated AND talent_private.m9_lock_account(a.owner_id) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 IF gated THEN
  IF public.m9_access_check(a.client_id,a.job_id,'hiring_manager',a.version) IS DISTINCT FROM true THEN
   RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
  manager_grant:=talent_private.m9_manager_grant(p_actor,a.client_id,a.job_id,'hiring_manager',a.version);
  owner_grant:=talent_private.m9_manager_grant(a.owner_id,a.client_id,a.job_id,'recruiter',NULL);
  SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.job_id=a.job_id AND s.version=a.version
   AND s.client_id=a.client_id AND s.actor_id=a.owner_id FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 END IF;
 SELECT * INTO locked FROM talent_private.manager_access WHERE id=p_id AND manager_id=p_actor AND state='active' FOR SHARE;
 IF NOT FOUND OR locked.client_id<>a.client_id OR locked.job_id<>a.job_id OR locked.version<>a.version OR locked.owner_id<>a.owner_id THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 IF gated THEN
  SELECT * INTO b FROM talent_private.m9_manager_bindings x WHERE x.invitation_id=locked.id AND x.client_id=locked.client_id
   AND x.job_id=locked.job_id AND x.version=locked.version AND x.owner_id=locked.owner_id AND x.manager_id=p_actor AND x.live AND x.scope_valid
   AND x.owner_grant_id=owner_grant AND x.owner_grant_ref=owner_grant AND x.manager_grant_id=manager_grant AND x.manager_grant_ref=manager_grant
   AND x.owner_ref=locked.owner_id AND x.manager_ref=p_actor AND x.job_ref=locked.job_id AND x.release_request_id=release_id AND x.release_ref=release_id FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 END IF;
 PERFORM talent_private.manager_release(locked.client_id,locked.job_id,locked.version,locked.owner_id);
 RETURN locked;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_manager_access(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE OR REPLACE FUNCTION public.manager_list_grants() RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a record; result jsonb:='[]'::jsonb; gated boolean; n integer:=0;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_candidate_review_actor(); gated:=talent_private.m9_manager_gate();
 IF gated THEN PERFORM talent_private.m9_manager_signed_actor(actor); END IF;
 IF talent_private.manager_account_available(actor) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 FOR a IN SELECT ma.id,ma.owner_id FROM talent_private.manager_access ma JOIN public.talent_roles r ON r.id=ma.job_id
   AND r.client_id=ma.client_id AND r.owner_id=ma.owner_id AND r.status='Active'
   WHERE ma.manager_id=actor AND ma.state='active' AND (NOT gated OR EXISTS(
    SELECT 1 FROM talent_private.m9_manager_bindings b JOIN talent_private.m9_grants og ON og.id=b.owner_grant_id
     JOIN talent_private.m9_grants mg ON mg.id=b.manager_grant_id JOIN auth.users ou ON ou.id=b.owner_id
    WHERE b.invitation_id=ma.id AND b.client_id=ma.client_id AND b.job_id=ma.job_id AND b.version=ma.version
     AND b.owner_id=ma.owner_id AND b.manager_id=actor AND b.live AND b.scope_valid AND b.owner_ref=b.owner_id AND b.manager_ref=actor
     AND b.job_ref=b.job_id AND b.release_ref=b.release_request_id AND b.owner_grant_ref=b.owner_grant_id AND b.manager_grant_ref=b.manager_grant_id
     AND ou.email_confirmed_at IS NOT NULL AND ou.deleted_at IS NULL AND (ou.banned_until IS NULL OR ou.banned_until<=statement_timestamp())
     AND og.subject_id=b.owner_id AND og.subject_ref=b.owner_id AND og.client_id=b.client_id AND og.job_id=b.job_id AND og.job_ref=b.job_id AND og.role_name='recruiter' AND og.state='active'
     AND mg.subject_id=actor AND mg.subject_ref=actor AND mg.client_id=b.client_id AND mg.job_id=b.job_id AND mg.job_ref=b.job_id AND mg.role_name='hiring_manager' AND mg.release_version=b.version AND mg.release_job_ref=b.job_id AND mg.release_version_ref=b.version AND mg.state='active'))
   ORDER BY ma.created_at,ma.id LOOP
  n:=n+1; IF n>100 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Manager access capacity unavailable.'; END IF;
  BEGIN
   IF talent_private.manager_owner_available(a.owner_id) IS DISTINCT FROM true THEN CONTINUE; END IF;
   PERFORM talent_private.lock_manager_access(a.id,actor);
   result:=result||jsonb_build_array(talent_private.manager_access_json(a.id));
  EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL;
  END;
 END LOOP;
 RETURN jsonb_build_object('items',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_list_grants() FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_list_grants() TO authenticated;
CREATE OR REPLACE FUNCTION public.manager_owner_feedback(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; result jsonb:='[]'::jsonb; gated boolean; owner_grant uuid; release_id uuid; row record;
BEGIN
 PERFORM talent_private.lock_manager_gates(); gated:=talent_private.m9_manager_gate();
 IF gated AND public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF talent_private.manager_owner_available(actor) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid released version.'; END IF;
 IF NOT gated THEN
  PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,actor);
  SELECT coalesce(jsonb_agg(talent_private.manager_feedback_json(f.invitation_id,f.request_id) ORDER BY f.created_at,f.request_id),'[]'::jsonb) INTO result
   FROM talent_private.manager_feedback f JOIN talent_private.manager_access a ON a.id=f.invitation_id
   WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version;
  RETURN jsonb_build_object('items',result);
 END IF;
 owner_grant:=talent_private.m9_manager_grant(actor,p_client_id,p_job_id,'recruiter',NULL);
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.client_id=p_client_id AND s.job_id=p_job_id
  AND s.version=p_version AND s.actor_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,actor);
 FOR row IN SELECT f.invitation_id,f.request_id FROM talent_private.manager_feedback f
  JOIN talent_private.manager_access a ON a.id=f.invitation_id JOIN talent_private.m9_manager_bindings b ON b.invitation_id=a.id
  WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version
   AND b.client_id=a.client_id AND b.job_id=a.job_id AND b.version=a.version AND b.owner_id=actor AND b.manager_id=a.manager_id
   AND b.scope_valid AND b.owner_ref=actor AND b.manager_ref=b.manager_id AND b.job_ref=b.job_id AND b.release_ref=release_id
   AND b.owner_grant_ref=owner_grant AND f.actor_id=b.manager_id
  ORDER BY f.created_at,f.request_id FOR SHARE OF b LOOP
  result:=result||jsonb_build_array(talent_private.manager_feedback_json(row.invitation_id,row.request_id));
 END LOOP;
 RETURN jsonb_build_object('items',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_owner_feedback(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_owner_feedback(uuid,uuid,integer) TO authenticated;
CREATE OR REPLACE FUNCTION public.manager_owner_history(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; result jsonb:='[]'::jsonb; gated boolean; owner_grant uuid; release_id uuid; row record;
BEGIN
 PERFORM talent_private.lock_manager_gates(); gated:=talent_private.m9_manager_gate();
 IF gated AND public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF talent_private.manager_owner_available(actor) IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid released version.'; END IF;
 IF NOT gated THEN
  PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,actor);
  SELECT coalesce(jsonb_agg(jsonb_build_object('id',e.id,'invitation_id',e.invitation_id,'action',e.action,
   'actor_id',e.actor_id,'candidate_kind',e.candidate_kind,'candidate_id',e.candidate_id,'revision',e.revision,'created_at',e.created_at)
   ORDER BY e.id),'[]'::jsonb) INTO result FROM talent_private.manager_events e JOIN talent_private.manager_access a ON a.id=e.invitation_id
   WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version;
  RETURN jsonb_build_object('events',result);
 END IF;
 owner_grant:=talent_private.m9_manager_grant(actor,p_client_id,p_job_id,'recruiter',NULL);
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.client_id=p_client_id AND s.job_id=p_job_id
  AND s.version=p_version AND s.actor_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,actor);
 FOR row IN SELECT e.id,e.invitation_id,e.action,e.actor_id,e.candidate_kind,e.candidate_id,e.revision,e.created_at
  FROM talent_private.manager_events e JOIN talent_private.manager_access a ON a.id=e.invitation_id
  JOIN talent_private.m9_manager_bindings b ON b.invitation_id=a.id
  WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version
   AND b.client_id=a.client_id AND b.job_id=a.job_id AND b.version=a.version AND b.owner_id=actor AND b.manager_id=a.manager_id
   AND b.scope_valid AND b.owner_ref=actor AND b.manager_ref=b.manager_id AND b.job_ref=b.job_id AND b.release_ref=release_id
   AND b.owner_grant_ref=owner_grant ORDER BY e.id FOR SHARE OF b LOOP
  result:=result||jsonb_build_array(to_jsonb(row));
 END LOOP;
 RETURN jsonb_build_object('events',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_owner_history(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_owner_history(uuid,uuid,integer) TO authenticated;
-- Initial metadata-only independent audit; tightened after helper creation below.
CREATE FUNCTION public.m9_manager_binding_history(p_client_id uuid,p_job_id uuid,p_version integer,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; events jsonb; more boolean;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.manager_lock_owner_job(p_client_id,p_job_id);
 IF p_version IS NULL OR p_version<1 OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid history scope.'; END IF;
 PERFORM 1 FROM talent_private.shortlist_releases WHERE client_id=p_client_id AND job_id=p_job_id AND version=p_version AND actor_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY t.id DESC),'[]'::jsonb) INTO events FROM
  (SELECT e.id,e.invitation_id,e.client_id,e.job_id,e.version,e.owner_id,e.manager_id,e.action,e.actor_id,e.created_at
   FROM talent_private.m9_manager_binding_events e JOIN talent_private.m9_manager_bindings b ON b.invitation_id=e.invitation_id
   WHERE e.client_id=p_client_id AND e.job_id=p_job_id AND e.version=p_version AND e.owner_id=actor AND b.owner_ref=actor
   ORDER BY e.id DESC LIMIT 50 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_manager_binding_events e JOIN talent_private.m9_manager_bindings b ON b.invitation_id=e.invitation_id
  WHERE e.client_id=p_client_id AND e.job_id=p_job_id AND e.version=p_version AND e.owner_id=actor AND b.owner_ref=actor
  ORDER BY e.id DESC OFFSET p_offset+50 LIMIT 1) INTO more;
 RETURN jsonb_build_object('events',events,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_manager_binding_history(uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_manager_binding_history(uuid,uuid,integer,integer) TO authenticated;
-- Full invitation metadata requires the current scoped recruiter role after
-- activation. A NULL result means the pre-activation legacy path only.
CREATE FUNCTION talent_private.m9_manager_metadata_grant(p_client uuid,p_job uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; gated boolean;
BEGIN
 gated:=talent_private.m9_manager_gate();
 IF NOT gated THEN RETURN NULL; END IF;
 IF public.m9_access_check(p_client,p_job,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 actor:=auth.uid();
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job AND r.client_id=p_client AND r.owner_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 RETURN talent_private.m9_manager_grant(actor,p_client,p_job,'recruiter',NULL);
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_metadata_grant(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
ALTER FUNCTION public.manager_list_access(uuid,uuid,integer) SET SCHEMA talent_private;
ALTER FUNCTION public.manager_revoke_access(uuid,uuid,uuid,integer,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.manager_list_access(uuid,uuid,integer),talent_private.manager_revoke_access(uuid,uuid,uuid,integer,uuid)
 FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.manager_list_access(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE owner_grant uuid; actor uuid; release_id uuid; items jsonb:='[]'::jsonb; row record;
BEGIN
 PERFORM talent_private.lock_manager_gates(); owner_grant:=talent_private.m9_manager_metadata_grant(p_client_id,p_job_id);
 IF owner_grant IS NULL THEN RETURN talent_private.manager_list_access(p_client_id,p_job_id,p_version); END IF;
 actor:=talent_private.manager_lock_owner_job(p_client_id,p_job_id);
 IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid released version.'; END IF;
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.client_id=p_client_id AND s.job_id=p_job_id
  AND s.version=p_version AND s.actor_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 FOR row IN SELECT a.id FROM talent_private.manager_access a JOIN talent_private.m9_manager_bindings b ON b.invitation_id=a.id
  WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.version=p_version AND a.owner_id=actor
   AND b.client_id=a.client_id AND b.job_id=a.job_id AND b.version=a.version AND b.owner_id=actor AND b.manager_id=a.manager_id
   AND b.scope_valid AND b.owner_ref=actor AND b.manager_ref=b.manager_id AND b.job_ref=b.job_id AND b.release_ref=release_id
   AND b.owner_grant_ref=owner_grant ORDER BY a.created_at,a.id FOR SHARE OF b LOOP
  items:=items||jsonb_build_array(talent_private.manager_access_json(row.id));
 END LOOP;
 RETURN jsonb_build_object('items',items);
END $$;
REVOKE ALL ON FUNCTION public.manager_list_access(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_list_access(uuid,uuid,integer) TO authenticated;
CREATE FUNCTION public.manager_revoke_access(p_client_id uuid,p_job_id uuid,p_invite_id uuid,p_expected_revision integer,p_request_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE owner_grant uuid; actor uuid; a talent_private.manager_access%ROWTYPE; release_id uuid;
BEGIN
 PERFORM talent_private.lock_manager_gates(); owner_grant:=talent_private.m9_manager_metadata_grant(p_client_id,p_job_id);
 IF owner_grant IS NULL THEN RETURN talent_private.manager_revoke_access(p_client_id,p_job_id,p_invite_id,p_expected_revision,p_request_id); END IF;
 actor:=talent_private.manager_lock_owner_job(p_client_id,p_job_id);
 IF p_invite_id IS NULL OR p_request_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<1 OR p_expected_revision>2 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revocation.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_invite_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.client_id=p_client_id AND s.job_id=p_job_id
  AND s.version=a.version AND s.actor_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM 1 FROM talent_private.manager_access x WHERE x.id=a.id AND x.client_id=a.client_id AND x.job_id=a.job_id
  AND x.version=a.version AND x.owner_id=actor AND x.manager_id=a.manager_id FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM 1 FROM talent_private.m9_manager_bindings b WHERE b.invitation_id=a.id AND b.client_id=a.client_id AND b.job_id=a.job_id
  AND b.version=a.version AND b.owner_id=actor AND b.manager_id=a.manager_id AND b.scope_valid AND b.owner_ref=actor
  AND b.manager_ref=b.manager_id AND b.job_ref=b.job_id AND b.release_ref=release_id AND b.owner_grant_ref=owner_grant FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 RETURN talent_private.manager_revoke_access(p_client_id,p_job_id,p_invite_id,p_expected_revision,p_request_id);
END $$;
REVOKE ALL ON FUNCTION public.manager_revoke_access(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.manager_revoke_access(uuid,uuid,uuid,integer,uuid) TO authenticated;

-- Full binding history is subject to the same role and original-incarnation
-- rules as full invitation metadata. Offboarding below exposes only opaque IDs.
CREATE OR REPLACE FUNCTION public.m9_manager_binding_history(p_client_id uuid,p_job_id uuid,p_version integer,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; owner_grant uuid; release_id uuid; events jsonb:='[]'::jsonb; n integer:=0; row record;
BEGIN
 PERFORM talent_private.lock_manager_gates(); owner_grant:=talent_private.m9_manager_metadata_grant(p_client_id,p_job_id);
 actor:=talent_private.manager_lock_owner_job(p_client_id,p_job_id);
 IF p_version IS NULL OR p_version<1 OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid history scope.'; END IF;
 SELECT s.request_id INTO release_id FROM talent_private.shortlist_releases s WHERE s.client_id=p_client_id AND s.job_id=p_job_id
  AND s.version=p_version AND s.actor_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 IF owner_grant IS NULL THEN RETURN jsonb_build_object('events',events,'has_more',false); END IF;
 FOR row IN SELECT e.id,e.invitation_id,e.client_id,e.job_id,e.version,e.owner_id,e.manager_id,e.action,e.actor_id,e.created_at
  FROM talent_private.m9_manager_binding_events e JOIN talent_private.m9_manager_bindings b ON b.invitation_id=e.invitation_id
  WHERE e.client_id=p_client_id AND e.job_id=p_job_id AND e.version=p_version AND e.owner_id=actor
   AND b.client_id=e.client_id AND b.job_id=e.job_id AND b.version=e.version AND b.owner_id=actor AND b.manager_id=e.manager_id
   AND b.scope_valid AND b.owner_ref=actor AND b.manager_ref=b.manager_id AND b.job_ref=b.job_id AND b.release_ref=release_id
   AND b.owner_grant_ref=owner_grant ORDER BY e.id DESC LIMIT 51 OFFSET p_offset FOR SHARE OF b LOOP
  n:=n+1; IF n<=50 THEN events:=events||jsonb_build_array(to_jsonb(row)); END IF;
 END LOOP;
 RETURN jsonb_build_object('events',events,'has_more',n>50);
END $$;

-- After cutover, a confirmed signed owner can identify and revoke opaque
-- invitations, including old unbound invitations, while the role gate is paused.
-- The legacy manager workspace gate must remain enabled for this offboarding.
CREATE FUNCTION talent_private.m9_manager_offboarding_owner(p_client uuid,p_job uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE latched boolean;
BEGIN
 PERFORM talent_private.lock_manager_gates();
 SELECT activated INTO latched FROM talent_private.m9_manager_role_gate WHERE singleton FOR SHARE;
 IF latched IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Manager offboarding unavailable.'; END IF;
 RETURN talent_private.manager_lock_owner_job(p_client,p_job);
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_manager_offboarding_owner(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_manager_offboarding_list(p_client_id uuid,p_job_id uuid,p_version integer,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; items jsonb:='[]'::jsonb; n integer:=0; row record;
BEGIN
 actor:=talent_private.m9_manager_offboarding_owner(p_client_id,p_job_id);
 IF p_version IS NULL OR p_version<1 OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offboarding scope.'; END IF;
 PERFORM 1 FROM talent_private.shortlist_releases WHERE client_id=p_client_id AND job_id=p_job_id AND version=p_version AND actor_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 FOR row IN SELECT a.id,a.state,a.revision FROM talent_private.manager_access a
  WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.version=p_version AND a.owner_id=actor
  ORDER BY a.id LIMIT 51 OFFSET p_offset FOR SHARE LOOP
  n:=n+1; IF n<=50 THEN items:=items||jsonb_build_array(to_jsonb(row)); END IF;
 END LOOP;
 RETURN jsonb_build_object('items',items,'has_more',n>50);
END $$;
REVOKE ALL ON FUNCTION public.m9_manager_offboarding_list(uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_manager_offboarding_list(uuid,uuid,integer,integer) TO authenticated;
CREATE FUNCTION public.m9_manager_offboarding_revoke(p_client_id uuid,p_job_id uuid,p_invite_id uuid,p_expected_revision integer,p_request_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE raw jsonb;
BEGIN
 PERFORM talent_private.m9_manager_offboarding_owner(p_client_id,p_job_id);
 raw:=talent_private.manager_revoke_access(p_client_id,p_job_id,p_invite_id,p_expected_revision,p_request_id);
 RETURN jsonb_build_object('id',raw->'id','state',raw->'state','revision',raw->'revision');
END $$;
REVOKE ALL ON FUNCTION public.m9_manager_offboarding_revoke(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_manager_offboarding_revoke(uuid,uuid,uuid,integer,uuid) TO authenticated;
