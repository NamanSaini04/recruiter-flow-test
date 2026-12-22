-- Prepare temporary synthetic test fixtures.

DO $$
DECLARE
    v_role public.talent_roles%ROWTYPE;
    v_app uuid := gen_random_uuid();
    v_legacy uuid := gen_random_uuid();

    v_outsider uuid := gen_random_uuid();

    v_owner_session uuid := gen_random_uuid();
    v_outsider_session uuid := gen_random_uuid();
    v_revoked_session uuid := gen_random_uuid();
    v_expired_session uuid := gen_random_uuid();

    v_answers jsonb;
BEGIN

    SELECT r.*
    INTO STRICT v_role
    FROM public.talent_roles r
    JOIN public.talent_clients c
        ON c.id = r.client_id
    WHERE c.name = 'Test Company'
      AND r.title = 'Data Analyst'
      AND r.status = 'Active';


    SELECT jsonb_agg(
        jsonb_build_object(
            'question_id', n,
            'answer', 'Synthetic assessment answer'
        )
        ORDER BY n
    )
    INTO v_answers
    FROM generate_series(
        1,
        jsonb_array_length(
            v_role.screening_questionnaire->'questions'
        )
    ) AS g(n);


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
    SELECT
        x.app_id,
        v_role.id,
        'Synthetic RPC Candidate',
        'rpc-' || x.app_id::text || '@example.test',
        x.app_id::text || '/cv.pdf',
        100,
        v_answers,
        v_role.screening_revision
    FROM unnest(
        ARRAY[v_app, v_legacy]
    ) AS x(app_id);


    -- Simulate a historical application without a snapshot.

    DELETE FROM public.talent_application_assessment_contexts
    WHERE application_id = v_legacy;


    -- Create a synthetic second recruiter.

    INSERT INTO auth.users (
        id, aud, role, email, created_at, updated_at
    )
    VALUES (
        v_outsider,
        'authenticated',
        'authenticated',
        'rpc-' || v_outsider::text || '@example.test',
        now(),
        now()
    );


    -- Create temporary test sessions.

    INSERT INTO auth.sessions (
        id, user_id, created_at, updated_at, not_after
    )
    VALUES
        (
            v_owner_session, v_role.owner_id,
            now(), now(), now() + interval '1 hour'
        ),
        (
            v_outsider_session, v_outsider,
            now(), now(), now() + interval '1 hour'
        ),
        (
            v_revoked_session, v_role.owner_id,
            now(), now(), now() + interval '1 hour'
        ),
        (
            v_expired_session, v_role.owner_id,
            now(), now(), now() - interval '1 hour'
        );


    DELETE FROM auth.sessions
    WHERE id = v_revoked_session;


    PERFORM set_config(
        'assessment_test.fixture',
        jsonb_build_object(
            'client_id', v_role.client_id,
            'job_id', v_role.id,
            'application_id', v_app,
            'legacy_id', v_legacy,

            'expected', jsonb_build_object(
                'application_id', v_app,
                'job_id', v_role.id,
                'competency_revision',
                    v_role.competency_revision,
                'screening_revision',
                    v_role.screening_revision,
                'competency_framework',
                    v_role.competency_framework,
                'screening_questionnaire',
                    v_role.screening_questionnaire
            ),

            'owner_claims', jsonb_build_object(
                'sub', v_role.owner_id,
                'role', 'authenticated',
                'session_id', v_owner_session
            ),

            'outsider_claims', jsonb_build_object(
                'sub', v_outsider,
                'role', 'authenticated',
                'session_id', v_outsider_session
            ),

            'revoked_claims', jsonb_build_object(
                'sub', v_role.owner_id,
                'role', 'authenticated',
                'session_id', v_revoked_session
            ),

            'expired_claims', jsonb_build_object(
                'sub', v_role.owner_id,
                'role', 'authenticated',
                'session_id', v_expired_session
            )
        )::text,
        true
    );

END;
$$;


-- Test the RPC as an authenticated recruiter.

SET LOCAL ROLE authenticated;

DO $$
DECLARE
    f jsonb :=
        current_setting('assessment_test.fixture')::jsonb;

    v_client uuid := (f->>'client_id')::uuid;
    v_job uuid := (f->>'job_id')::uuid;
    v_app uuid := (f->>'application_id')::uuid;
    v_legacy uuid := (f->>'legacy_id')::uuid;

    v_context record;
    v_case record;
