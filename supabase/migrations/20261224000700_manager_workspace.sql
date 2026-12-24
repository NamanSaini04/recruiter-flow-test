-- Isolated-development manager access. No invitation is delivered by this
-- migration; an authenticated, confirmed local Auth user must redeem a
-- one-use manually transferred code. Existing shortlist snapshots remain
-- private and immutable. The independent gate is false on installation.
CREATE TABLE talent_private.manager_dev_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.manager_dev_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.manager_dev_gate FROM PUBLIC,anon,authenticated,service_role;

CREATE TABLE talent_private.manager_access (
 id uuid PRIMARY KEY, client_id uuid NOT NULL, job_id uuid NOT NULL,
 version integer NOT NULL CHECK(version>0), owner_id uuid NOT NULL,
 manager_id uuid NOT NULL, token_digest text NOT NULL UNIQUE CHECK(token_digest ~ '^[0-9a-f]{64}$'),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','active','revoked')),
 revision integer NOT NULL DEFAULT 1 CHECK(revision BETWEEN 1 AND 3),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL,
 redeemed_session_id uuid,
 revoked_request_id uuid, revoked_expected_revision integer,
 FOREIGN KEY(job_id,version) REFERENCES talent_private.shortlist_releases(job_id,version) ON DELETE RESTRICT,
 CHECK(owner_id<>manager_id),
 CHECK((state='revoked')=(revoked_request_id IS NOT NULL AND revoked_expected_revision IS NOT NULL))
);
CREATE INDEX manager_access_owner_idx ON talent_private.manager_access(job_id,version,owner_id,created_at,id);
CREATE INDEX manager_access_manager_idx ON talent_private.manager_access(manager_id,state,created_at,id);

CREATE TABLE talent_private.manager_feedback (
 invitation_id uuid NOT NULL REFERENCES talent_private.manager_access(id) ON DELETE RESTRICT,
 candidate_kind text NOT NULL CHECK(candidate_kind IN ('apply','hunt')),
 candidate_id uuid NOT NULL, revision integer NOT NULL CHECK(revision BETWEEN 1 AND 100),
 request_id uuid NOT NULL, expected_revision integer NOT NULL CHECK(expected_revision BETWEEN 0 AND 99),
 actor_id uuid NOT NULL, strengths text NOT NULL, concerns text NOT NULL, questions text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(invitation_id,candidate_kind,candidate_id,revision), UNIQUE(invitation_id,request_id)
);
CREATE TABLE talent_private.manager_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 invitation_id uuid NOT NULL REFERENCES talent_private.manager_access(id) ON DELETE RESTRICT,
 action text NOT NULL CHECK(action IN ('invited','accepted','revoked','feedback')),
 actor_id uuid NOT NULL, candidate_kind text, candidate_id uuid, revision integer,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK ((action='feedback' AND candidate_kind IN ('apply','hunt') AND candidate_id IS NOT NULL AND revision>0)
     OR (action<>'feedback' AND candidate_kind IS NULL AND candidate_id IS NULL AND revision IS NULL))
);
CREATE INDEX manager_events_access_idx ON talent_private.manager_events(invitation_id,id);
REVOKE ALL ON talent_private.manager_access,talent_private.manager_feedback,talent_private.manager_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.manager_events_id_seq FROM PUBLIC,anon,authenticated,service_role;

