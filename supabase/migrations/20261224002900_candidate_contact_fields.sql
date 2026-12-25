-- Candidate-supplied, optional facts. Historical applications remain unchanged.
CREATE FUNCTION talent_private.candidate_contact_text_ok(p_value text) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
 SELECT p_value IS NULL OR (char_length(p_value) BETWEEN 1 AND 160 AND p_value=btrim(p_value)
  AND NOT talent_private.hunt_has_forbidden_controls(p_value)
  AND p_value ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]')
$$;
REVOKE ALL ON FUNCTION talent_private.candidate_contact_text_ok(text) FROM PUBLIC,anon,authenticated,service_role;
ALTER TABLE public.talent_applications
 ADD COLUMN mobile_number text CHECK (mobile_number IS NULL OR (mobile_number ~ '^[0-9+(). -]{5,32}$' AND mobile_number=btrim(mobile_number) AND length(regexp_replace(mobile_number,'[^0-9]','','g'))>=5)),
 ADD COLUMN current_location text CHECK (talent_private.candidate_contact_text_ok(current_location)),
 ADD COLUMN linkedin_url text CHECK (linkedin_url IS NULL OR linkedin_url ~ '^https://www\.linkedin\.com/in/[a-z0-9][a-z0-9_-]{0,99}/$'),
 ADD COLUMN work_status text CHECK (talent_private.candidate_contact_text_ok(work_status));

-- Reuse existing intake checks, serialize retries on the requisition, and never
-- overwrite facts from a previously saved application ID.
CREATE FUNCTION public.save_candidate_application_contact(
 p_token uuid, p_application_id uuid, p_name text, p_email text,
 p_cv_size integer, p_answers jsonb, p_privacy_acknowledged boolean,
 p_current_salary numeric, p_expected_salary numeric, p_salary_currency text,
 p_salary_period text, p_notice_period_days integer, p_mobile_number text,
 p_current_location text, p_linkedin_url text, p_work_status text
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE v_job_id uuid; existed boolean; saved boolean; changed integer;
BEGIN
 IF (p_mobile_number IS NOT NULL AND (p_mobile_number !~ '^[0-9+(). -]{5,32}$' OR p_mobile_number<>btrim(p_mobile_number) OR length(regexp_replace(p_mobile_number,'[^0-9]','','g'))<5))
 OR NOT talent_private.candidate_contact_text_ok(p_current_location)
 OR (p_linkedin_url IS NOT NULL AND p_linkedin_url !~ '^https://www\.linkedin\.com/in/[a-z0-9][a-z0-9_-]{0,99}/$')
 OR NOT talent_private.candidate_contact_text_ok(p_work_status) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid application details.';
 END IF;
 SELECT l.job_id INTO v_job_id FROM public.talent_application_links l WHERE l.token=p_token AND l.revoked_at IS NULL;
 IF v_job_id IS NOT NULL THEN PERFORM 1 FROM public.talent_roles r WHERE r.id=v_job_id FOR UPDATE; END IF;
 SELECT EXISTS(SELECT 1 FROM public.talent_applications a WHERE a.id=p_application_id) INTO existed;
 saved := public.save_candidate_application_details(p_token,p_application_id,p_name,p_email,p_cv_size,p_answers,p_privacy_acknowledged,p_current_salary,p_expected_salary,p_salary_currency,p_salary_period,p_notice_period_days);
 IF saved AND NOT existed THEN
  UPDATE public.talent_applications a SET mobile_number=p_mobile_number,current_location=p_current_location,
   linkedin_url=p_linkedin_url,work_status=p_work_status WHERE a.id=p_application_id AND a.job_id=v_job_id;
  GET DIAGNOSTICS changed = ROW_COUNT;
  IF changed <> 1 THEN RAISE EXCEPTION 'Application detail update failed.'; END IF;
 END IF;
 RETURN saved;
END $$;
REVOKE ALL ON FUNCTION public.save_candidate_application_contact(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer,text,text,text,text) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.save_candidate_application_contact(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer,text,text,text,text) TO service_role;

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
   a.salary_currency,a.salary_period,a.notice_period_days,a.mobile_number,a.current_location,a.linkedin_url,a.work_status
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
  source_row := source_row - ARRAY['current_salary','expected_salary','salary_currency','salary_period','notice_period_days','mobile_number','current_location','linkedin_url','work_status'];
  fixture_source := fixture_source - ARRAY['current_salary','expected_salary','salary_currency','salary_period','notice_period_days','mobile_number','current_location','linkedin_url','work_status'];
 END IF;
 RETURN source_row IS NOT NULL AND source_row=fixture_source AND context_row IS NOT NULL AND context_row=f.context_snapshot;
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;
