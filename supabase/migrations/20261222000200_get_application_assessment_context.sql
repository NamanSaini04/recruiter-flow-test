CREATE FUNCTION public.get_application_assessment_context(
    p_client_id uuid,
    p_job_id uuid,
    p_application_id uuid
)
RETURNS TABLE (
    application_id uuid,
    job_id uuid,
    competency_revision integer,
    screening_revision integer,
    competency_framework jsonb,
    screening_questionnaire jsonb,
    captured_at timestamptz
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_owner uuid;
    v_context record;
BEGIN

    -- Verify the recruiter session.

    IF talent_private.active_recruiter_session()
        IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT401'
        USING MESSAGE =
            'Recruiter session expired or invalid.';
    END IF;

    v_owner := auth.uid();

    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
        USING MESSAGE = 'Authentication required.';
    END IF;


    -- Validate identifiers.

    IF p_client_id IS NULL
        OR p_job_id IS NULL
        OR p_application_id IS NULL
    THEN
        RAISE SQLSTATE 'PT422'
        USING MESSAGE = 'Invalid application identifiers.';
    END IF;


    -- Verify ownership and retrieve the historical snapshot.

    SELECT
        c.application_id,
        a.job_id,
        c.competency_revision,
        c.screening_revision,
        c.competency_framework,
        c.screening_questionnaire,
        c.captured_at,
        a.screening_revision AS submitted_revision

    INTO v_context

    FROM public.talent_applications AS a

    JOIN public.talent_roles AS r
        ON r.id = a.job_id

    LEFT JOIN public.talent_application_assessment_contexts AS c
        ON c.application_id = a.id

    WHERE a.id = p_application_id
        AND a.job_id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner;


    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
        USING MESSAGE = 'Application unavailable.';
    END IF;


    -- Do not reconstruct missing historical snapshots.

    IF v_context.application_id IS NULL
        OR v_context.screening_revision
            IS DISTINCT FROM v_context.submitted_revision
    THEN
        RAISE SQLSTATE 'PT409'
        USING MESSAGE =
            'Assessment context unavailable.';
    END IF;


    RETURN QUERY SELECT
        v_context.application_id,
        v_context.job_id,
        v_context.competency_revision,
        v_context.screening_revision,
        v_context.competency_framework,
        v_context.screening_questionnaire,
        v_context.captured_at;

END;
$$;


REVOKE ALL
ON FUNCTION public.get_application_assessment_context(
    uuid, uuid, uuid
)
FROM PUBLIC, anon, authenticated, service_role;


GRANT EXECUTE
ON FUNCTION public.get_application_assessment_context(
    uuid, uuid, uuid
)
TO authenticated;