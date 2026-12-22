CREATE FUNCTION public.get_latest_application_assessment(
    p_client_id uuid,
    p_job_id uuid,
    p_application_id uuid
)
RETURNS TABLE (
    assessment_id uuid,
    application_id uuid,
    job_id uuid,
    competency_revision integer,
    screening_revision integer,
    model_id text,
    rubric_version text,
    assessment_result jsonb,
    overall_score numeric,
    coverage numeric,
    cv_text_available boolean,
    generated_by uuid,
    generated_at timestamptz
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_context record;
BEGIN

    -- Verify the session, application ownership
    -- and captured assessment context.

    SELECT c.*
    INTO v_context
    FROM public.get_application_assessment_context(
        p_client_id,
        p_job_id,
        p_application_id
    ) AS c;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT409'
        USING MESSAGE =
            'Assessment context unavailable.';
    END IF;


    -- Return only the latest assessment generation.

    RETURN QUERY
    SELECT
        a.id,
        a.application_id,
        v_context.job_id,
        v_context.competency_revision,
        v_context.screening_revision,
        a.model_id,
        a.rubric_version,
        a.assessment_result,
        a.overall_score,
        a.coverage,
        a.cv_text_available,
        a.generated_by,
        a.generated_at

    FROM public.talent_application_assessments AS a

    WHERE a.application_id = p_application_id

    ORDER BY
        a.generated_at DESC,
        a.id DESC

    LIMIT 1;

END;
$$;


REVOKE ALL
ON FUNCTION public.get_latest_application_assessment(
    uuid, uuid, uuid
)
FROM PUBLIC, anon, authenticated, service_role;


GRANT EXECUTE
ON FUNCTION public.get_latest_application_assessment(
    uuid, uuid, uuid
)
TO authenticated;