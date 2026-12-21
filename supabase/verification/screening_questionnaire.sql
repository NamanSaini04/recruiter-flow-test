BEGIN;

INSERT INTO auth.users (id, email)
VALUES
    (
        '91000000-0000-4000-8000-000000000001',
        'screening-owner@example.test'
    ),
    (
        '91000000-0000-4000-8000-000000000002',
        'screening-other@example.test'
    );

-- Transaction-local synthetic sessions for the verification identities.
-- No credentials or JWTs are generated; the surrounding transaction rolls back.
SELECT set_config('verification.owner_session', gen_random_uuid()::text, true);
SELECT set_config('verification.other_session', gen_random_uuid()::text, true);

INSERT INTO auth.sessions (id, user_id, created_at, updated_at, not_after)
VALUES (
    current_setting('verification.owner_session')::uuid,
    '91000000-0000-4000-8000-000000000001'::uuid,
    statement_timestamp(), statement_timestamp(), statement_timestamp() + interval '10 minutes'
), (
    current_setting('verification.other_session')::uuid,
    '91000000-0000-4000-8000-000000000002'::uuid,
    statement_timestamp(), statement_timestamp(), statement_timestamp() + interval '10 minutes'
);

SET LOCAL ROLE authenticated;

SELECT set_config(
    'request.jwt.claim.sub',
    '91000000-0000-4000-8000-000000000001',
    true
);
SELECT set_config(
    'request.jwt.claims',
    jsonb_build_object('sub', '91000000-0000-4000-8000-000000000001', 'role', 'authenticated',
        'session_id', current_setting('verification.owner_session'))::text,
    true
);
DO $session_fixture_check$
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE EXCEPTION 'Verification identity does not have an active session';
    END IF;
END;
$session_fixture_check$;

INSERT INTO public.talent_clients (
    id, owner_id, name
)
VALUES (
    '92000000-0000-4000-8000-000000000001',
    '91000000-0000-4000-8000-000000000001',
    'Screening Verification Company'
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
    '93000000-0000-4000-8000-000000000001',
    '92000000-0000-4000-8000-000000000001',
    '91000000-0000-4000-8000-000000000001',
    'Data Engineer',
    'Dubai',
    '{
        "competencies": [
            {
                "name": "Python",
                "description": "Python programming",
                "weight": 60
            },
            {
                "name": "SQL",
                "description": "Database queries",
                "weight": 40
            }
        ]
    }'::jsonb
);

DO $test$
DECLARE
    v_client uuid :=
        '92000000-0000-4000-8000-000000000001';

    v_job uuid :=
        '93000000-0000-4000-8000-000000000001';

    v_owner uuid :=
        '91000000-0000-4000-8000-000000000001';

    v_other uuid :=
        '91000000-0000-4000-8000-000000000002';

    v_role public.talent_roles%ROWTYPE;

    v_column text;

    v_questionnaire jsonb := '{
        "questions": [
            {
                "competency_name": "Python",
                "question": "Describe a Python project.",
                "evaluation_guidance":
                    "Look for practical programming evidence."
            },
            {
                "competency_name": "SQL",
                "question": "Describe your SQL experience.",
                "evaluation_guidance":
                    "Look for database querying evidence."
            }
        ]
    }'::jsonb;

    v_edited jsonb;

