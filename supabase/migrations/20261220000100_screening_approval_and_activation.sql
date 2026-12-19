
ALTER TABLE public.talent_roles
DROP CONSTRAINT talent_roles_status_check;

ALTER TABLE public.talent_roles
ADD CONSTRAINT talent_roles_status_check
CHECK (status IN ('Draft', 'Active'));

ALTER TABLE public.talent_roles
ADD CONSTRAINT active_requisition_requires_approvals
CHECK (
    status <> 'Active'
    OR (
        competency_approved_at IS NOT NULL
        AND competency_approved_by IS NOT DISTINCT FROM owner_id
        AND screening_questionnaire IS NOT NULL
        AND screening_revision > 0
        AND screening_competency_revision
            IS NOT DISTINCT FROM competency_revision
        AND screening_approved_at IS NOT NULL
        AND screening_approved_by IS NOT DISTINCT FROM owner_id
    )
);

-- Prevent direct creation of active requisitions.

ALTER POLICY role_create
ON public.talent_roles
WITH CHECK (
    owner_id = (SELECT auth.uid())
    AND status = 'Draft'
);

-- Prevent direct status modification.

REVOKE UPDATE (status)
ON public.talent_roles
FROM PUBLIC, anon, authenticated;

DO $$
BEGIN
    IF has_column_privilege(
        'authenticated',
        'public.talent_roles',
        'status',
        'UPDATE'
    ) OR has_column_privilege(
        'anon',
        'public.talent_roles',
        'status',
        'UPDATE'
    ) THEN
        RAISE EXCEPTION
            'Direct requisition status updates remain permitted.';
    END IF;
END;
$$;


-- Shared screening readiness validation.

CREATE FUNCTION public.require_current_screening(
    p_role public.talent_roles
)
RETURNS void
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    IF p_role.competency_approved_at IS NULL
        OR p_role.competency_approved_by
            IS DISTINCT FROM p_role.owner_id
        OR public.valid_competency_framework(
            p_role.competency_framework
        ) IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Approve the competency framework first.';
    END IF;

    IF p_role.screening_questionnaire IS NULL
        OR p_role.screening_revision <= 0
        OR p_role.screening_competency_revision
            IS DISTINCT FROM p_role.competency_revision
        OR public.valid_screening_questionnaire(
            p_role.screening_questionnaire
        ) IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Save a current screening questionnaire first.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            p_role.screening_questionnaire->'questions'
        ) AS q(item)
        WHERE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                p_role.competency_framework->'competencies'
            ) AS c(item)
            WHERE c.item->>'name' =
                q.item->>'competency_name'
        )
    ) OR EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            p_role.competency_framework->'competencies'
        ) AS c(item)
        WHERE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                p_role.screening_questionnaire->'questions'
            ) AS q(item)
            WHERE q.item->>'competency_name' =
                c.item->>'name'
        )
    ) THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Screening questionnaire requires review.';
    END IF;
END;
$$;

REVOKE ALL
ON FUNCTION public.require_current_screening(
    public.talent_roles
)
FROM PUBLIC, anon, authenticated;


-- Recruiter screening approval.

CREATE FUNCTION public.approve_screening_questionnaire(
    p_client_id uuid,
    p_job_id uuid,
    p_expected_competency_revision integer,
    p_expected_screening_revision integer
)
RETURNS SETOF public.talent_roles
LANGUAGE plpgsql
SECURITY DEFINER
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

    IF p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 0
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid revision.';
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

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Only draft requisitions can be edited.';
    END IF;

    IF v_role.competency_revision
        IS DISTINCT FROM p_expected_competency_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Competency framework changed.';
    END IF;

    IF v_role.screening_revision
        IS DISTINCT FROM p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening questionnaire changed.';
    END IF;

    PERFORM public.require_current_screening(v_role);

    -- Repeated approval is idempotent.

    IF v_role.screening_approved_at IS NOT NULL
        AND v_role.screening_approved_by = v_owner
    THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    UPDATE public.talent_roles AS r
    SET
        screening_approved_at = now(),
        screening_approved_by = v_owner
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$$;

REVOKE ALL
ON FUNCTION public.approve_screening_questionnaire(
    uuid, uuid, integer, integer
)
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE
ON FUNCTION public.approve_screening_questionnaire(
    uuid, uuid, integer, integer
)
TO authenticated;


-- Controlled requisition activation.

CREATE FUNCTION public.activate_requisition(
    p_client_id uuid,
    p_job_id uuid,
    p_expected_competency_revision integer,
    p_expected_screening_revision integer
)
RETURNS SETOF public.talent_roles
LANGUAGE plpgsql
SECURITY DEFINER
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

    IF p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 0
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid revision.';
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

    IF v_role.competency_revision
        IS DISTINCT FROM p_expected_competency_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Competency framework changed.';
    END IF;

    IF v_role.screening_revision
        IS DISTINCT FROM p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening questionnaire changed.';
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

    -- Repeated activation is idempotent.

    IF v_role.status = 'Active' THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Only draft requisitions can be activated.';
    END IF;

    UPDATE public.talent_roles AS r
    SET status = 'Active'
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$$;

REVOKE ALL
ON FUNCTION public.activate_requisition(
    uuid, uuid, integer, integer
)
FROM PUBLIC, anon, authenticated;

GRANT EXECUTE
ON FUNCTION public.activate_requisition(
    uuid, uuid, integer, integer
)
TO authenticated;
