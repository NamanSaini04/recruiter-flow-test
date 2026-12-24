-- Isolated-development role-assignment foundation. This migration deliberately
-- does not change existing RLS policies, RPC grants, Storage or user metadata.
-- Assignments here do not authorize any existing endpoint. Never enable its
-- database gate on a remote database; it cannot inspect application env flags.
CREATE TABLE talent_private.m9_access_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.m9_access_gate(singleton) VALUES (true);

CREATE TABLE talent_private.m9_admins (
 user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE talent_private.m9_grants (
 id uuid PRIMARY KEY, subject_id uuid NOT NULL, subject_ref uuid REFERENCES auth.users(id) ON DELETE SET NULL,
 client_id uuid NOT NULL, job_id uuid NOT NULL, job_ref uuid REFERENCES public.talent_roles(id) ON DELETE SET NULL,
 role_name text NOT NULL CHECK (role_name IN ('recruiter','interviewer','hiring_manager')),
 release_version integer, release_job_ref uuid, release_version_ref integer,
 state text NOT NULL DEFAULT 'active' CHECK (state IN ('active','revoked')),
 revision integer NOT NULL DEFAULT 1 CHECK (revision IN (1,2)),
 created_by uuid NOT NULL, create_request_id uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 revoked_by uuid, revoke_request_id uuid, revoked_at timestamptz,
 FOREIGN KEY(release_job_ref,release_version_ref) REFERENCES talent_private.shortlist_releases(job_id,version) ON DELETE SET NULL,
 CHECK(subject_ref IS NULL OR subject_ref=subject_id),
 CHECK(job_ref IS NULL OR job_ref=job_id),
 CHECK ((role_name='hiring_manager' AND release_version IS NOT NULL AND release_version BETWEEN 1 AND 2147483647)
     OR (role_name<>'hiring_manager' AND release_version IS NULL)),
 CHECK ((role_name='hiring_manager' AND ((release_job_ref IS NULL AND release_version_ref IS NULL)
                                         OR (release_job_ref IS NOT NULL AND release_version_ref IS NOT NULL
                                             AND release_job_ref=job_id AND release_version_ref=release_version)))
     OR (role_name<>'hiring_manager' AND release_job_ref IS NULL AND release_version_ref IS NULL)),
 CHECK ((state='active' AND revision=1 AND revoked_by IS NULL AND revoke_request_id IS NULL AND revoked_at IS NULL)
     OR (state='revoked' AND revision=2 AND revoked_by IS NOT NULL AND revoke_request_id IS NOT NULL AND revoked_at IS NOT NULL)),
 UNIQUE(created_by,create_request_id)
);
CREATE UNIQUE INDEX m9_active_grant_unique ON talent_private.m9_grants
 (subject_id,client_id,job_id,role_name,coalesce(release_version,0))
 WHERE state='active' AND subject_ref IS NOT NULL AND job_ref IS NOT NULL
   AND (role_name<>'hiring_manager' OR release_job_ref IS NOT NULL);
CREATE UNIQUE INDEX m9_revoke_request_unique ON talent_private.m9_grants(revoked_by,revoke_request_id)
 WHERE revoked_by IS NOT NULL;
CREATE INDEX m9_grants_job_idx ON talent_private.m9_grants(client_id,job_id,created_at,id);
CREATE INDEX m9_grants_subject_idx ON talent_private.m9_grants(subject_id,client_id,job_id,state);

CREATE TABLE talent_private.m9_access_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 actor_id uuid, subject_id uuid NOT NULL, action text NOT NULL CHECK (action IN ('bootstrap','admin_revoked','grant','revoke','scope_detached')),
 grant_id uuid, client_id uuid, job_id uuid, role_name text NOT NULL, release_version integer,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK ((action IN ('bootstrap','admin_revoked') AND actor_id IS NULL AND grant_id IS NULL AND client_id IS NULL AND job_id IS NULL
         AND role_name='admin' AND release_version IS NULL)
    OR (action IN ('grant','revoke') AND actor_id IS NOT NULL AND grant_id IS NOT NULL AND client_id IS NOT NULL AND job_id IS NOT NULL)
    OR (action='scope_detached' AND actor_id IS NULL AND grant_id IS NOT NULL AND client_id IS NOT NULL AND job_id IS NOT NULL))
);
CREATE INDEX m9_events_job_idx ON talent_private.m9_access_events(client_id,job_id,id);
REVOKE ALL ON talent_private.m9_access_gate,talent_private.m9_admins,talent_private.m9_grants,talent_private.m9_access_events
 FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.m9_access_events_id_seq FROM PUBLIC,anon,authenticated,service_role;

