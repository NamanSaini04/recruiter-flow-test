-- Reuse fixtures from assessment_context_rpc_smoke.sql.

SET LOCAL ROLE authenticated;

DO $$
DECLARE
    f jsonb :=
        current_setting('assessment_test.fixture')::jsonb;
BEGIN

    PERFORM set_config(
        'request.jwt.claims',
        (f->'owner_claims')::text,
        true
    );

    IF EXISTS (
        SELECT 1
        FROM public.get_latest_application_assessment(
            (f->>'client_id')::uuid,
            (f->>'job_id')::uuid,
            (f->>'application_id')::uuid
        )
    ) THEN
        RAISE EXCEPTION 'Unexpected existing assessment.';
    END IF;

    RAISE NOTICE 'PASS 1: Unassessed applicant returns no rows';

END;
$$;

RESET ROLE;


-- Create two temporary assessment generations.

DO $$
DECLARE
    f jsonb :=
        current_setting('assessment_test.fixture')::jsonb;

    v_app uuid := (f->>'application_id')::uuid;

    v_owner uuid :=
        (f->'owner_claims'->>'sub')::uuid;

    v_old uuid := gen_random_uuid();
    v_latest uuid := gen_random_uuid();

    v_result jsonb;
BEGIN

    SELECT jsonb_build_object(
        'competencies',
        jsonb_agg(
            jsonb_build_object(
                'competency_name', item->>'name',
                'score', NULL::integer,
                'evidence', '[]'::jsonb,
                'rationale', 'Synthetic assessment.',
                'missing_evidence',
                    jsonb_build_array('Further evidence required.')
            )
        )
    )
    INTO v_result
    FROM jsonb_array_elements(
        f->'expected'->'competency_framework'->'competencies'
    ) AS c(item);


    INSERT INTO public.talent_application_assessments (
        id,
        application_id,
        generated_by,
        model_id,
        rubric_version,
        assessment_result,
        overall_score,
        coverage,
        cv_text_available,
        generated_at
    )
    VALUES
    (
        v_old,
        v_app,
        v_owner,
        'synthetic-previous',
        'v1-provisional',
        v_result,
        NULL,
        0,
        FALSE,
        now() - interval '1 minute'
    ),
    (
        v_latest,
        v_app,
        v_owner,
        'synthetic-latest',
        'v1-provisional',
        v_result,
        NULL,
        0,
        FALSE,
        now()
    );


    PERFORM set_config(
        'assessment_test.latest_id',
        v_latest::text,
        true
    );

    PERFORM set_config(
        'assessment_test.latest_result',
        v_result::text,
        true
    );

END;
$$;


SET LOCAL ROLE authenticated;

DO $$
DECLARE
    f jsonb :=
        current_setting('assessment_test.fixture')::jsonb;

    v_client uuid := (f->>'client_id')::uuid;
    v_job uuid := (f->>'job_id')::uuid;
    v_app uuid := (f->>'application_id')::uuid;
    v_legacy uuid := (f->>'legacy_id')::uuid;

    v_latest uuid :=
        current_setting('assessment_test.latest_id')::uuid;

    v_result record;
    v_case record;
BEGIN

    PERFORM set_config(
        'request.jwt.claims',
        (f->'owner_claims')::text,
        true
    );


    -- Only the correct latest generation is returned.

    SELECT *
    INTO STRICT v_result
    FROM public.get_latest_application_assessment(
        v_client, v_job, v_app
    );


    IF v_result.assessment_id IS DISTINCT FROM v_latest
        OR v_result.application_id IS DISTINCT FROM v_app
        OR v_result.job_id IS DISTINCT FROM v_job
        OR v_result.model_id IS DISTINCT FROM 'synthetic-latest'
        OR v_result.competency_revision IS DISTINCT FROM
            (f->'expected'->>'competency_revision')::integer
        OR v_result.screening_revision IS DISTINCT FROM
            (f->'expected'->>'screening_revision')::integer
        OR v_result.assessment_result IS DISTINCT FROM
            current_setting('assessment_test.latest_result')::jsonb
        OR v_result.overall_score IS NOT NULL
        OR v_result.coverage IS DISTINCT FROM 0::numeric
    THEN
        RAISE EXCEPTION 'Incorrect latest assessment.';
    END IF;

    RAISE NOTICE 'PASS 2: Owner receives exact latest assessment';


    -- Authorization and invalid identifier tests.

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
                    'Missing historical context',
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

            PERFORM public.get_latest_application_assessment(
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


-- Verify permissions.

DO $$
DECLARE
    v_role text;
BEGIN

    IF NOT has_function_privilege(
        'authenticated',
        'public.get_latest_application_assessment(uuid,uuid,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Authenticated RPC permission missing.';
    END IF;

    FOREACH v_role IN ARRAY
        ARRAY['anon', 'service_role']
    LOOP

        IF has_function_privilege(
            v_role,
            'public.get_latest_application_assessment(uuid,uuid,uuid)',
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
            'public.talent_application_assessments',
            'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'
        ) THEN
            RAISE EXCEPTION
                'Unexpected direct table access for %', v_role;
        END IF;

    END LOOP;

    RAISE NOTICE 'PASS 11: RPC and table permissions';

END;
$$;


-- Anonymous access denied.

SET LOCAL ROLE anon;

DO $$
BEGIN
    BEGIN

        PERFORM public.get_latest_application_assessment(
            NULL, NULL, NULL
        );

        RAISE EXCEPTION 'Anonymous access accepted.';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS 12: Anonymous access denied';
    END;
END;
$$;

RESET ROLE;


-- Service-role retrieval denied.

SET LOCAL ROLE service_role;

DO $$
BEGIN
    BEGIN

        PERFORM public.get_latest_application_assessment(
            NULL, NULL, NULL
        );

        RAISE EXCEPTION 'Unexpected service-role access.';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS 13: Service-role access denied';
    END;
END;
$$;

RESET ROLE;