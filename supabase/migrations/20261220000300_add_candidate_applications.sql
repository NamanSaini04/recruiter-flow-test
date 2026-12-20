CREATE TABLE public.talent_applications (
    id uuid PRIMARY KEY,

    job_id uuid NOT NULL
        REFERENCES public.talent_roles(id)
        ON DELETE RESTRICT,

    candidate_name text NOT NULL
        CHECK (
            char_length(btrim(candidate_name))
            BETWEEN 1 AND 160
        ),

    candidate_email text NOT NULL
        CHECK (
            char_length(candidate_email)
            BETWEEN 3 AND 320

            AND candidate_email =
                lower(btrim(candidate_email))
        ),

    cv_object_path text NOT NULL UNIQUE
        CHECK (
            cv_object_path = id::text || '/cv.pdf'
        ),

    cv_size_bytes integer NOT NULL
        CHECK (
            cv_size_bytes BETWEEN 1 AND 5242880
        ),

    answers jsonb NOT NULL
        CHECK (jsonb_typeof(answers) = 'array'),

    screening_revision integer NOT NULL
        CHECK (screening_revision > 0),

    status text NOT NULL DEFAULT 'Applied'
        CHECK (status = 'Applied'),

    privacy_acknowledged_at timestamptz NOT NULL
        DEFAULT now(),

    submitted_at timestamptz NOT NULL
        DEFAULT now(),

    UNIQUE (job_id, candidate_email)
);


ALTER TABLE public.talent_applications
ENABLE ROW LEVEL SECURITY;


REVOKE ALL ON public.talent_applications
FROM PUBLIC, anon, authenticated;


GRANT SELECT ON public.talent_applications
TO authenticated;


CREATE POLICY application_owner_read
ON public.talent_applications
FOR SELECT
TO authenticated
USING (
    EXISTS (
        SELECT 1
        FROM public.talent_roles AS r
        WHERE r.id = talent_applications.job_id
        AND r.owner_id = (SELECT auth.uid())
    )
);


CREATE INDEX talent_applications_job_submitted_idx
ON public.talent_applications (
    job_id,
    submitted_at DESC
);


INSERT INTO storage.buckets (
    id,
    name,
    public,
    file_size_limit,
    allowed_mime_types
)
VALUES (
    'talent-candidate-cvs',
    'talent-candidate-cvs',
    false,
    5242880,
    ARRAY['application/pdf']::text[]
);


CREATE POLICY deny_direct_candidate_cv_access
ON storage.objects
AS RESTRICTIVE
FOR ALL
TO anon, authenticated
USING (
    bucket_id <> 'talent-candidate-cvs'
)
WITH CHECK (
    bucket_id <> 'talent-candidate-cvs'
);

CREATE FUNCTION public.save_candidate_application(
    p_token uuid,
    p_application_id uuid,
    p_name text,
    p_email text,
    p_cv_size integer,
    p_answers jsonb,
    p_privacy_acknowledged boolean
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
        OR p_cv_size NOT BETWEEN 1 AND 5242880
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Invalid application details.';
    END IF;

    v_email := lower(btrim(p_email));

    v_object_path :=
        p_application_id::text || '/cv.pdf';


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


REVOKE ALL ON FUNCTION
public.save_candidate_application(
    uuid, uuid, text, text,
    integer, jsonb, boolean
)
FROM PUBLIC, anon, authenticated;


GRANT EXECUTE ON FUNCTION
public.save_candidate_application(
    uuid, uuid, text, text,
    integer, jsonb, boolean
)
TO service_role;