-- Record removal even when Auth deletes an account and cascades its Admin
-- row. A database/system operation has no verified application-session actor.
CREATE FUNCTION talent_private.m9_audit_admin_removal() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 INSERT INTO talent_private.m9_access_events(subject_id,action,role_name) VALUES(OLD.user_id,'admin_revoked','admin');
 RETURN OLD;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_audit_admin_removal() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_admin_removal_audit BEFORE DELETE ON talent_private.m9_admins
 FOR EACH ROW EXECUTE FUNCTION talent_private.m9_audit_admin_removal();

-- Client reassignment is not exposed to authenticated users by existing
-- column grants. If a privileged operation does it, permanently detach old
-- job assignments even while the development gate is off. Returning the job
-- to its former client must not revive those assignments. No application
-- actor is inferred for this database-level lifecycle operation.
CREATE FUNCTION talent_private.m9_detach_reassigned_job() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 WITH detached AS (
  UPDATE talent_private.m9_grants SET job_ref=NULL
   WHERE job_ref=OLD.id AND state='active'
   RETURNING id,subject_id,client_id,job_id,role_name,release_version
 )
 INSERT INTO talent_private.m9_access_events(subject_id,action,grant_id,client_id,job_id,role_name,release_version)
  SELECT subject_id,'scope_detached',id,client_id,job_id,role_name,release_version FROM detached;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_detach_reassigned_job() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_detach_reassigned_job AFTER UPDATE OF client_id ON public.talent_roles
 FOR EACH ROW WHEN (OLD.client_id IS DISTINCT FROM NEW.client_id)
 EXECUTE FUNCTION talent_private.m9_detach_reassigned_job();

