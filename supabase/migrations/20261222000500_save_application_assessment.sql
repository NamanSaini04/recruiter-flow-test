CREATE FUNCTION public.save_application_assessment(
    p_assessment_id uuid,
    p_client_id uuid,
    p_job_id uuid,
    p_application_id uuid,
    p_recruiter_id uuid,
    p_session_id uuid,
    p_expected_competency_revision integer,
    p_expected_screening_revision integer,
    p_model_id text,
    p_rubric_version text,
    p_assessment_result jsonb,
    p_cv_text_available boolean
)
RETURNS SETOF public.talent_application_assessments
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_context public.talent_application_assessment_contexts%ROWTYPE;
    v_saved public.talent_application_assessments%ROWTYPE;

    v_submitted_revision integer;

    v_item jsonb;
    v_name text;
    v_weight integer;
    v_score numeric;

    v_seen text[] := ARRAY[]::text[];

    v_coverage integer := 0;
    v_weighted_score numeric := 0;
    v_overall_score numeric := NULL;

BEGIN

    -- Validate required identifiers and metadata.

    IF p_assessment_id IS NULL
        OR p_client_id IS NULL
        OR p_job_id IS NULL
        OR p_application_id IS NULL
        OR p_recruiter_id IS NULL
        OR p_session_id IS NULL
        OR p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 1
        OR p_model_id IS NULL
        OR char_length(btrim(p_model_id))
            NOT BETWEEN 1 AND 120
        OR p_rubric_version IS NULL
        OR char_length(btrim(p_rubric_version))
            NOT BETWEEN 1 AND 64
        OR p_cv_text_available IS NULL
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Invalid assessment details.';
    END IF;


    -- Confirm that the verified recruiter's session
    -- still exists and has not expired.

    PERFORM 1
    FROM auth.sessions AS s
    WHERE s.id = p_session_id
        AND s.user_id = p_recruiter_id
        AND (
            s.not_after IS NULL
            OR s.not_after > statement_timestamp()
        )
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT401'
        USING MESSAGE =
            'Recruiter session expired or invalid.';
    END IF;


    -- Confirm application and requisition ownership.

    SELECT a.screening_revision
    INTO v_submitted_revision
    FROM public.talent_applications AS a

    JOIN public.talent_roles AS r
        ON r.id = a.job_id

    WHERE a.id = p_application_id
        AND a.job_id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = p_recruiter_id

    FOR SHARE OF a, r;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
        USING MESSAGE = 'Application unavailable.';
    END IF;


    -- Retrieve and bind the historical assessment context.

    SELECT c.*
    INTO v_context
    FROM public.talent_application_assessment_contexts AS c
    WHERE c.application_id = p_application_id
    FOR SHARE;

    IF NOT FOUND
        OR v_context.screening_revision
            IS DISTINCT FROM v_submitted_revision
        OR v_context.competency_revision
            IS DISTINCT FROM p_expected_competency_revision
        OR v_context.screening_revision
            IS DISTINCT FROM p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
        USING MESSAGE = 'Assessment context unavailable or changed.';
    END IF;


    -- Validate the assessment structure.

    IF jsonb_typeof(p_assessment_result)
        IS DISTINCT FROM 'object'
        OR jsonb_typeof(
            p_assessment_result -> 'competencies'
        ) IS DISTINCT FROM 'array'
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Invalid assessment result.';
    END IF;

    IF (
        p_assessment_result - 'competencies'
    ) <> '{}'::jsonb

        OR octet_length(p_assessment_result::text) > 300000

        OR jsonb_array_length(
            p_assessment_result -> 'competencies'
        ) <> jsonb_array_length(
            v_context.competency_framework -> 'competencies'
        )
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE =
            'Assessment does not match the approved framework.';
    END IF;


    -- Validate each competency and calculate weighted scores.

    FOR v_item IN
        SELECT value
        FROM jsonb_array_elements(
            p_assessment_result -> 'competencies'
        )
    LOOP

        IF jsonb_typeof(v_item)
            IS DISTINCT FROM 'object'
            OR jsonb_typeof(v_item -> 'competency_name')
                IS DISTINCT FROM 'string'
            OR jsonb_typeof(v_item -> 'evidence')
                IS DISTINCT FROM 'array'
            OR jsonb_typeof(v_item -> 'missing_evidence')
                IS DISTINCT FROM 'array'
            OR jsonb_typeof(v_item -> 'rationale')
                IS DISTINCT FROM 'string'
            OR NOT (v_item ? 'score')
        THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid competency assessment.';
        END IF;

        IF (
            v_item - ARRAY[
                'competency_name',
                'score',
                'evidence',
                'missing_evidence',
                'rationale'
            ]
        ) <> '{}'::jsonb
            OR jsonb_array_length(v_item -> 'evidence') > 5
            OR jsonb_array_length(v_item -> 'missing_evidence') > 5
            OR char_length(btrim(v_item ->> 'rationale'))
                NOT BETWEEN 1 AND 1000
        THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid competency assessment.';
        END IF;


        v_name := v_item ->> 'competency_name';

        IF v_name = ANY(v_seen) THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Duplicate competency assessment.';
        END IF;

        v_seen := array_append(v_seen, v_name);


        SELECT (c.item ->> 'weight')::integer
        INTO v_weight
        FROM jsonb_array_elements(
            v_context.competency_framework -> 'competencies'
        ) AS c(item)
        WHERE c.item ->> 'name' = v_name;

        IF NOT FOUND THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Unknown competency.';
        END IF;


        -- Missing evidence is not scored as zero.

        IF jsonb_typeof(v_item -> 'score') = 'null' THEN

            IF jsonb_array_length(
                v_item -> 'missing_evidence'
            ) = 0 THEN
                RAISE SQLSTATE 'PT422'
                USING MESSAGE =
                    'Missing score requires an explanation.';
            END IF;

            CONTINUE;

        END IF;


        IF jsonb_typeof(v_item -> 'score')
            IS DISTINCT FROM 'number'
        THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid competency score.';
        END IF;


        v_score := (v_item ->> 'score')::numeric;

        IF v_score < 0
            OR v_score > 100
            OR v_score <> trunc(v_score)
            OR jsonb_array_length(
                v_item -> 'evidence'
            ) = 0
        THEN
            RAISE SQLSTATE 'PT422'
            USING MESSAGE =
                'Invalid or unsupported competency score.';
        END IF;


        v_coverage := v_coverage + v_weight;

        v_weighted_score :=
            v_weighted_score + (v_weight * v_score / 100);

    END LOOP;


    IF v_coverage = 100 THEN
        v_overall_score := round(v_weighted_score, 2);
    END IF;


    -- Persist an immutable assessment generation.

    INSERT INTO public.talent_application_assessments (
        id,
        application_id,
        generated_by,
        model_id,
        rubric_version,
        assessment_result,
        overall_score,
        coverage,
        cv_text_available
    )
    VALUES (
        p_assessment_id,
        p_application_id,
        p_recruiter_id,
        btrim(p_model_id),
        btrim(p_rubric_version),
        p_assessment_result,
        v_overall_score,
        v_coverage,
        p_cv_text_available
    )

    ON CONFLICT (id) DO NOTHING

    RETURNING * INTO v_saved;


    -- Identical retries return the existing record.
    -- Conflicting reuse of an assessment ID is rejected.

    IF NOT FOUND THEN

        SELECT a.*
        INTO v_saved
        FROM public.talent_application_assessments AS a
        WHERE a.id = p_assessment_id
            AND a.application_id = p_application_id
            AND a.generated_by = p_recruiter_id
            AND a.model_id = btrim(p_model_id)
            AND a.rubric_version = btrim(p_rubric_version)
            AND a.assessment_result = p_assessment_result
            AND a.overall_score
                IS NOT DISTINCT FROM v_overall_score
            AND a.coverage = v_coverage
            AND a.cv_text_available = p_cv_text_available;

        IF NOT FOUND THEN
            RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Assessment identifier conflict.';
        END IF;

    END IF;

    RETURN NEXT v_saved;
    RETURN;

END;
$$;


REVOKE ALL
ON FUNCTION public.save_application_assessment(
    uuid, uuid, uuid, uuid, uuid, uuid,
    integer, integer, text, text, jsonb, boolean
)
FROM PUBLIC, anon, authenticated, service_role;


GRANT EXECUTE
ON FUNCTION public.save_application_assessment(
    uuid, uuid, uuid, uuid, uuid, uuid,
    integer, integer, text, text, jsonb, boolean
)
TO service_role;