BEGIN

    PERFORM set_config('request.jwt.claim', '', true);
    PERFORM set_config('request.jwt.claim.sub', '', true);

    PERFORM set_config(
        'request.jwt.claims',
        (f->'owner_claims')::text,
        true
    );


    -- Authorized owner receives the exact snapshot.

    SELECT *
    INTO STRICT v_context
    FROM public.get_application_assessment_context(
        v_client, v_job, v_app
    );

    IF (to_jsonb(v_context) - 'captured_at')
        IS DISTINCT FROM (f->'expected')
        OR v_context.captured_at IS NULL
    THEN
        RAISE EXCEPTION 'Incorrect assessment snapshot';
    END IF;

    RAISE NOTICE 'PASS 1: Owner receives exact snapshot';


    -- Authorization and input validation checks.

    FOR v_case IN
        SELECT *
        FROM (
            VALUES

            (
                'Wrong client',
                'owner_claims',
                gen_random_uuid(), v_job, v_app,
                'PT404'
            ),

            (
                'Wrong job',
                'owner_claims',
                v_client, gen_random_uuid(), v_app,
                'PT404'
            ),

            (
                'Unknown application',
                'owner_claims',
                v_client, v_job, gen_random_uuid(),
                'PT404'
            ),

            (
                'Different recruiter',
                'outsider_claims',
                v_client, v_job, v_app,
                'PT404'
            ),

            (
                'Revoked session',
                'revoked_claims',
                v_client, v_job, v_app,
                'PT401'
            ),

            (
                'Expired session',
                'expired_claims',
                v_client, v_job, v_app,
                'PT401'
            ),

            (
                'Missing historical snapshot',
                'owner_claims',
                v_client, v_job, v_legacy,
                'PT409'
            ),

            (
                'Null application identifier',
                'owner_claims',
                v_client, v_job, NULL::uuid,
                'PT422'
            )

        ) AS cases (
            label,
            claim_key,
            client_id,
            job_id,
            application_id,
            expected_state
        )
    LOOP

        PERFORM set_config(
            'request.jwt.claims',
            (f->v_case.claim_key)::text,
            true
        );

        BEGIN

            PERFORM public.get_application_assessment_context(
                v_case.client_id,
                v_case.job_id,
                v_case.application_id
            );

            RAISE EXCEPTION
                'Unexpected access: %', v_case.label;

        EXCEPTION
            WHEN OTHERS THEN
                IF SQLSTATE IS DISTINCT FROM
                    v_case.expected_state
                THEN
                    RAISE;
                END IF;
        END;

        RAISE NOTICE 'PASS: %', v_case.label;

    END LOOP;

END;
$$;

RESET ROLE;


-- Verify execution permissions.

DO $$
DECLARE
    v_role text;
BEGIN

    IF NOT has_function_privilege(
        'authenticated',
        'public.get_application_assessment_context(uuid,uuid,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Authenticated RPC permission missing';
    END IF;

    FOREACH v_role IN ARRAY
        ARRAY['anon', 'service_role']
    LOOP

        IF has_function_privilege(
            v_role,
            'public.get_application_assessment_context(uuid,uuid,uuid)',
            'EXECUTE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected RPC access for %', v_role;
        END IF;

    END LOOP;

    FOREACH v_role IN ARRAY
        ARRAY['anon', 'authenticated', 'service_role']
    LOOP

        IF has_table_privilege(
            v_role,
            'public.talent_application_assessment_contexts',
            'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'
        ) THEN
            RAISE EXCEPTION
                'Unexpected direct table access for %', v_role;
        END IF;

    END LOOP;

    RAISE NOTICE 'PASS 10: RPC and table permissions';

END;
$$;


-- Anonymous execution must fail.

SET LOCAL ROLE anon;

DO $$
BEGIN
    BEGIN

        PERFORM public.get_application_assessment_context(
            NULL, NULL, NULL
        );

        RAISE EXCEPTION 'Anonymous access accepted';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS 11: Anonymous access denied';
    END;
END;
$$;

RESET ROLE;


-- Service-role execution must also fail.

SET LOCAL ROLE service_role;

DO $$
BEGIN
    BEGIN

        PERFORM public.get_application_assessment_context(
            NULL, NULL, NULL
        );

        RAISE EXCEPTION 'Service-role access accepted';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS 12: Service-role access denied';
    END;
END;
$$;

RESET ROLE;