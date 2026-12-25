-- An authenticated recruiter's own setup, distinct from customer clients.
-- No roles are assigned and no customer/client is created by these RPCs.
CREATE TABLE talent_private.recruiter_setup (
 owner_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
 id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
 display_name text NOT NULL,
 workspace_name text,
 selected_client_id uuid,
 revision integer NOT NULL CHECK (revision BETWEEN 1 AND 2147483647)
);
REVOKE ALL ON talent_private.recruiter_setup FROM PUBLIC,anon,authenticated,service_role;

-- When the optional M9 access foundation is active, a recruiter grant on an
-- owned active job is necessary. New accounts need separate role provisioning;
-- creating a profile never grants access. Existing M9 Admin MFA still applies.
CREATE FUNCTION talent_private.recruiter_setup_actor(p_client_id uuid DEFAULT NULL) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; enabled boolean; grant_client uuid; grant_job uuid;
BEGIN
 SELECT g.enabled INTO enabled FROM talent_private.m9_access_gate g WHERE g.singleton FOR SHARE;
 IF enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Setup unavailable.'; END IF;
 -- Preserve legacy active-session behavior while locking the account against
 -- concurrent deletion/banning. The M9 path adds its existing confirmed-email
 -- and role checks only when the optional access foundation is enabled.
 actor:=talent_private.lock_candidate_review_actor();
 PERFORM 1 FROM auth.users u WHERE u.id=actor AND u.deleted_at IS NULL
   AND (u.banned_until IS NULL OR u.banned_until<=statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Session unavailable.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734111));
 -- Registered administrators retain the existing verified-factor MFA
 -- requirement even when the optional recruiter access gate is disabled.
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN
  PERFORM talent_private.m9_lock_admin();
 END IF;
 IF enabled THEN
  actor:=talent_private.m9_lock_actor();
  SELECT g.client_id,g.job_id INTO grant_client,grant_job
   FROM talent_private.m9_grants g JOIN public.talent_roles r ON r.id=g.job_id AND r.client_id=g.client_id
   WHERE g.subject_id=actor AND g.subject_ref=actor AND g.job_ref=g.job_id AND g.role_name='recruiter'
     AND g.state='active' AND r.owner_id=actor AND r.status='Active'
     AND (p_client_id IS NULL OR g.client_id=p_client_id)
   ORDER BY g.client_id,g.job_id,g.id LIMIT 1 FOR SHARE OF g,r;
  IF NOT FOUND OR public.m9_access_check(grant_client,grant_job,'recruiter',NULL) IS DISTINCT FROM true THEN
   RAISE SQLSTATE 'PT403' USING MESSAGE='Recruiter setup unavailable.';
  END IF;
 END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.recruiter_setup_actor(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.recruiter_setup_name_ok(p_value text,p_max integer) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
 SELECT p_value IS NOT NULL AND p_value=btrim(p_value) AND char_length(p_value) BETWEEN 1 AND p_max
   AND NOT talent_private.hunt_has_forbidden_controls(p_value)
   AND p_value !~ U&'^[[:space:]\00A0\1680\2000-\200A\2028\2029\202F\205F\3000]|[[:space:]\00A0\1680\2000-\200A\2028\2029\202F\205F\3000]$'
   AND p_value ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'
$$;
REVOKE ALL ON FUNCTION talent_private.recruiter_setup_name_ok(text,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.get_recruiter_setup() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; rowdata talent_private.recruiter_setup%ROWTYPE; selected uuid; unavailable boolean:=false;
BEGIN
 actor:=talent_private.recruiter_setup_actor(NULL);
 SELECT * INTO rowdata FROM talent_private.recruiter_setup WHERE owner_id=actor;
 IF NOT FOUND THEN RETURN jsonb_build_object('setup',NULL); END IF;
 selected:=rowdata.selected_client_id;
 IF selected IS NOT NULL THEN
  PERFORM 1 FROM public.talent_clients c WHERE c.id=selected AND c.owner_id=actor FOR SHARE;
  IF NOT FOUND THEN selected:=NULL; unavailable:=true; ELSE
   BEGIN
    -- The helper locks any scoped recruiter grant and its job, so revocation
    -- cannot race the selection read. No foreign ID is returned on denial.
    PERFORM talent_private.recruiter_setup_actor(selected);
   EXCEPTION WHEN SQLSTATE 'PT403' THEN selected:=NULL; unavailable:=true;
   END;
  END IF;
 END IF;
 RETURN jsonb_build_object('setup',jsonb_build_object('id',rowdata.id,'owner_id',actor,'display_name',rowdata.display_name,
   'workspace_name',rowdata.workspace_name,'selected_client_id',selected,'selected_client_unavailable',unavailable,'revision',rowdata.revision));
END $$;

CREATE FUNCTION public.put_recruiter_setup(p_display_name text,p_workspace_name text,p_selected_client_id uuid,p_expected_revision integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; current_row talent_private.recruiter_setup%ROWTYPE;
BEGIN
 actor:=talent_private.recruiter_setup_actor(p_selected_client_id);
 IF p_expected_revision IS NULL OR p_expected_revision NOT BETWEEN 0 AND 2147483646
  OR talent_private.recruiter_setup_name_ok(p_display_name,120) IS DISTINCT FROM true
  OR (p_workspace_name IS NOT NULL AND talent_private.recruiter_setup_name_ok(p_workspace_name,160) IS DISTINCT FROM true) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid recruiter setup.';
 END IF;
 IF p_selected_client_id IS NOT NULL THEN
  PERFORM 1 FROM public.talent_clients c WHERE c.id=p_selected_client_id AND c.owner_id=actor FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Client unavailable.'; END IF;
 END IF;
 -- Serialize the absent-row create case as well as updates for the same actor.
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,847132));
 SELECT * INTO current_row FROM talent_private.recruiter_setup WHERE owner_id=actor FOR UPDATE;
 IF NOT FOUND THEN
  IF p_expected_revision<>0 THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Setup changed; reload.'; END IF;
  INSERT INTO talent_private.recruiter_setup(owner_id,display_name,workspace_name,selected_client_id,revision)
   VALUES(actor,p_display_name,p_workspace_name,p_selected_client_id,1) RETURNING * INTO current_row;
 ELSIF current_row.display_name=p_display_name AND current_row.workspace_name IS NOT DISTINCT FROM p_workspace_name
    AND current_row.selected_client_id IS NOT DISTINCT FROM p_selected_client_id THEN
  NULL; -- A repeated identical request is safe even if its response was lost.
 ELSIF current_row.revision<>p_expected_revision OR current_row.revision=2147483647 THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Setup changed; reload.';
 ELSE
  UPDATE talent_private.recruiter_setup SET display_name=p_display_name,workspace_name=p_workspace_name,
   selected_client_id=p_selected_client_id,revision=revision+1 WHERE owner_id=actor RETURNING * INTO current_row;
 END IF;
 RETURN jsonb_build_object('setup',jsonb_build_object('id',current_row.id,'owner_id',actor,'display_name',current_row.display_name,
  'workspace_name',current_row.workspace_name,'selected_client_id',current_row.selected_client_id,'selected_client_unavailable',false,'revision',current_row.revision));
END $$;
REVOKE ALL ON FUNCTION public.get_recruiter_setup(),public.put_recruiter_setup(text,text,uuid,integer)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_recruiter_setup(),public.put_recruiter_setup(text,text,uuid,integer) TO authenticated;
