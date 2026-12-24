-- Isolated-development applicant read guard: do not install remotely.
-- Drain callers before migration/cutover. This is a statement-snapshot check,
-- not the lock-serialized m9_access_check. In-flight or repeatable-read
-- transactions can still observe old grants/gate values after a revocation.
-- Read access by a registered Admin is denied even in legacy mode until a
-- suitable fixed MFA control exists. Service submission and Storage are not
-- changed. CV downloads via a service credential remain a separate race.
DO $$
DECLARE c record; privileged boolean;
BEGIN
 SELECT rolsuper OR rolbypassrls INTO privileged FROM pg_roles WHERE rolname=current_user;
 FOR c IN SELECT cl.oid,cl.relowner,cl.relrowsecurity,cl.relforcerowsecurity
   FROM pg_class cl WHERE cl.oid IN ('public.talent_roles'::regclass,'public.talent_clients'::regclass,
     'talent_private.m9_grants'::regclass,'talent_private.m9_admins'::regclass,
     'talent_private.m9_access_gate'::regclass,'talent_private.m9_apply_review_gate'::regclass,
     'auth.users'::regclass)
 LOOP
  IF NOT privileged AND c.relrowsecurity AND
    (c.relowner <> (SELECT oid FROM pg_roles WHERE rolname=current_user) OR c.relforcerowsecurity) THEN
   RAISE EXCEPTION 'Prototype function owner cannot bypass required RLS';
  END IF;
 END LOOP;
END $$;

CREATE FUNCTION talent_private.m9_applicant_read_allowed(p_job uuid)
RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; phase text; gate_on boolean; base_on boolean;
BEGIN
 -- Same signed JWT/session and account checks already used by legacy RLS.
 IF talent_private.active_recruiter_session() IS DISTINCT FROM true THEN RETURN false; END IF;
 actor:=auth.uid();
 IF actor IS NULL OR p_job IS NULL THEN RETURN false; END IF;
 -- Do not rely on 013: an old AAL2 token may survive factor replacement.
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins a WHERE a.user_id=actor) THEN RETURN false; END IF;
 SELECT g.cutover,g.access_enabled INTO phase,gate_on FROM talent_private.m9_apply_review_gate g WHERE g.singleton;
 IF phase='legacy' THEN RETURN true; END IF;
 IF phase IS DISTINCT FROM 'enforced' OR gate_on IS DISTINCT FROM true THEN RETURN false; END IF;
 SELECT g.enabled INTO base_on FROM talent_private.m9_access_gate g WHERE g.singleton;
 IF base_on IS DISTINCT FROM true THEN RETURN false; END IF;
 RETURN EXISTS(
  SELECT 1 FROM public.talent_roles r
  JOIN public.talent_clients c ON c.id=r.client_id AND c.owner_id=actor
  JOIN talent_private.m9_grants g ON g.job_id=r.id AND g.client_id=r.client_id
  JOIN auth.users u ON u.id=actor
  WHERE r.id=p_job AND r.owner_id=actor
    AND u.email_confirmed_at IS NOT NULL AND u.deleted_at IS NULL
    AND (u.banned_until IS NULL OR u.banned_until<=statement_timestamp())
    AND g.subject_id=actor AND g.subject_ref=actor AND g.job_ref=r.id
    AND g.role_name='recruiter' AND g.release_version IS NULL AND g.state='active'
 );
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_applicant_read_allowed(uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION talent_private.m9_applicant_read_allowed(uuid) TO authenticated;

CREATE POLICY m9_applicant_read_scope ON public.talent_applications
AS RESTRICTIVE FOR SELECT TO authenticated
USING (talent_private.m9_applicant_read_allowed(job_id));
-- One-snapshot, signed-user listing; no Storage access.
CREATE FUNCTION public.m9_list_job_applications(p_client_id uuid,p_job_id uuid,p_limit integer DEFAULT 25,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
DECLARE rows jsonb; more boolean;
BEGIN
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
  OR p_offset IS NULL OR p_offset NOT BETWEEN 0 AND 1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid applicant request.'; END IF;
 -- This and the RLS-filtered page use the same statement snapshot, so a
 -- denied gate cannot be misreported as an empty list via a separate precheck.
 IF talent_private.active_recruiter_session() IS DISTINCT FROM true OR
   NOT EXISTS(SELECT 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id
     AND r.owner_id=auth.uid() AND r.status='Active') OR
   talent_private.m9_applicant_read_allowed(p_job_id) IS DISTINCT FROM true THEN
  RETURN jsonb_build_object('access','unavailable'); END IF;
 WITH page AS (
  SELECT a.id,a.job_id,a.candidate_name,a.candidate_email,a.cv_size_bytes,a.answers,
         a.screening_revision,a.status,a.submitted_at
  FROM public.talent_applications a WHERE a.job_id=p_job_id
  ORDER BY a.submitted_at DESC,a.id DESC LIMIT p_limit+1 OFFSET p_offset
 ), ranked AS (
  SELECT page.*,row_number() OVER (ORDER BY submitted_at DESC,id DESC) AS rn FROM page
 )
 SELECT coalesce(jsonb_agg(to_jsonb(ranked)-'rn' ORDER BY rn) FILTER (WHERE rn<=p_limit),'[]'::jsonb),
        count(*)>p_limit INTO rows,more FROM ranked;
 RETURN jsonb_build_object('access','available','applications',rows,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_list_job_applications(uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_list_job_applications(uuid,uuid,integer,integer) TO authenticated;
