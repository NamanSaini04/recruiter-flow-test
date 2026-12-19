ALTER TABLE public.talent_roles
    ADD COLUMN competency_approved_at timestamptz,
    ADD COLUMN competency_approved_by uuid,
    ADD COLUMN competency_revision integer NOT NULL DEFAULT 0;

ALTER TABLE public.talent_roles
    ADD CONSTRAINT talent_roles_competency_revision_check
    CHECK (competency_revision >= 0);

ALTER TABLE public.talent_roles
    ADD CONSTRAINT talent_roles_competency_approval_check
    CHECK (
        (
            competency_approved_at IS NULL
            AND competency_approved_by IS NULL
        )
        OR
        (
            competency_approved_at IS NOT NULL
            AND competency_approved_by IS NOT NULL
            AND competency_approved_by = owner_id
            AND competency_framework IS NOT NULL
        )
    );

REVOKE INSERT
ON TABLE public.talent_roles
FROM PUBLIC, anon, authenticated;

GRANT INSERT (
    id,
    client_id,
    owner_id,
    title,
    location,
    status,
    job_description,
    hiring_manager_notes,
    department,
    hiring_manager_name,
    hiring_manager_email,
    seniority_tier,
    salary_min,
    salary_max,
    salary_currency,
    salary_period,
    employment_type,
    notice_period_days,
    target_start_date,
    number_of_openings,
    jd_requirements,
    competency_framework
)
ON TABLE public.talent_roles
TO authenticated;

REVOKE UPDATE (
    competency_approved_at,
    competency_approved_by,
    competency_revision
)
ON TABLE public.talent_roles
FROM PUBLIC, anon, authenticated;

CREATE FUNCTION public.invalidate_competency_approval()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF ROW(
        NEW.title,
        NEW.location,
        NEW.department,
        NEW.seniority_tier,
        NEW.employment_type,
        NEW.job_description,
        NEW.hiring_manager_notes,
        NEW.jd_requirements,
        NEW.competency_framework
    ) IS DISTINCT FROM ROW(
        OLD.title,
        OLD.location,
        OLD.department,
        OLD.seniority_tier,
        OLD.employment_type,
        OLD.job_description,
        OLD.hiring_manager_notes,
        OLD.jd_requirements,
        OLD.competency_framework
    ) THEN
        NEW.competency_revision =
            OLD.competency_revision + 1;

        NEW.competency_approved_at = NULL;
        NEW.competency_approved_by = NULL;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER talent_roles_invalidate_competency_approval
BEFORE UPDATE ON public.talent_roles
FOR EACH ROW
EXECUTE FUNCTION public.invalidate_competency_approval();

REVOKE ALL
ON FUNCTION public.invalidate_competency_approval()
FROM PUBLIC, anon, authenticated;

CREATE FUNCTION public.approve_competency_framework(
    p_client_id uuid,
    p_job_id uuid,
    p_expected_revision integer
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

    IF p_expected_revision IS NULL
       OR p_expected_revision < 0 THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid competency revision.';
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
            USING MESSAGE = 'Only draft requisitions can be approved.';
    END IF;

    IF v_role.competency_revision <> p_expected_revision THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Framework changed. Review it again.';
    END IF;

    IF v_role.competency_framework IS NULL
       OR public.valid_competency_framework(
           v_role.competency_framework
       ) IS DISTINCT FROM TRUE THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'A valid competency framework is required.';
    END IF;

    IF v_role.competency_approved_at IS NOT NULL THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    UPDATE public.talent_roles AS r
    SET competency_approved_at = clock_timestamp(),
        competency_approved_by = v_owner
    WHERE r.id = p_job_id
      AND r.client_id = p_client_id
      AND r.owner_id = v_owner
      AND r.competency_revision = p_expected_revision
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$$;

REVOKE ALL
ON FUNCTION public.approve_competency_framework(
    uuid, uuid, integer
)
FROM PUBLIC, anon, authenticated, service_role;

GRANT EXECUTE
ON FUNCTION public.approve_competency_framework(
    uuid, uuid, integer
)
TO authenticated;