BEGIN

    v_edited := jsonb_set(
        v_questionnaire,
        '{questions,0,question}',
        to_jsonb(
            'Explain a challenging Python project.'::text
        )
    );

    -- Test 1: Initial defaults

    SELECT * INTO STRICT v_role
    FROM public.talent_roles
    WHERE id = v_job;

    IF v_role.screening_questionnaire IS NOT NULL
       OR v_role.screening_competency_revision IS NOT NULL
       OR v_role.screening_revision IS DISTINCT FROM 0
       OR v_role.screening_approved_at IS NOT NULL
       OR v_role.screening_approved_by IS NOT NULL
    THEN
        RAISE EXCEPTION 'FAIL: Initial defaults';
    END IF;

    RAISE NOTICE 'PASS 1: Initial defaults';


    -- Test 2: Unapproved competency framework

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client, v_job, 0, 0, v_questionnaire
        );

        RAISE EXCEPTION 'FAIL: Unapproved framework accepted';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 2: Unapproved framework rejected';
    END;


    -- Test 3: Invalid revision

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client, v_job, 0, -1, v_questionnaire
        );

        RAISE EXCEPTION 'FAIL: Negative revision accepted';

    EXCEPTION WHEN SQLSTATE 'PT422' THEN
        RAISE NOTICE 'PASS 3: Invalid revision rejected';
    END;


    -- Approve competency framework

    PERFORM *
    FROM public.approve_competency_framework(
        v_client, v_job, 0
    );


    -- Test 4: Successful questionnaire save

    SELECT * INTO STRICT v_role
    FROM public.save_screening_questionnaire(
        v_client, v_job, 0, 0, v_questionnaire
    );

    IF v_role.screening_questionnaire
           IS DISTINCT FROM v_questionnaire
       OR v_role.screening_revision IS DISTINCT FROM 1
       OR v_role.screening_competency_revision
           IS DISTINCT FROM 0
       OR v_role.screening_approved_at IS NOT NULL
       OR v_role.screening_approved_by IS NOT NULL
    THEN
        RAISE EXCEPTION 'FAIL: Questionnaire save';
    END IF;

    SELECT * INTO STRICT v_role
    FROM public.talent_roles
    WHERE id = v_job;

    IF v_role.screening_questionnaire
           IS DISTINCT FROM v_questionnaire
       OR v_role.screening_revision IS DISTINCT FROM 1
    THEN
        RAISE EXCEPTION 'FAIL: Questionnaire persistence';
    END IF;

    RAISE NOTICE 'PASS 4: Questionnaire saved and retrieved';


    -- Test 5: Unchanged save

    SELECT * INTO STRICT v_role
    FROM public.save_screening_questionnaire(
        v_client, v_job, 0, 1, v_questionnaire
    );

    IF v_role.screening_revision IS DISTINCT FROM 1
    THEN
        RAISE EXCEPTION 'FAIL: Unchanged save';
    END IF;

    RAISE NOTICE 'PASS 5: Unchanged save preserves revision';


    -- Test 6: Edited questionnaire

    SELECT * INTO STRICT v_role
    FROM public.save_screening_questionnaire(
        v_client, v_job, 0, 1, v_edited
    );

    IF v_role.screening_revision IS DISTINCT FROM 2
       OR v_role.screening_questionnaire
           IS DISTINCT FROM v_edited
    THEN
        RAISE EXCEPTION 'FAIL: Edited questionnaire';
    END IF;

    RAISE NOTICE 'PASS 6: Edit increments revision';


    -- Test 7: Stale questionnaire revision

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client, v_job, 0, 1, v_questionnaire
        );

        RAISE EXCEPTION 'FAIL: Stale revision accepted';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 7: Stale screening revision rejected';
    END;


    -- Test 8: Incorrect competency revision

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client, v_job, 1, 2, v_edited
        );

        RAISE EXCEPTION 'FAIL: Incorrect competency revision';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS 8: Incorrect competency revision rejected';
    END;


    -- Test 9: Invalid questionnaire structure

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client,
            v_job,
            0,
            2,
            '{"questions":[]}'::jsonb
        );

        RAISE EXCEPTION 'FAIL: Empty questionnaire accepted';

    EXCEPTION WHEN SQLSTATE 'PT422' THEN
        RAISE NOTICE 'PASS 9: Invalid questionnaire rejected';
    END;


    -- Test 10: Unknown competency

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client,
            v_job,
            0,
            2,
            jsonb_set(
                v_questionnaire,
                '{questions,0,competency_name}',
                to_jsonb('Unknown Skill'::text)
            )
        );

        RAISE EXCEPTION 'FAIL: Unknown competency accepted';

    EXCEPTION WHEN SQLSTATE 'PT422' THEN
        RAISE NOTICE 'PASS 10: Unknown competency rejected';
    END;


    -- Test 11: Missing competency

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client,
            v_job,
            0,
            2,
            v_questionnaire #- '{questions,1}'
        );

        RAISE EXCEPTION 'FAIL: Missing competency accepted';

    EXCEPTION WHEN SQLSTATE 'PT422' THEN
        RAISE NOTICE 'PASS 11: Missing competency rejected';
    END;


    -- Test 12: Column and function privileges

    FOREACH v_column IN ARRAY ARRAY[
        'screening_questionnaire',
        'screening_competency_revision',
        'screening_revision',
        'screening_approved_at',
        'screening_approved_by'
    ]
    LOOP
        IF has_column_privilege(
            'authenticated',
            'public.talent_roles',
            v_column,
            'UPDATE'
        )
        OR has_column_privilege(
            'authenticated',
            'public.talent_roles',
            v_column,
            'INSERT'
        )
        OR has_column_privilege(
            'anon',
            'public.talent_roles',
            v_column,
            'UPDATE'
        )
        OR has_column_privilege(
            'anon',
            'public.talent_roles',
            v_column,
            'INSERT'
        )
        THEN
            RAISE EXCEPTION
                'FAIL: Unsafe privileges for %',
                v_column;
        END IF;
    END LOOP;

    IF has_function_privilege(
        'anon',
        'public.save_screening_questionnaire(uuid,uuid,integer,integer,jsonb)',
        'EXECUTE'
    )
    THEN
        RAISE EXCEPTION 'FAIL: Anonymous RPC access';
    END IF;

    RAISE NOTICE 'PASS 12: Database privileges protected';


    -- Test 13: Direct database update rejected

    BEGIN
        UPDATE public.talent_roles
        SET screening_questionnaire = v_questionnaire
        WHERE id = v_job;

        RAISE EXCEPTION 'FAIL: Direct update allowed';

    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS 13: Direct update rejected';
    END;


    -- Test 14: Cross-account access rejected

    PERFORM set_config(
        'request.jwt.claim.sub',
        v_other::text,
        true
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

    IF EXISTS (
        SELECT 1
        FROM public.talent_roles
        WHERE id = v_job
    )
    THEN
        RAISE EXCEPTION 'FAIL: Cross-account read allowed';
    END IF;

    BEGIN
        PERFORM *
        FROM public.save_screening_questionnaire(
            v_client, v_job, 0, 2, v_questionnaire
        );

        RAISE EXCEPTION 'FAIL: Cross-account save allowed';

    EXCEPTION WHEN SQLSTATE 'PT404' THEN
        RAISE NOTICE 'PASS 14: Cross-account access rejected';
    END;

    PERFORM set_config(
        'request.jwt.claim.sub',
        v_owner::text,
        true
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

    SELECT * INTO STRICT v_role
    FROM public.talent_roles
    WHERE id = v_job;

    IF v_role.screening_questionnaire
           IS DISTINCT FROM v_edited
       OR v_role.screening_revision IS DISTINCT FROM 2
    THEN
        RAISE EXCEPTION 'FAIL: Rejected requests changed data';
    END IF;

END;
$test$;


-- Seed simulated approval metadata as the database
-- administrator, solely for testing invalidation.

RESET ROLE;

UPDATE public.talent_roles
SET
    screening_approved_at = CURRENT_TIMESTAMP,
    screening_approved_by = owner_id
WHERE id = '93000000-0000-4000-8000-000000000001';

SET LOCAL ROLE authenticated;

DO $test$
DECLARE
    v_client uuid :=
        '92000000-0000-4000-8000-000000000001';

    v_job uuid :=
        '93000000-0000-4000-8000-000000000001';

    v_role public.talent_roles%ROWTYPE;

    v_saved_questionnaire jsonb;

    v_approved_at timestamptz;

BEGIN

    SELECT * INTO STRICT v_role
    FROM public.talent_roles
    WHERE id = v_job;

    v_saved_questionnaire :=
        v_role.screening_questionnaire;

    v_approved_at :=
        v_role.screening_approved_at;

    IF v_approved_at IS NULL THEN
        RAISE EXCEPTION 'FAIL: Test approval setup';
    END IF;


    -- Test 15: Unrelated edit preserves approval

    UPDATE public.talent_roles
    SET hiring_manager_email = 'manager@example.test'
    WHERE id = v_job
    RETURNING * INTO v_role;

    IF v_role.screening_approved_at
           IS DISTINCT FROM v_approved_at
       OR v_role.screening_revision IS DISTINCT FROM 2
       OR v_role.screening_questionnaire
           IS DISTINCT FROM v_saved_questionnaire
    THEN
        RAISE EXCEPTION 'FAIL: Unrelated edit';
    END IF;

    RAISE NOTICE 'PASS 15: Unrelated edit preserves approval';


    -- Test 16: Relevant edit invalidates both approvals

    UPDATE public.talent_roles
    SET job_description = 'Updated data engineering role'
    WHERE id = v_job
    RETURNING * INTO v_role;

    IF v_role.competency_revision IS DISTINCT FROM 1
       OR v_role.competency_approved_at IS NOT NULL
       OR v_role.competency_approved_by IS NOT NULL
       OR v_role.screening_approved_at IS NOT NULL
       OR v_role.screening_approved_by IS NOT NULL
       OR v_role.screening_questionnaire
           IS DISTINCT FROM v_saved_questionnaire
       OR v_role.screening_competency_revision
           IS DISTINCT FROM 0
       OR v_role.screening_revision IS DISTINCT FROM 2
    THEN
        RAISE EXCEPTION 'FAIL: Approval invalidation';
    END IF;

    RAISE NOTICE 'PASS 16: Relevant edit invalidates approvals';


    -- Test 17: Reapproval and questionnaire resave

    PERFORM *
    FROM public.approve_competency_framework(
        v_client, v_job, 1
    );

    SELECT * INTO STRICT v_role
    FROM public.save_screening_questionnaire(
        v_client,
        v_job,
        1,
        2,
        v_saved_questionnaire
    );

    IF v_role.screening_revision IS DISTINCT FROM 3
       OR v_role.screening_competency_revision
           IS DISTINCT FROM 1
       OR v_role.screening_approved_at IS NOT NULL
    THEN
        RAISE EXCEPTION 'FAIL: Questionnaire resave';
    END IF;

    RAISE NOTICE 'PASS 17: Questionnaire saved against new revision';

END;
$test$;

RESET ROLE;

ROLLBACK;
