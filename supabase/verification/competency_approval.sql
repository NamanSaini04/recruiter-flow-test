BEGIN;

INSERT INTO auth.users (id, email)
VALUES
    (
        '81000000-0000-4000-8000-000000000001',
        'approval-owner@example.test'
    ),
    (
        '81000000-0000-4000-8000-000000000002',
        'approval-other@example.test'
    );

SET LOCAL ROLE authenticated;

SELECT set_config(
    'request.jwt.claim.sub',
    '81000000-0000-4000-8000-000000000001',
    true
);

INSERT INTO public.talent_clients (id, owner_id, name)
VALUES (
    '82000000-0000-4000-8000-000000000001',
    '81000000-0000-4000-8000-000000000001',
    'Approval Test Company'
);

INSERT INTO public.talent_roles (
    id,
    client_id,
    owner_id,
    title,
    location,
    competency_framework
)
VALUES
(
    '83000000-0000-4000-8000-000000000001',
    '82000000-0000-4000-8000-000000000001',
    '81000000-0000-4000-8000-000000000001',
    'AI Engineer',
    'Dubai',
    '{"competencies":[{"name":"Python","description":"Develop applications","weight":100}]}'::jsonb
),
(
    '83000000-0000-4000-8000-000000000002',
    '82000000-0000-4000-8000-000000000001',
    '81000000-0000-4000-8000-000000000001',
    'Data Analyst',
    'Dubai',
    NULL
);

DO $$
DECLARE
    v_client uuid := '82000000-0000-4000-8000-000000000001';
    v_job uuid := '83000000-0000-4000-8000-000000000001';
    v_empty_job uuid := '83000000-0000-4000-8000-000000000002';
    v_role public.talent_roles%ROWTYPE;
    v_approved_at timestamptz;
BEGIN
    SELECT * INTO v_role
    FROM public.approve_competency_framework(
        v_client, v_job, 0
    );

    IF v_role.competency_approved_at IS NULL
       OR v_role.competency_approved_by
          IS DISTINCT FROM auth.uid() THEN
        RAISE EXCEPTION 'FAIL: Owner approval';
    END IF;

    RAISE NOTICE 'PASS: Owner approval';

    v_approved_at := v_role.competency_approved_at;

    SELECT * INTO v_role
    FROM public.approve_competency_framework(
        v_client, v_job, 0
    );

    IF v_role.competency_approved_at
       IS DISTINCT FROM v_approved_at THEN
        RAISE EXCEPTION 'FAIL: Repeated approval';
    END IF;

    RAISE NOTICE 'PASS: Repeated approval';

    UPDATE public.talent_roles
    SET hiring_manager_email = 'manager@example.test'
    WHERE id = v_job
    RETURNING * INTO v_role;

    IF v_role.competency_revision IS DISTINCT FROM 0
       OR v_role.competency_approved_at
          IS DISTINCT FROM v_approved_at THEN
        RAISE EXCEPTION 'FAIL: Unrelated edit';
    END IF;

    RAISE NOTICE 'PASS: Unrelated edit preserves approval';

    UPDATE public.talent_roles
    SET job_description = 'Updated job description'
    WHERE id = v_job
    RETURNING * INTO v_role;

    IF v_role.competency_revision IS DISTINCT FROM 1
       OR v_role.competency_approved_at IS NOT NULL
       OR v_role.competency_approved_by IS NOT NULL THEN
        RAISE EXCEPTION 'FAIL: Approval invalidation';
    END IF;

    RAISE NOTICE 'PASS: Relevant edit invalidates approval';

    BEGIN
        PERFORM public.approve_competency_framework(
            v_client, v_job, 0
        );

        RAISE EXCEPTION 'FAIL: Outdated revision accepted';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS: Outdated revision rejected';
    END;

    SELECT * INTO v_role
    FROM public.approve_competency_framework(
        v_client, v_job, 1
    );

    IF v_role.competency_approved_at IS NULL THEN
        RAISE EXCEPTION 'FAIL: Reapproval';
    END IF;

    RAISE NOTICE 'PASS: Current revision reapproved';

    BEGIN
        PERFORM public.approve_competency_framework(
            v_client, v_empty_job, 0
        );

        RAISE EXCEPTION 'FAIL: Empty framework approved';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS: Empty framework rejected';
    END;

    BEGIN
        UPDATE public.talent_roles
        SET competency_revision = 99
        WHERE id = v_job;

        RAISE EXCEPTION 'FAIL: Direct revision modification';

    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS: Direct revision modification blocked';
    END;
END;
$$;

SELECT set_config(
    'request.jwt.claim.sub',
    '81000000-0000-4000-8000-000000000002',
    true
);

DO $$
BEGIN
    BEGIN
        PERFORM public.approve_competency_framework(
            '82000000-0000-4000-8000-000000000001',
            '83000000-0000-4000-8000-000000000001',
            1
        );

        RAISE EXCEPTION 'FAIL: Unauthorized approval';

    EXCEPTION WHEN SQLSTATE 'PT404' THEN
        RAISE NOTICE 'PASS: Unauthorized approval blocked';
    END;
END;
$$;

RESET ROLE;

ROLLBACK;

SELECT COUNT(*) AS remaining_test_records
FROM public.talent_roles
WHERE id IN (
    '83000000-0000-4000-8000-000000000001',
    '83000000-0000-4000-8000-000000000002'
);
