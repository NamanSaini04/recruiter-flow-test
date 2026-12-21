-- Execute inside a transaction and finish with ROLLBACK.

SELECT set_config(
    'verification.owner', gen_random_uuid()::text, true
);

SELECT set_config(
    'verification.other', gen_random_uuid()::text, true
);

SELECT set_config(
    'verification.client', gen_random_uuid()::text, true
);

SELECT set_config(
    'verification.job', gen_random_uuid()::text, true
);

INSERT INTO auth.users (id, email)
VALUES
(
    current_setting('verification.owner')::uuid,
    current_setting('verification.owner') || '@example.invalid'
),
(
    current_setting('verification.other')::uuid,
    current_setting('verification.other') || '@example.invalid'
);

INSERT INTO public.talent_clients (id, owner_id, name)
VALUES (
    current_setting('verification.client')::uuid,
    current_setting('verification.owner')::uuid,
    'Activation verification client'
);

INSERT INTO public.talent_roles (
    id,
    client_id,
    owner_id,
    title,
    location,
    competency_framework
)
VALUES (
    current_setting('verification.job')::uuid,
    current_setting('verification.client')::uuid,
    current_setting('verification.owner')::uuid,
    'Data Analyst',
    'Dubai',
    '{
        "competencies": [
            {
                "name": "Python",
                "description": "Analyse business data",
                "weight": 60
            },
            {
                "name": "SQL",
                "description": "Query relational databases",
                "weight": 40
            }
        ]
    }'::jsonb
);

-- Transaction-local synthetic sessions for the verification identities.
-- No credentials or JWTs are generated; the surrounding transaction rolls back.
SELECT set_config('verification.owner_session', gen_random_uuid()::text, true);
SELECT set_config('verification.other_session', gen_random_uuid()::text, true);

INSERT INTO auth.sessions (id, user_id, created_at, updated_at, not_after)
VALUES (
    current_setting('verification.owner_session')::uuid,
    current_setting('verification.owner')::uuid,
    statement_timestamp(), statement_timestamp(), statement_timestamp() + interval '10 minutes'
), (
    current_setting('verification.other_session')::uuid,
    current_setting('verification.other')::uuid,
    statement_timestamp(), statement_timestamp(), statement_timestamp() + interval '10 minutes'
);

SET LOCAL ROLE authenticated;

SELECT set_config('request.jwt.claims', '{}', true);
SELECT set_config('request.jwt.claim.sub', '', true);

DO $$
DECLARE
    v_owner uuid :=
        current_setting('verification.owner')::uuid;

    v_other uuid :=
        current_setting('verification.other')::uuid;

    v_client uuid :=
        current_setting('verification.client')::uuid;

    v_job uuid :=
        current_setting('verification.job')::uuid;

    v_role public.talent_roles%ROWTYPE;
    v_timestamp timestamptz;
    v_count integer;

    v_questionnaire jsonb := '{
        "questions": [
            {
                "competency_name": "Python",
                "question": "Describe a Python data project.",
                "evaluation_guidance": "Look for relevant practical experience."
            },
            {
                "competency_name": "SQL",
                "question": "Describe a relational database query.",
                "evaluation_guidance": "Look for relevant SQL techniques."
            }
        ]
    }'::jsonb;

