-- Optional facts supplied by an applicant. Existing records remain NULL.
-- These facts are not assessment scores and do not change released snapshots.
ALTER TABLE public.talent_applications
 ADD COLUMN current_salary numeric(12,2) CHECK (current_salary BETWEEN 0 AND 9999999999.99),
 ADD COLUMN expected_salary numeric(12,2) CHECK (expected_salary BETWEEN 0 AND 9999999999.99),
 ADD COLUMN salary_currency text CHECK (salary_currency ~ '^[A-Z]{3}$'),
 ADD COLUMN salary_period text CHECK (salary_period IN ('monthly','annual')),
 ADD COLUMN notice_period_days integer CHECK (notice_period_days BETWEEN 0 AND 3650),
 ADD CONSTRAINT talent_application_salary_context CHECK (
  ((current_salary IS NULL AND expected_salary IS NULL) AND salary_currency IS NULL AND salary_period IS NULL)
  OR ((current_salary IS NOT NULL OR expected_salary IS NOT NULL) AND salary_currency IS NOT NULL AND salary_period IS NOT NULL)
 );

-- Preserve the original intake function and its existing security checks.
-- Lock the requisition before checking existence, matching the original lock
-- order so retries and concurrent duplicate submissions cannot rewrite facts.
CREATE FUNCTION public.save_candidate_application_details(
 p_token uuid, p_application_id uuid, p_name text, p_email text,
 p_cv_size integer, p_answers jsonb, p_privacy_acknowledged boolean,
 p_current_salary numeric, p_expected_salary numeric, p_salary_currency text,
 p_salary_period text, p_notice_period_days integer
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE v_job_id uuid; existed boolean; saved boolean; changed integer;
BEGIN
 IF (p_current_salary IS NOT NULL AND (p_current_salary < 0 OR p_current_salary > 9999999999.99 OR scale(p_current_salary) > 2))
 OR (p_expected_salary IS NOT NULL AND (p_expected_salary < 0 OR p_expected_salary > 9999999999.99 OR scale(p_expected_salary) > 2))
 OR (p_notice_period_days IS NOT NULL AND p_notice_period_days NOT BETWEEN 0 AND 3650)
 OR ((p_current_salary IS NOT NULL OR p_expected_salary IS NOT NULL) AND
     (p_salary_currency IS NULL OR p_salary_currency !~ '^[A-Z]{3}$' OR p_salary_period IS NULL OR p_salary_period NOT IN ('monthly','annual')))
 OR (p_current_salary IS NULL AND p_expected_salary IS NULL AND (p_salary_currency IS NOT NULL OR p_salary_period IS NOT NULL)) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid application details.';
 END IF;
 SELECT l.job_id INTO v_job_id FROM public.talent_application_links l WHERE l.token=p_token AND l.revoked_at IS NULL;
 IF v_job_id IS NOT NULL THEN PERFORM 1 FROM public.talent_roles r WHERE r.id=v_job_id FOR UPDATE; END IF;
 SELECT EXISTS(SELECT 1 FROM public.talent_applications a WHERE a.id=p_application_id) INTO existed;
 saved := public.save_candidate_application(p_token,p_application_id,p_name,p_email,p_cv_size,p_answers,p_privacy_acknowledged);
 IF saved AND NOT existed THEN
  UPDATE public.talent_applications a SET current_salary=p_current_salary,expected_salary=p_expected_salary,
   salary_currency=p_salary_currency,salary_period=p_salary_period,notice_period_days=p_notice_period_days
   WHERE a.id=p_application_id AND a.job_id=v_job_id;
  GET DIAGNOSTICS changed = ROW_COUNT;
  IF changed <> 1 THEN RAISE EXCEPTION 'Application detail update failed.'; END IF;
 END IF;
 RETURN saved;
END $$;
REVOKE ALL ON FUNCTION public.save_candidate_application_details(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.save_candidate_application_details(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer) TO service_role;

-- Retain the existing caller-bound, RLS-filtered listing and its authorization
-- contract. These additional fields are nullable for pre-migration records.
CREATE OR REPLACE FUNCTION public.m9_list_job_applications(p_client_id uuid,p_job_id uuid,p_limit integer DEFAULT 25,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
DECLARE rows jsonb; more boolean;
BEGIN
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
  OR p_offset IS NULL OR p_offset NOT BETWEEN 0 AND 1000000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid applicant request.'; END IF;
 IF talent_private.active_recruiter_session() IS DISTINCT FROM true OR
   NOT EXISTS(SELECT 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id
     AND r.owner_id=auth.uid() AND r.status='Active') OR
   talent_private.m9_applicant_read_allowed(p_job_id) IS DISTINCT FROM true THEN
  RETURN jsonb_build_object('access','unavailable'); END IF;
 WITH page AS (
  SELECT a.id,a.job_id,a.candidate_name,a.candidate_email,a.cv_size_bytes,a.answers,
   a.screening_revision,a.status,a.submitted_at,a.current_salary::text AS current_salary,a.expected_salary::text AS expected_salary,
   a.salary_currency,a.salary_period,a.notice_period_days
  FROM public.talent_applications a WHERE a.job_id=p_job_id
  ORDER BY a.submitted_at DESC,a.id DESC LIMIT p_limit+1 OFFSET p_offset
 ), ranked AS (
  SELECT page.*,row_number() OVER (ORDER BY submitted_at DESC,id DESC) AS rn FROM page
 )
 SELECT coalesce(jsonb_agg(to_jsonb(ranked)-'rn' ORDER BY rn) FILTER (WHERE rn<=p_limit),'[]'::jsonb),
        count(*)>p_limit INTO rows,more FROM ranked;
 RETURN jsonb_build_object('access','available','applications',rows,'has_more',more);
END $$;

-- The isolated fictional bulk fixture previously captured the entire old row.
-- Ignore only the new non-scoring facts when comparing old and new fixtures.
CREATE OR REPLACE FUNCTION talent_private.bulk_fixture_current(p_kind text,p_candidate_id uuid,p_job_id uuid,p_fixture jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE f talent_private.bulk_assessment_fixtures%ROWTYPE; source_row jsonb; fixture_source jsonb; context_row jsonb;
BEGIN
 SELECT * INTO f FROM talent_private.bulk_assessment_fixtures WHERE kind=p_kind AND candidate_id=p_candidate_id AND job_id=p_job_id FOR SHARE NOWAIT;
 IF NOT FOUND OR to_jsonb(f) IS DISTINCT FROM p_fixture THEN RETURN false; END IF;
 fixture_source := f.source_snapshot;
 IF p_kind='hunt' THEN
  SELECT to_jsonb(c) INTO source_row FROM public.talent_hunt_candidates c WHERE c.id=p_candidate_id AND c.job_id=p_job_id FOR SHARE NOWAIT;
  SELECT to_jsonb(r) INTO context_row FROM public.talent_roles r WHERE r.id=p_job_id FOR SHARE NOWAIT;
 ELSE
  SELECT to_jsonb(a) INTO source_row FROM public.talent_applications a WHERE a.id=p_candidate_id AND a.job_id=p_job_id FOR SHARE NOWAIT;
  SELECT to_jsonb(c) INTO context_row FROM public.talent_application_assessment_contexts c WHERE c.application_id=p_candidate_id FOR SHARE NOWAIT;
  source_row := source_row - ARRAY['current_salary','expected_salary','salary_currency','salary_period','notice_period_days'];
  fixture_source := fixture_source - ARRAY['current_salary','expected_salary','salary_currency','salary_period','notice_period_days'];
 END IF;
 RETURN source_row IS NOT NULL AND source_row=fixture_source AND context_row IS NOT NULL AND context_row=f.context_snapshot;
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;
