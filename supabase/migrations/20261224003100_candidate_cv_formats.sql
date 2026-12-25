-- Preserve legacy PDF rows and RPCs; permit only PDF or DOCX for new intake.
ALTER TABLE public.talent_applications DROP CONSTRAINT talent_applications_check;
ALTER TABLE public.talent_applications ADD CONSTRAINT talent_applications_cv_object_path_check CHECK (cv_object_path IN (id::text || '/cv.pdf', id::text || '/cv.docx'));
ALTER TABLE public.talent_applications DROP CONSTRAINT talent_applications_cv_size_bytes_check;
ALTER TABLE public.talent_applications ADD CONSTRAINT talent_applications_cv_size_bytes_check CHECK (cv_size_bytes BETWEEN 1 AND 10485760);
UPDATE storage.buckets SET file_size_limit=10485760, allowed_mime_types=ARRAY['application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document'] WHERE id='talent-candidate-cvs' AND public=false;
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM storage.buckets WHERE id='talent-candidate-cvs' AND public=false AND file_size_limit=10485760) THEN RAISE EXCEPTION 'Private CV bucket unavailable'; END IF; END $$;

CREATE FUNCTION public.save_candidate_application_file(
    p_token uuid,
    p_application_id uuid,
    p_name text,
    p_email text,
    p_cv_size integer,
    p_answers jsonb,
    p_privacy_acknowledged boolean,
    p_cv_format text
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_job_id uuid;

    v_role public.talent_roles%ROWTYPE;

    v_answer jsonb;
    v_question_count integer;
    v_index integer := 0;

    v_email text;
    v_existing_id uuid;
    v_object_path text;
BEGIN
    IF p_privacy_acknowledged IS DISTINCT FROM true
        OR p_application_id IS NULL
        OR p_name IS NULL
        OR char_length(btrim(p_name))
            NOT BETWEEN 1 AND 160
        OR p_email IS NULL
        OR char_length(btrim(p_email))
            NOT BETWEEN 3 AND 320
        OR btrim(p_email)
            !~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$'
        OR p_cv_size IS NULL
        OR p_cv_size NOT BETWEEN 1 AND 10485760
        OR p_cv_format IS NULL OR p_cv_format NOT IN ('pdf','docx')
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Invalid application details.';
    END IF;

    v_email := lower(btrim(p_email));

    v_object_path :=
        p_application_id::text || '/cv.' || p_cv_format;


    SELECT l.job_id
    INTO v_job_id
    FROM public.talent_application_links AS l
    WHERE l.token = p_token
    AND l.revoked_at IS NULL;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
        USING MESSAGE = 'Application link unavailable.';
    END IF;


    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = v_job_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
        USING MESSAGE = 'Application link unavailable.';
    END IF;


    PERFORM 1
    FROM public.talent_application_links AS l
    WHERE l.job_id = v_job_id
    AND l.token = p_token
    AND l.revoked_at IS NULL
    FOR UPDATE;

    IF NOT FOUND OR v_role.status <> 'Active' THEN
        RAISE SQLSTATE 'PT404'
        USING MESSAGE = 'Application link unavailable.';
    END IF;


    PERFORM public.require_current_screening(v_role);

    IF v_role.screening_approved_at IS NULL
        OR v_role.screening_approved_by
            IS DISTINCT FROM v_role.owner_id
    THEN
        RAISE SQLSTATE 'PT409'
        USING MESSAGE = 'Application unavailable.';
    END IF;


    IF jsonb_typeof(p_answers)
        IS DISTINCT FROM 'array'
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Invalid screening answers.';
    END IF;


    v_question_count := jsonb_array_length(
        v_role.screening_questionnaire -> 'questions'
    );

    IF jsonb_array_length(p_answers)
        <> v_question_count
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Answer every screening question.';
    END IF;


    FOR v_answer IN
        SELECT value
        FROM jsonb_array_elements(p_answers)
    LOOP
        v_index := v_index + 1;

        IF jsonb_typeof(v_answer)
            IS DISTINCT FROM 'object'
        THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid screening answer.';
        END IF;

        IF (
            v_answer - 'question_id' - 'answer'
        ) <> '{}'::jsonb

            OR (v_answer -> 'question_id')
                IS DISTINCT FROM to_jsonb(v_index)

            OR jsonb_typeof(v_answer -> 'answer')
                IS DISTINCT FROM 'string'

            OR char_length(
                btrim(v_answer ->> 'answer')
            ) NOT BETWEEN 1 AND 3000
        THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid screening answer.';
        END IF;
    END LOOP;


    SELECT a.id
    INTO v_existing_id
    FROM public.talent_applications AS a
    WHERE a.job_id = v_job_id
    AND a.candidate_email = v_email;

    IF FOUND THEN
        RETURN v_existing_id = p_application_id;
    END IF;


    IF NOT EXISTS (
        SELECT 1
        FROM storage.objects AS o
        WHERE o.bucket_id = 'talent-candidate-cvs'
        AND o.name = v_object_path
    )
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'CV upload required.';
    END IF;


    INSERT INTO public.talent_applications (
        id,
        job_id,
        candidate_name,
        candidate_email,
        cv_object_path,
        cv_size_bytes,
        answers,
        screening_revision
    )
    VALUES (
        p_application_id,
        v_job_id,
        btrim(p_name),
        v_email,
        v_object_path,
        p_cv_size,
        p_answers,
        v_role.screening_revision
    );

    RETURN true;
END;
$$;
CREATE FUNCTION public.save_candidate_application_details_file(
 p_token uuid, p_application_id uuid, p_name text, p_email text,
 p_cv_size integer, p_answers jsonb, p_privacy_acknowledged boolean,
 p_current_salary numeric, p_expected_salary numeric, p_salary_currency text,
 p_salary_period text, p_notice_period_days integer, p_cv_format text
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
 saved := public.save_candidate_application_file(p_token,p_application_id,p_name,p_email,p_cv_size,p_answers,p_privacy_acknowledged,p_cv_format);
 IF saved AND NOT existed THEN
  UPDATE public.talent_applications a SET current_salary=p_current_salary,expected_salary=p_expected_salary,
   salary_currency=p_salary_currency,salary_period=p_salary_period,notice_period_days=p_notice_period_days
   WHERE a.id=p_application_id AND a.job_id=v_job_id;
  GET DIAGNOSTICS changed = ROW_COUNT;
  IF changed <> 1 THEN RAISE EXCEPTION 'Application detail update failed.'; END IF;
 END IF;
 RETURN saved;
END $$;
CREATE FUNCTION public.save_candidate_application_contact_file(
 p_token uuid, p_application_id uuid, p_name text, p_email text,
 p_cv_size integer, p_answers jsonb, p_privacy_acknowledged boolean,
 p_current_salary numeric, p_expected_salary numeric, p_salary_currency text,
 p_salary_period text, p_notice_period_days integer, p_mobile_number text,
 p_current_location text, p_linkedin_url text, p_work_status text, p_cv_format text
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
 saved := public.save_candidate_application_details_file(p_token,p_application_id,p_name,p_email,p_cv_size,p_answers,p_privacy_acknowledged,p_current_salary,p_expected_salary,p_salary_currency,p_salary_period,p_notice_period_days,p_cv_format);
 IF saved AND NOT existed THEN
  UPDATE public.talent_applications a SET mobile_number=p_mobile_number,current_location=p_current_location,
   linkedin_url=p_linkedin_url,work_status=p_work_status WHERE a.id=p_application_id AND a.job_id=v_job_id;
  GET DIAGNOSTICS changed = ROW_COUNT;
  IF changed <> 1 THEN RAISE EXCEPTION 'Application detail update failed.'; END IF;
 END IF;
 RETURN saved;
END $$;
REVOKE ALL ON FUNCTION public.save_candidate_application_file(uuid,uuid,text,text,integer,jsonb,boolean,text) FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.save_candidate_application_details_file(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer,text) FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION public.save_candidate_application_contact_file(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer,text,text,text,text,text) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.save_candidate_application_contact_file(uuid,uuid,text,text,integer,jsonb,boolean,numeric,numeric,text,text,integer,text,text,text,text,text) TO service_role;