BEGIN

    -- 01: Authentication required.

    BEGIN
        PERFORM *
        FROM public.approve_screening_questionnaire(
            v_client, v_job, 0, 0
        );

        RAISE EXCEPTION 'Unexpected unauthenticated approval';

    EXCEPTION WHEN SQLSTATE 'PT401' THEN
        RAISE NOTICE 'PASS 01: Authentication required';
    END;


    -- 02: Cross-account approval rejected.

    PERFORM set_config(
        'request.jwt.claim.sub', v_other::text, true
    );
    PERFORM set_config(
        'request.jwt.claims',
        jsonb_build_object('sub', v_other::text, 'role', 'authenticated',
            'session_id', current_setting('verification.other_session'))::text,
        true
    );
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE EXCEPTION 'Verification identity does not have an active session';
    END IF;

    BEGIN
        PERFORM *
        FROM public.approve_screening_questionnaire(
            v_client, v_job, 0, 0
        );

        RAISE EXCEPTION 'Unexpected cross-account approval';

    EXCEPTION WHEN SQLSTATE 'PT404' THEN
        RAISE NOTICE 'PASS 02: Cross-account approval rejected';
    END;


    -- 03: Cross-account activation rejected.

    BEGIN
        PERFORM *
        FROM public.activate_requisition(
            v_client, v_job, 0, 0
        );

        RAISE EXCEPTION 'Unexpected cross-account activation';

    EXCEPTION WHEN SQLSTATE 'PT404' THEN
        RAISE NOTICE 'PASS 03: Cross-account activation rejected';
    END;

    PERFORM set_config(
        'request.jwt.claim.sub', v_owner::text, true
    );
    PERFORM set_config(
        'request.jwt.claims',
        jsonb_build_object('sub', v_owner::text, 'role', 'authenticated',
            'session_id', current_setting('verification.owner_session'))::text,
        true
    );
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE EXCEPTION 'Verification identity does not have an active session';
    END IF;


    -- 04: Approval before competency approval rejected.

    BEGIN
        PERFORM *
        FROM public.approve_screening_questionnaire(
            v_client, v_job, 0, 0
        );

        RAISE EXCEPTION 'Unexpected early screening approval';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 04: Early screening approval rejected';
    END;


    -- 05: Direct status modification rejected.

    BEGIN
        UPDATE public.talent_roles
        SET status = 'Active'
        WHERE id = v_job;

        RAISE EXCEPTION 'Unexpected direct status update';

    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS 05: Direct status modification rejected';
    END;


    -- 06: Direct creation of active requisition rejected.

    BEGIN
        INSERT INTO public.talent_roles (
            id, client_id, owner_id,
            title, location, status
        )
        VALUES (
            gen_random_uuid(),
            v_client,
            v_owner,
            'Forged active role',
            'Dubai',
            'Active'
        );

        RAISE EXCEPTION 'Unexpected active requisition insertion';

    EXCEPTION
        WHEN insufficient_privilege OR check_violation THEN
            RAISE NOTICE 'PASS 06: Direct active insertion rejected';
    END;


    -- 07: Approve competencies and save questionnaire.

    PERFORM *
    FROM public.approve_competency_framework(
        v_client, v_job, 0
    );

    SELECT *
    INTO v_role
    FROM public.save_screening_questionnaire(
        v_client, v_job, 0, 0, v_questionnaire
    );

    IF v_role.screening_revision IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'Unexpected screening revision';
    END IF;

    RAISE NOTICE 'PASS 07: Questionnaire saved';


    -- 08: Activation without screening approval rejected.

    BEGIN
        PERFORM *
        FROM public.activate_requisition(
            v_client, v_job, 0, 1
        );

        RAISE EXCEPTION 'Unexpected unapproved activation';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 08: Unapproved activation rejected';
    END;


    -- 09: Stale screening revision rejected.

    BEGIN
        PERFORM *
        FROM public.approve_screening_questionnaire(
            v_client, v_job, 0, 0
        );

        RAISE EXCEPTION 'Unexpected stale approval';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 09: Stale approval rejected';
    END;


    -- 10: Valid screening approval.

    SELECT *
    INTO v_role
    FROM public.approve_screening_questionnaire(
        v_client, v_job, 0, 1
    );

    IF v_role.screening_approved_at IS NULL
        OR v_role.screening_approved_by
            IS DISTINCT FROM v_owner
        OR v_role.screening_revision IS DISTINCT FROM 1
    THEN
        RAISE EXCEPTION 'Invalid approval metadata';
    END IF;

    v_timestamp := v_role.screening_approved_at;

    RAISE NOTICE 'PASS 10: Screening approval successful';


    -- 11: Repeated approval preserves the timestamp.

    SELECT *
    INTO v_role
    FROM public.approve_screening_questionnaire(
        v_client, v_job, 0, 1
    );

    IF v_role.screening_approved_at
        IS DISTINCT FROM v_timestamp
    THEN
        RAISE EXCEPTION 'Approval was not idempotent';
    END IF;

    RAISE NOTICE 'PASS 11: Approval is idempotent';


    -- 12: Questionnaire editing invalidates approval.

    v_questionnaire := jsonb_set(
        v_questionnaire,
        '{questions,0,question}',
        to_jsonb('Describe a Python analytics project.'::text)
    );

    SELECT *
    INTO v_role
    FROM public.save_screening_questionnaire(
        v_client, v_job, 0, 1, v_questionnaire
    );

    IF v_role.screening_approved_at IS NOT NULL
        OR v_role.screening_approved_by IS NOT NULL
        OR v_role.screening_revision IS DISTINCT FROM 2
    THEN
        RAISE EXCEPTION 'Approval invalidation failed';
    END IF;

    RAISE NOTICE 'PASS 12: Edits invalidate screening approval';


    -- 13: Stale activation rejected.

    BEGIN
        PERFORM *
        FROM public.activate_requisition(
            v_client, v_job, 0, 1
        );

        RAISE EXCEPTION 'Unexpected stale activation';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 13: Stale activation rejected';
    END;


    -- 14: Reapprove and activate.

    PERFORM *
    FROM public.approve_screening_questionnaire(
        v_client, v_job, 0, 2
    );

    SELECT *
    INTO v_role
    FROM public.activate_requisition(
        v_client, v_job, 0, 2
    );

    IF v_role.status IS DISTINCT FROM 'Active'
        OR v_role.screening_approved_at IS NULL
        OR v_role.competency_approved_at IS NULL
    THEN
        RAISE EXCEPTION 'Activation failed';
    END IF;

    RAISE NOTICE 'PASS 14: Requisition activated';


    -- 15: Repeated activation is idempotent.

    SELECT *
    INTO v_role
    FROM public.activate_requisition(
        v_client, v_job, 0, 2
    );

    IF v_role.status IS DISTINCT FROM 'Active'
        OR v_role.screening_revision IS DISTINCT FROM 2
    THEN
        RAISE EXCEPTION 'Activation was not idempotent';
    END IF;

    RAISE NOTICE 'PASS 15: Activation is idempotent';


    -- 16: Active questionnaire cannot be edited.

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client, v_job, 0, 2, v_questionnaire
        );

        RAISE EXCEPTION 'Unexpected active questionnaire edit';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 16: Active questionnaire is locked';
    END;


    -- 17: Active requisition cannot be edited directly.

    UPDATE public.talent_roles
    SET title = 'Unexpected edited title'
    WHERE id = v_job;

    GET DIAGNOSTICS v_count = ROW_COUNT;

    IF v_count <> 0 THEN
        RAISE EXCEPTION 'Active requisition was editable';
    END IF;

    RAISE NOTICE 'PASS 17: Active requisition is read-only';

END;
$$;

RESET ROLE;