-- Follow the existing assessment/interview/psych gate ordering before taking
-- the manager gate, session, role, release and access locks.
CREATE FUNCTION talent_private.lock_manager_gates() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE ready boolean;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 SELECT enabled INTO ready FROM talent_private.manager_dev_gate WHERE singleton FOR SHARE;
 IF ready IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Manager workspace unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_manager_gates() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.manager_service_session(p_actor_id uuid,p_session_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_actor_id IS NULL OR p_session_id IS NULL THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=p_actor_id
  AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.manager_service_session(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Direct PostgREST RPCs must not rely solely on a previously issued JWT.
-- Keep the current Auth account row locked while verifying that the manager
-- is confirmed, not soft-deleted and not currently banned.
CREATE FUNCTION talent_private.manager_account_available(p_actor_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM 1 FROM auth.users u WHERE u.id=p_actor_id AND u.email_confirmed_at IS NOT NULL
  AND u.deleted_at IS NULL AND (u.banned_until IS NULL OR u.banned_until<=statement_timestamp()) FOR SHARE;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION talent_private.manager_account_available(uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Owners retain the platform's existing confirmation policy, but a deleted or
-- currently banned account cannot issue or authorize manager access. Hold the
-- row lock for the whole transaction so a concurrent ban serializes with use.
CREATE FUNCTION talent_private.manager_owner_available(p_actor_id uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM 1 FROM auth.users u WHERE u.id=p_actor_id AND u.deleted_at IS NULL
  AND (u.banned_until IS NULL OR u.banned_until<=statement_timestamp()) FOR SHARE;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION talent_private.manager_owner_available(uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Owners must be able to discover and revoke their own access records even
-- while a job is closed, preventing a later reactivation from restoring a
-- grant they could not revoke. This helper must never authorize snapshot or
-- feedback access; it is used only for metadata list and revocation.
CREATE FUNCTION talent_private.manager_lock_owner_job(p_client_id uuid,p_job_id uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid;
BEGIN
 actor:=talent_private.lock_candidate_review_actor();
 IF talent_private.manager_owner_available(actor) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.manager_lock_owner_job(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.manager_release(p_client_id uuid,p_job_id uuid,p_version integer,p_owner_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE saved talent_private.shortlist_releases%ROWTYPE;
BEGIN
 SELECT * INTO saved FROM talent_private.shortlist_releases WHERE client_id=p_client_id AND job_id=p_job_id
  AND version=p_version AND actor_id=p_owner_id;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 IF saved.has_hunt_assessment THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
 PERFORM talent_private.require_shortlist_capture_snapshot(saved.snapshot);
 RETURN saved.snapshot;
END $$;
REVOKE ALL ON FUNCTION talent_private.manager_release(uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.manager_access_json(p_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('id',a.id,'client_id',a.client_id,'job_id',a.job_id,'version',a.version,
  'owner_id',a.owner_id,'manager_id',a.manager_id,'state',a.state,'revision',a.revision,
  'created_at',a.created_at,'expires_at',a.expires_at)
 FROM talent_private.manager_access a WHERE a.id=p_id
$$;
REVOKE ALL ON FUNCTION talent_private.manager_access_json(uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Reserve enough audit capacity for acceptance and revocation before issuing
-- an invitation. Capacity is a local prototype availability bound, not a
-- retention policy. All writers serialize on the same job/version lock.
CREATE FUNCTION talent_private.lock_manager_capacity(p_job_id uuid,p_version integer,p_needed integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE used bigint; reserved bigint;
BEGIN
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text||':'||p_version::text,734104));
 SELECT count(*) INTO used FROM talent_private.manager_events e JOIN talent_private.manager_access a ON a.id=e.invitation_id
  WHERE a.job_id=p_job_id AND a.version=p_version;
 SELECT coalesce(sum(CASE state WHEN 'pending' THEN 2 WHEN 'active' THEN 1 ELSE 0 END),0) INTO reserved
  FROM talent_private.manager_access WHERE job_id=p_job_id AND version=p_version;
 IF used+reserved+p_needed>250 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Manager audit capacity unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_manager_capacity(uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;

-- Called only after the signed-in manager session is locked. Looking up the
-- scope without a row lock lets us acquire role before access, matching owner
-- revocation and avoiding a role/access deadlock.
CREATE FUNCTION talent_private.lock_manager_access(p_id uuid,p_actor uuid) RETURNS talent_private.manager_access
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.manager_access%ROWTYPE; locked talent_private.manager_access%ROWTYPE;
BEGIN
 IF talent_private.manager_account_available(p_actor) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_id AND manager_id=p_actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 IF talent_private.manager_owner_available(a.owner_id) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 SELECT * INTO locked FROM talent_private.manager_access WHERE id=p_id AND manager_id=p_actor AND state='active' FOR SHARE;
 IF NOT FOUND OR locked.client_id<>a.client_id OR locked.job_id<>a.job_id OR locked.version<>a.version OR locked.owner_id<>a.owner_id THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 PERFORM talent_private.manager_release(locked.client_id,locked.job_id,locked.version,locked.owner_id);
 RETURN locked;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_manager_access(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Issuance is service-only so application clients cannot choose a weak digest.
-- The backend verifies Auth first and supplies a freshly generated code digest;
-- the database independently rechecks actor, session, owner and recipient.
CREATE FUNCTION public.manager_create_invite(p_client_id uuid,p_job_id uuid,p_version integer,p_invite_id uuid,
 p_manager_id uuid,p_digest text,p_actor_id uuid,p_session_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE prior talent_private.manager_access%ROWTYPE; ts timestamptz;
BEGIN
 PERFORM talent_private.lock_manager_gates();
 PERFORM talent_private.manager_service_session(p_actor_id,p_session_id);
 IF talent_private.manager_owner_available(p_actor_id) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_version IS NULL OR p_version<1 OR p_invite_id IS NULL
  OR p_manager_id IS NULL OR p_manager_id=p_actor_id OR p_digest IS NULL OR p_digest !~ '^[0-9a-f]{64}$' THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid manager invitation.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=p_actor_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
 PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,p_actor_id);
 IF talent_private.manager_account_available(p_manager_id) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Confirmed local account unavailable.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_invite_id::text,734100));
 SELECT * INTO prior FROM talent_private.manager_access WHERE id=p_invite_id FOR UPDATE;
 IF FOUND THEN
  IF prior.client_id<>p_client_id OR prior.job_id<>p_job_id OR prior.version<>p_version OR prior.owner_id<>p_actor_id
    OR prior.manager_id<>p_manager_id OR prior.token_digest<>p_digest THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Invitation request conflict.'; END IF;
  RETURN talent_private.manager_access_json(prior.id);
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734101));
 IF EXISTS(SELECT 1 FROM talent_private.manager_access WHERE job_id=p_job_id AND version=p_version
   AND owner_id=p_actor_id AND manager_id=p_manager_id
   AND (state='active' OR (state='pending' AND expires_at>clock_timestamp()))) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Manager already has access or an open invitation.'; END IF;
 IF (SELECT count(*) FROM talent_private.manager_access WHERE job_id=p_job_id)>=100 THEN
  RAISE SQLSTATE 'PT429' USING MESSAGE='Manager invitation capacity unavailable.'; END IF;
 PERFORM talent_private.lock_manager_capacity(p_job_id,p_version,3);
 ts:=clock_timestamp();
 INSERT INTO talent_private.manager_access(id,client_id,job_id,version,owner_id,manager_id,token_digest,created_at,expires_at)
 VALUES(p_invite_id,p_client_id,p_job_id,p_version,p_actor_id,p_manager_id,p_digest,ts,ts+interval '15 minutes');
 INSERT INTO talent_private.manager_events(invitation_id,action,actor_id) VALUES(p_invite_id,'invited',p_actor_id);
 RETURN talent_private.manager_access_json(p_invite_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Invitation request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.manager_create_invite(uuid,uuid,integer,uuid,uuid,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_redeem_invite(p_invite_id uuid,p_digest text,p_actor_id uuid,p_session_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.manager_access%ROWTYPE;
BEGIN
 PERFORM talent_private.lock_manager_gates();
 PERFORM talent_private.manager_service_session(p_actor_id,p_session_id);
 IF p_invite_id IS NULL OR p_digest IS NULL OR p_digest !~ '^[0-9a-f]{64}$' THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid manager invitation.'; END IF;
 IF talent_private.manager_account_available(p_actor_id) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Invitation unavailable.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_invite_id AND manager_id=p_actor_id AND token_digest=p_digest;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Invitation unavailable.'; END IF;
 IF talent_private.manager_owner_available(a.owner_id) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Invitation unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=a.job_id AND r.client_id=a.client_id AND r.owner_id=a.owner_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Invitation unavailable.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_invite_id AND manager_id=p_actor_id AND token_digest=p_digest FOR UPDATE;
 IF NOT FOUND OR a.state='revoked' OR a.expires_at<=clock_timestamp()
  OR (a.state='active' AND a.redeemed_session_id IS DISTINCT FROM p_session_id) THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Invitation unavailable.'; END IF;
 PERFORM talent_private.manager_release(a.client_id,a.job_id,a.version,a.owner_id);
 IF a.state='pending' THEN
  PERFORM talent_private.lock_manager_capacity(a.job_id,a.version,0);
  UPDATE talent_private.manager_access SET state='active',revision=revision+1,redeemed_session_id=p_session_id WHERE id=a.id;
  INSERT INTO talent_private.manager_events(invitation_id,action,actor_id) VALUES(a.id,'accepted',p_actor_id);
 END IF;
 RETURN talent_private.manager_access_json(a.id);
END $$;
REVOKE ALL ON FUNCTION public.manager_redeem_invite(uuid,text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_list_access(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; result jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.manager_lock_owner_job(p_client_id,p_job_id);
 IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid released version.'; END IF;
 -- This is only owner-authored invitation metadata. It deliberately remains
 -- available with captured-domain gates closed so the owner can revoke;
 -- no snapshot contents, feedback or protected evidence are returned.
 PERFORM 1 FROM talent_private.shortlist_releases WHERE client_id=p_client_id AND job_id=p_job_id AND version=p_version AND actor_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
 SELECT coalesce(jsonb_agg(talent_private.manager_access_json(a.id) ORDER BY a.created_at,a.id),'[]'::jsonb) INTO result
 FROM talent_private.manager_access a WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version;
 RETURN jsonb_build_object('items',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_list_access(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_revoke_access(p_client_id uuid,p_job_id uuid,p_invite_id uuid,p_expected_revision integer,p_request_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.manager_access%ROWTYPE;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.manager_lock_owner_job(p_client_id,p_job_id);
 IF p_invite_id IS NULL OR p_request_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<1 OR p_expected_revision>2 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revocation.'; END IF;
 SELECT * INTO a FROM talent_private.manager_access WHERE id=p_invite_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Manager access unavailable.'; END IF;
 -- Closing access must remain possible even if a captured-domain gate has
 -- since closed. This returns no snapshot or protected evidence.
 IF a.state='revoked' THEN
  IF a.revoked_request_id=p_request_id AND a.revoked_expected_revision=p_expected_revision THEN RETURN talent_private.manager_access_json(a.id); END IF;
  RAISE SQLSTATE 'PT409' USING MESSAGE='Manager access already changed.';
 END IF;
 IF a.revision<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Manager access changed.'; END IF;
 PERFORM talent_private.lock_manager_capacity(a.job_id,a.version,0);
 UPDATE talent_private.manager_access SET state='revoked',revision=revision+1,revoked_request_id=p_request_id,revoked_expected_revision=p_expected_revision WHERE id=a.id;
 INSERT INTO talent_private.manager_events(invitation_id,action,actor_id) VALUES(a.id,'revoked',actor);
 RETURN talent_private.manager_access_json(a.id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Revocation request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.manager_revoke_access(uuid,uuid,uuid,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_list_grants() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a record; result jsonb:='[]'::jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_candidate_review_actor();
 IF talent_private.manager_account_available(actor) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 IF (SELECT count(*) FROM talent_private.manager_access ma JOIN public.talent_roles r ON r.id=ma.job_id
     AND r.client_id=ma.client_id AND r.owner_id=ma.owner_id AND r.status='Active'
     WHERE ma.manager_id=actor AND ma.state='active')>100 THEN
  RAISE SQLSTATE 'PT429' USING MESSAGE='Manager access capacity unavailable.'; END IF;
 FOR a IN SELECT ma.id,ma.owner_id FROM talent_private.manager_access ma JOIN public.talent_roles r ON r.id=ma.job_id
   AND r.client_id=ma.client_id AND r.owner_id=ma.owner_id AND r.status='Active'
   WHERE ma.manager_id=actor AND ma.state='active' ORDER BY ma.created_at,ma.id LOOP
  IF talent_private.manager_owner_available(a.owner_id) IS DISTINCT FROM true THEN CONTINUE; END IF;
  PERFORM talent_private.lock_manager_access(a.id,actor);
  result:=result||jsonb_build_array(talent_private.manager_access_json(a.id));
 END LOOP;
 RETURN jsonb_build_object('items',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_list_grants() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_get_release(p_invite_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.manager_access%ROWTYPE; snapshot jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_candidate_review_actor();
 a:=talent_private.lock_manager_access(p_invite_id,actor);
 snapshot:=talent_private.manager_release(a.client_id,a.job_id,a.version,a.owner_id);
 RETURN jsonb_build_object('access',talent_private.manager_access_json(a.id),'release',snapshot);
END $$;
REVOKE ALL ON FUNCTION public.manager_get_release(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.manager_feedback_json(p_invite_id uuid,p_request_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('invitation_id',f.invitation_id,'candidate_kind',f.candidate_kind,'candidate_id',f.candidate_id,
  'revision',f.revision,'request_id',f.request_id,'strengths',f.strengths,'concerns',f.concerns,'questions',f.questions,
  'actor_id',f.actor_id,'created_at',f.created_at)
 FROM talent_private.manager_feedback f WHERE f.invitation_id=p_invite_id AND f.request_id=p_request_id
$$;
REVOKE ALL ON FUNCTION talent_private.manager_feedback_json(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_write_feedback(p_invite_id uuid,p_kind text,p_candidate_id uuid,p_expected_revision integer,
 p_request_id uuid,p_strengths text,p_concerns text,p_questions text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.manager_access%ROWTYPE; prior talent_private.manager_feedback%ROWTYPE; snap jsonb; latest integer;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_candidate_review_actor();
 IF p_invite_id IS NULL OR p_kind IS NULL OR p_kind NOT IN ('apply','hunt') OR p_candidate_id IS NULL
  OR p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=100 OR p_request_id IS NULL
  OR p_strengths IS NULL OR p_concerns IS NULL OR p_questions IS NULL
  OR NOT talent_private.valid_shortlist_note(p_strengths,2000) OR NOT talent_private.valid_shortlist_note(p_concerns,2000)
  OR NOT talent_private.valid_shortlist_note(p_questions,2000)
  OR NOT (p_strengths||p_concerns||p_questions ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]') THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid manager feedback.'; END IF;
 a:=talent_private.lock_manager_access(p_invite_id,actor);
 snap:=talent_private.manager_release(a.client_id,a.job_id,a.version,a.owner_id);
 IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(snap->'items') i WHERE i->>'kind'=p_kind AND i->>'id'=p_candidate_id::text) THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
 PERFORM talent_private.lock_manager_capacity(a.job_id,a.version,0);
 PERFORM pg_advisory_xact_lock(hashtextextended(p_invite_id::text||':'||p_request_id::text,734102));
 SELECT * INTO prior FROM talent_private.manager_feedback WHERE invitation_id=p_invite_id AND request_id=p_request_id;
 IF FOUND THEN
  IF prior.invitation_id<>p_invite_id OR prior.candidate_kind<>p_kind OR prior.candidate_id<>p_candidate_id OR prior.actor_id<>actor
   OR prior.expected_revision<>p_expected_revision OR prior.strengths<>p_strengths OR prior.concerns<>p_concerns OR prior.questions<>p_questions THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Feedback request conflict.'; END IF;
  RETURN talent_private.manager_feedback_json(p_invite_id,p_request_id);
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_invite_id::text||':'||p_kind||':'||p_candidate_id::text,734103));
 SELECT coalesce(max(revision),0) INTO latest FROM talent_private.manager_feedback WHERE invitation_id=p_invite_id AND candidate_kind=p_kind AND candidate_id=p_candidate_id;
 IF latest<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Feedback changed; reload.'; END IF;
 PERFORM talent_private.lock_manager_capacity(a.job_id,a.version,1);
 IF (SELECT count(*) FROM talent_private.manager_feedback WHERE invitation_id=p_invite_id)>=1000 THEN
  RAISE SQLSTATE 'PT429' USING MESSAGE='Feedback capacity unavailable.'; END IF;
 INSERT INTO talent_private.manager_feedback(invitation_id,candidate_kind,candidate_id,revision,request_id,expected_revision,actor_id,strengths,concerns,questions)
 VALUES(p_invite_id,p_kind,p_candidate_id,latest+1,p_request_id,p_expected_revision,actor,p_strengths,p_concerns,p_questions);
 INSERT INTO talent_private.manager_events(invitation_id,action,actor_id,candidate_kind,candidate_id,revision)
 VALUES(p_invite_id,'feedback',actor,p_kind,p_candidate_id,latest+1);
 RETURN talent_private.manager_feedback_json(p_invite_id,p_request_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Feedback request conflict.';
END $$;
REVOKE ALL ON FUNCTION public.manager_write_feedback(uuid,text,uuid,integer,uuid,text,text,text) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_list_feedback(p_invite_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; a talent_private.manager_access%ROWTYPE; result jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_candidate_review_actor();
 a:=talent_private.lock_manager_access(p_invite_id,actor);
 SELECT coalesce(jsonb_agg(talent_private.manager_feedback_json(f.invitation_id,f.request_id) ORDER BY f.created_at,f.request_id),'[]'::jsonb) INTO result
 FROM talent_private.manager_feedback f WHERE f.invitation_id=a.id;
 RETURN jsonb_build_object('items',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_list_feedback(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_owner_feedback(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; result jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF talent_private.manager_owner_available(actor) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid released version.'; END IF;
 PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,actor);
 SELECT coalesce(jsonb_agg(talent_private.manager_feedback_json(f.invitation_id,f.request_id) ORDER BY f.created_at,f.request_id),'[]'::jsonb) INTO result
 FROM talent_private.manager_feedback f JOIN talent_private.manager_access a ON a.id=f.invitation_id
 WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version;
 RETURN jsonb_build_object('items',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_owner_feedback(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.manager_owner_history(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; result jsonb;
BEGIN
 PERFORM talent_private.lock_manager_gates(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF talent_private.manager_owner_available(actor) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid released version.'; END IF;
 PERFORM talent_private.manager_release(p_client_id,p_job_id,p_version,actor);
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',e.id,'invitation_id',e.invitation_id,'action',e.action,
  'actor_id',e.actor_id,'candidate_kind',e.candidate_kind,'candidate_id',e.candidate_id,'revision',e.revision,'created_at',e.created_at)
  ORDER BY e.id),'[]'::jsonb) INTO result
 FROM talent_private.manager_events e JOIN talent_private.manager_access a ON a.id=e.invitation_id
 WHERE a.client_id=p_client_id AND a.job_id=p_job_id AND a.owner_id=actor AND a.version=p_version;
 RETURN jsonb_build_object('events',result);
END $$;
REVOKE ALL ON FUNCTION public.manager_owner_history(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

GRANT EXECUTE ON FUNCTION public.manager_create_invite(uuid,uuid,integer,uuid,uuid,text,uuid,uuid),
 public.manager_redeem_invite(uuid,text,uuid,uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.manager_list_access(uuid,uuid,integer),public.manager_revoke_access(uuid,uuid,uuid,integer,uuid),
 public.manager_list_grants(),public.manager_get_release(uuid),public.manager_write_feedback(uuid,text,uuid,integer,uuid,text,text,text),
 public.manager_list_feedback(uuid),public.manager_owner_feedback(uuid,uuid,integer),public.manager_owner_history(uuid,uuid,integer) TO authenticated;
