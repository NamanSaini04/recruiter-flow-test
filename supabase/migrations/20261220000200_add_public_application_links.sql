
CREATE TABLE public.talent_application_links (
    job_id uuid PRIMARY KEY
        REFERENCES public.talent_roles(id)
        ON DELETE CASCADE,

    token uuid NOT NULL UNIQUE
        DEFAULT gen_random_uuid(),

    issued_at timestamptz NOT NULL
        DEFAULT clock_timestamp(),

    revoked_at timestamptz
);

ALTER TABLE public.talent_application_links
ENABLE ROW LEVEL SECURITY;

REVOKE ALL
ON TABLE public.talent_application_links
FROM PUBLIC, anon, authenticated;


-- Internal validation for recruiter link management.

CREATE FUNCTION public.require_active_application_job(
    p_client_id uuid,
    p_job_id uuid
)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
DECLARE
    v_owner uuid := auth.uid();
    v_role public.talent_roles%ROWTYPE;

BEGIN
    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Authentication required.';
    END IF;

    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
            USING MESSAGE = 'Requisition unavailable.';
    END IF;

    IF v_role.status <> 'Active' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Activate the requisition first.';
    END IF;

    PERFORM public.require_current_screening(v_role);

    IF v_role.screening_approved_at IS NULL
        OR v_role.screening_approved_by
            IS DISTINCT FROM v_owner
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Approve the screening questionnaire first.';
    END IF;
END;
$$;

REVOKE ALL
ON FUNCTION public.require_active_application_job(
    uuid, uuid
)
FROM PUBLIC, anon, authenticated;


-- Read an existing application link.

CREATE FUNCTION public.get_application_link(
    p_client_id uuid,
    p_job_id uuid
)
RETURNS TABLE (
    token uuid,
    issued_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    PERFORM public.require_active_application_job(
        p_client_id,
        p_job_id
    );

    RETURN QUERY
    SELECT l.token, l.issued_at
    FROM public.talent_application_links AS l
    WHERE l.job_id = p_job_id
        AND l.revoked_at IS NULL;
END;
$$;


-- Issue or retrieve a public application link.

CREATE FUNCTION public.issue_application_link(
    p_client_id uuid,
    p_job_id uuid
)
RETURNS TABLE (
    token uuid,
    issued_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    PERFORM public.require_active_application_job(
        p_client_id,
        p_job_id
    );

    INSERT INTO public.talent_application_links AS l (
        job_id
    )
    VALUES (p_job_id)

    ON CONFLICT (job_id)
    DO UPDATE SET
        token = gen_random_uuid(),
        issued_at = clock_timestamp(),
        revoked_at = NULL

    WHERE l.revoked_at IS NOT NULL;

    RETURN QUERY
    SELECT l.token, l.issued_at
    FROM public.talent_application_links AS l
    WHERE l.job_id = p_job_id
        AND l.revoked_at IS NULL;
END;
$$;


-- Revoke a previously issued application link.

CREATE FUNCTION public.revoke_application_link(
    p_client_id uuid,
    p_job_id uuid
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    PERFORM public.require_active_application_job(
        p_client_id,
        p_job_id
    );

    UPDATE public.talent_application_links AS l
    SET revoked_at = clock_timestamp()
    WHERE l.job_id = p_job_id
        AND l.revoked_at IS NULL;

    RETURN TRUE;
END;
$$;


-- Public candidate-facing requisition.
-- Only explicitly selected fields are returned.

CREATE FUNCTION public.get_public_requisition(
    p_token uuid
)
RETURNS TABLE (
    title text,
    location text,
    department text,
    employment_type text,
    job_description text,
    questions jsonb
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT
        r.title::text,
        r.location::text,
        r.department::text,
        r.employment_type::text,
        r.job_description::text,

        COALESCE(
            (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'question_id', q.idx,
                        'question', q.item->>'question'
                    )
                    ORDER BY q.idx
                )
                FROM jsonb_array_elements(
                    r.screening_questionnaire->'questions'
                ) WITH ORDINALITY AS q(item, idx)
            ),
            '[]'::jsonb
        )

    FROM public.talent_application_links AS l
    JOIN public.talent_roles AS r
        ON r.id = l.job_id

    WHERE l.token = p_token
        AND l.revoked_at IS NULL
        AND r.status = 'Active';
$$;


-- Restrict recruiter management functions.

REVOKE ALL
ON FUNCTION public.get_application_link(uuid, uuid)
FROM PUBLIC, anon, authenticated;

REVOKE ALL
ON FUNCTION public.issue_application_link(uuid, uuid)
FROM PUBLIC, anon, authenticated;

REVOKE ALL
ON FUNCTION public.revoke_application_link(uuid, uuid)
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE
ON FUNCTION public.get_application_link(uuid, uuid)
TO authenticated;

GRANT EXECUTE
ON FUNCTION public.issue_application_link(uuid, uuid)
TO authenticated;

GRANT EXECUTE
ON FUNCTION public.revoke_application_link(uuid, uuid)
TO authenticated;


-- Permit public access to the limited job projection.

REVOKE ALL
ON FUNCTION public.get_public_requisition(uuid)
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE
ON FUNCTION public.get_public_requisition(uuid)
TO anon, authenticated;