-- This explicit, audited bootstrap requires database-owner access. It is not
-- granted to API roles, including service_role; no email or metadata can
-- create an administrator. MFA may be enrolled after this offline operation,
-- but the account cannot exercise an administrative RPC without AAL2.
CREATE FUNCTION talent_private.m9_bootstrap_admin(p_user_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_user_id IS NULL OR p_user_id='00000000-0000-0000-0000-000000000000'::uuid THEN
  RAISE EXCEPTION 'Invalid bootstrap principal.'; END IF;
 PERFORM 1 FROM auth.users u WHERE u.id=p_user_id AND u.deleted_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Bootstrap principal unavailable.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_user_id::text,734111));
 INSERT INTO talent_private.m9_admins(user_id) VALUES (p_user_id) ON CONFLICT DO NOTHING;
 IF FOUND THEN INSERT INTO talent_private.m9_access_events(subject_id,action,role_name) VALUES(p_user_id,'bootstrap','admin'); END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_bootstrap_admin(uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Administrative offboarding is likewise database-owner-only; its action is
-- recorded without fabricating a web-session actor for an offline operator.
CREATE FUNCTION talent_private.m9_revoke_admin(p_user_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_user_id IS NULL OR p_user_id='00000000-0000-0000-0000-000000000000'::uuid THEN
  RAISE EXCEPTION 'Invalid administrator.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_user_id::text,734111));
 DELETE FROM talent_private.m9_admins WHERE user_id=p_user_id;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_revoke_admin(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_lock_gate() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE ready boolean;
BEGIN
 SELECT enabled INTO ready FROM talent_private.m9_access_gate WHERE singleton FOR SHARE;
 IF ready IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Access foundation unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_lock_gate() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_lock_account(p_user_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM 1 FROM auth.users u WHERE u.id=p_user_id AND u.email_confirmed_at IS NOT NULL AND u.deleted_at IS NULL
  AND (u.banned_until IS NULL OR u.banned_until<=statement_timestamp()) FOR SHARE;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_lock_account(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_lock_actor() RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid;
BEGIN
 actor:=talent_private.lock_candidate_review_actor();
 IF talent_private.m9_lock_account(actor) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_lock_actor() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_lock_admin() RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid;
BEGIN
 actor:=talent_private.m9_lock_actor();
 IF auth.jwt()->>'aal' IS DISTINCT FROM 'aal2' THEN
  RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator verification required.'; END IF;
 PERFORM 1 FROM talent_private.m9_admins a WHERE a.user_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator access unavailable.'; END IF;
 -- AAL2 comes from signed PostgREST claims and at least one current verified
 -- factor is required. This does not bind the claim to a particular factor:
 -- a removed factor and another still-verified factor may leave an old token
 -- usable until expiry/refresh. Real Auth factor/session revocation behavior
 -- must be verified before any broader enablement.
 PERFORM 1 FROM auth.mfa_factors f WHERE f.user_id=actor AND f.status='verified' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator verification required.'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_lock_admin() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_grant_json(p_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('id',g.id,'subject_id',g.subject_id,'client_id',g.client_id,'job_id',g.job_id,
  'role_name',g.role_name,'release_version',g.release_version,
  'state',CASE WHEN g.state='revoked' THEN 'revoked' WHEN g.subject_ref IS NULL OR g.job_ref IS NULL
    OR (g.role_name='hiring_manager' AND g.release_job_ref IS NULL) THEN 'scope_unavailable' ELSE 'active' END,
  'revision',g.revision,
  'created_by',g.created_by,'created_at',g.created_at,'revoked_by',g.revoked_by,'revoked_at',g.revoked_at)
 FROM talent_private.m9_grants g WHERE g.id=p_id
$$;
REVOKE ALL ON FUNCTION talent_private.m9_grant_json(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_access_grant(p_id uuid,p_request_id uuid,p_subject_id uuid,p_client_id uuid,p_job_id uuid,
 p_role_name text,p_release_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; prior talent_private.m9_grants%ROWTYPE;
BEGIN
 PERFORM talent_private.m9_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_id IS NULL OR p_request_id IS NULL OR p_subject_id IS NULL OR p_client_id IS NULL OR p_job_id IS NULL
  OR p_id='00000000-0000-0000-0000-000000000000'::uuid OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid
  OR p_subject_id='00000000-0000-0000-0000-000000000000'::uuid
  OR p_role_name IS NULL OR p_role_name NOT IN ('recruiter','interviewer','hiring_manager')
  OR (p_role_name='hiring_manager' AND (p_release_version IS NULL OR p_release_version<1))
  OR (p_role_name<>'hiring_manager' AND p_release_version IS NOT NULL) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid role assignment.'; END IF;
 -- Serializes all creates for a job, including same-ID requests with
 -- different payloads, without relying on application-side locks.
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734110));
 SELECT * INTO prior FROM talent_private.m9_grants WHERE id=p_id OR (created_by=actor AND create_request_id=p_request_id) FOR UPDATE;
 IF FOUND THEN
  IF prior.id<>p_id OR prior.created_by<>actor OR prior.create_request_id<>p_request_id OR prior.subject_id<>p_subject_id
   OR prior.client_id<>p_client_id OR prior.job_id<>p_job_id OR prior.role_name<>p_role_name
   OR prior.release_version IS DISTINCT FROM p_release_version THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment request conflict.'; END IF;
  RETURN talent_private.m9_grant_json(prior.id);
 END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Job unavailable.'; END IF;
 IF talent_private.m9_lock_account(p_subject_id) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Account unavailable.'; END IF;
 IF p_role_name='hiring_manager' THEN
  PERFORM 1 FROM talent_private.shortlist_releases s WHERE s.job_id=p_job_id AND s.client_id=p_client_id AND s.version=p_release_version FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Release unavailable.'; END IF;
 END IF;
 INSERT INTO talent_private.m9_grants(id,subject_id,subject_ref,client_id,job_id,job_ref,role_name,release_version,
  release_job_ref,release_version_ref,created_by,create_request_id)
 VALUES(p_id,p_subject_id,p_subject_id,p_client_id,p_job_id,p_job_id,p_role_name,p_release_version,
  CASE WHEN p_role_name='hiring_manager' THEN p_job_id ELSE NULL END,p_release_version,actor,p_request_id);
 INSERT INTO talent_private.m9_access_events(actor_id,subject_id,action,grant_id,client_id,job_id,role_name,release_version)
 VALUES(actor,p_subject_id,'grant',p_id,p_client_id,p_job_id,p_role_name,p_release_version);
 RETURN talent_private.m9_grant_json(p_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.m9_access_grant(uuid,uuid,uuid,uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_access_revoke(p_id uuid,p_client_id uuid,p_job_id uuid,p_expected_revision integer,p_request_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; g talent_private.m9_grants%ROWTYPE;
BEGIN
 PERFORM talent_private.m9_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_id IS NULL OR p_client_id IS NULL OR p_job_id IS NULL OR p_expected_revision IS DISTINCT FROM 1
  OR p_request_id IS NULL OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revocation.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734110));
 SELECT * INTO g FROM talent_private.m9_grants WHERE id=p_id AND client_id=p_client_id AND job_id=p_job_id FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assignment unavailable.'; END IF;
 IF g.state='revoked' THEN
  IF g.revoked_by=actor AND g.revoke_request_id=p_request_id THEN RETURN talent_private.m9_grant_json(g.id); END IF;
  RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment changed.'; END IF;
 UPDATE talent_private.m9_grants SET state='revoked',revision=2,revoked_by=actor,revoke_request_id=p_request_id,revoked_at=clock_timestamp() WHERE id=g.id;
 INSERT INTO talent_private.m9_access_events(actor_id,subject_id,action,grant_id,client_id,job_id,role_name,release_version)
 VALUES(actor,g.subject_id,'revoke',g.id,g.client_id,g.job_id,g.role_name,g.release_version);
 RETURN talent_private.m9_grant_json(g.id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Revocation request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.m9_access_revoke(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_access_list(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean;
BEGIN
 PERFORM talent_private.m9_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assignment scope.'; END IF;
 SELECT coalesce(jsonb_agg(talent_private.m9_grant_json(t.id) ORDER BY t.created_at,t.id),'[]'::jsonb) INTO items
 FROM (SELECT id,created_at FROM talent_private.m9_grants WHERE client_id=p_client_id AND job_id=p_job_id
       ORDER BY created_at,id LIMIT 50 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_grants WHERE client_id=p_client_id AND job_id=p_job_id
               ORDER BY created_at,id OFFSET p_offset+50 LIMIT 1) INTO more;
 RETURN jsonb_build_object('items',items,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_access_list(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_access_history(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; events jsonb; more boolean;
BEGIN
 PERFORM talent_private.m9_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid history scope.'; END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY t.id DESC),'[]'::jsonb) INTO events
 FROM (SELECT id,actor_id,subject_id,action,grant_id,client_id,job_id,role_name,release_version,created_at
       FROM talent_private.m9_access_events WHERE client_id=p_client_id AND job_id=p_job_id
       ORDER BY id DESC LIMIT 50 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_access_events WHERE client_id=p_client_id AND job_id=p_job_id
               ORDER BY id DESC OFFSET p_offset+50 LIMIT 1) INTO more;
 RETURN jsonb_build_object('events',events,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_access_history(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

-- This is an exact-scope introspection result only. It does not grant access
-- to any existing recruiter, interviewer, manager or candidate endpoint.
CREATE FUNCTION public.m9_access_check(p_client_id uuid,p_job_id uuid,p_role_name text,p_release_version integer) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid;
BEGIN
 PERFORM talent_private.m9_lock_gate(); actor:=talent_private.m9_lock_actor();
 -- Bootstrap and self-check serialize on actor identity so a concurrently
 -- bootstrapped administrator cannot bypass the admin AAL2 rule here.
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734111));
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN PERFORM talent_private.m9_lock_admin(); END IF;
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_role_name IS NULL OR p_role_name NOT IN ('recruiter','interviewer','hiring_manager')
  OR (p_role_name='hiring_manager' AND (p_release_version IS NULL OR p_release_version<1))
  OR (p_role_name<>'hiring_manager' AND p_release_version IS NOT NULL) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assignment scope.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id FOR SHARE;
 IF NOT FOUND THEN RETURN false; END IF;
 PERFORM 1 FROM talent_private.m9_grants g WHERE g.subject_id=actor AND g.subject_ref=actor
  AND g.client_id=p_client_id AND g.job_id=p_job_id AND g.job_ref=p_job_id
  AND g.role_name=p_role_name AND g.release_version IS NOT DISTINCT FROM p_release_version AND g.state='active'
  AND (g.role_name<>'hiring_manager' OR (g.release_job_ref=p_job_id AND g.release_version_ref=p_release_version)) FOR SHARE;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION public.m9_access_check(uuid,uuid,text,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_access_grant(uuid,uuid,uuid,uuid,uuid,text,integer),
 public.m9_access_revoke(uuid,uuid,uuid,integer,uuid),public.m9_access_list(uuid,uuid,integer),
 public.m9_access_history(uuid,uuid,integer),public.m9_access_check(uuid,uuid,text,integer) TO authenticated;
