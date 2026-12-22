DO $$
DECLARE
    v_application uuid;
    v_owner uuid;

    v_first uuid := gen_random_uuid();
    v_second uuid := gen_random_uuid();

    v_framework jsonb;
    v_result jsonb;
    v_role text;
BEGIN

    -- Locate our existing synthetic application.

    SELECT
        a.id,
        r.owner_id,
        c.competency_framework
    INTO STRICT
        v_application,
        v_owner,
        v_framework
    FROM public.talent_applications a
    JOIN public.talent_roles r
        ON r.id = a.job_id
    JOIN public.talent_application_assessment_contexts c
        ON c.application_id = a.id
    WHERE a.candidate_email =
        'assessment-demo-2212@example.com';


    -- Construct an incomplete synthetic assessment.

    SELECT jsonb_build_object(
        'competencies',
        jsonb_agg(
            jsonb_build_object(
                'competency_name', item ->> 'name',
                'score', NULL::integer,
                'evidence', '[]'::jsonb,
                'rationale', 'Synthetic persistence test.',
                'missing_evidence',
                    jsonb_build_array('Further evidence required.')
            )
        )
    )
    INTO v_result
    FROM jsonb_array_elements(
        v_framework -> 'competencies'
    ) AS c(item);


    -- Test 1: RLS enabled.

    IF NOT EXISTS (
        SELECT 1
        FROM pg_class
        WHERE oid =
            'public.talent_application_assessments'::regclass
        AND relrowsecurity
    ) THEN
        RAISE EXCEPTION 'RLS is not enabled.';
    END IF;

    RAISE NOTICE 'PASS 1: RLS enabled';


    -- Test 2: No direct table access.

    FOREACH v_role IN ARRAY
        ARRAY['anon', 'authenticated', 'service_role']
    LOOP

        IF has_table_privilege(
            v_role,
            'public.talent_application_assessments',
            'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER'
        ) THEN
            RAISE EXCEPTION
                'Unexpected direct access for %', v_role;
        END IF;

    END LOOP;

    RAISE NOTICE 'PASS 2: Direct table access denied';


    -- Test 3: Multiple generations preserve history.

    INSERT INTO public.talent_application_assessments (
        id,
        application_id,
        generated_by,
        model_id,
        rubric_version,
        assessment_result,
        overall_score,
        coverage,
        cv_text_available
    )
    VALUES
    (
        v_first,
        v_application,
        v_owner,
        'synthetic-test-model',
        'v1-provisional',
        v_result,
        NULL,
        0,
        FALSE
    ),
    (
        v_second,
        v_application,
        v_owner,
        'synthetic-test-model',
        'v1-provisional',
        v_result,
        NULL,
        0,
        FALSE
    );

    IF (
        SELECT count(*)
        FROM public.talent_application_assessments
        WHERE application_id = v_application
    ) <> 2 THEN
        RAISE EXCEPTION 'Assessment history not preserved.';
    END IF;

    RAISE NOTICE 'PASS 3: Assessment history preserved';


    -- Test 4: Full coverage requires an overall score.

    BEGIN
        UPDATE public.talent_application_assessments
        SET coverage = 100
        WHERE id = v_first;

        RAISE EXCEPTION 'Missing overall score was accepted.';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS 4: Missing overall score rejected';
    END;


    -- Test 5: Partial coverage cannot have an overall score.

    BEGIN
        UPDATE public.talent_application_assessments
        SET coverage = 60, overall_score = 80
        WHERE id = v_first;

        RAISE EXCEPTION 'Invalid partial score was accepted.';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS 5: Invalid partial score rejected';
    END;


    -- Test 6: Negative coverage rejected.

    BEGIN
        UPDATE public.talent_application_assessments
        SET coverage = -1
        WHERE id = v_first;

        RAISE EXCEPTION 'Negative coverage was accepted.';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS 6: Negative coverage rejected';
    END;


    -- Test 7: Excessive coverage rejected.

    BEGIN
        UPDATE public.talent_application_assessments
        SET coverage = 101
        WHERE id = v_first;

        RAISE EXCEPTION 'Excessive coverage was accepted.';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS 7: Excessive coverage rejected';
    END;


    -- Test 8: Invalid assessment JSON rejected.

    BEGIN
        UPDATE public.talent_application_assessments
        SET assessment_result = '{}'::jsonb
        WHERE id = v_first;

        RAISE EXCEPTION 'Invalid assessment JSON accepted.';
    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS 8: Invalid assessment JSON rejected';
    END;


    -- Test 9: Historical context required.

    BEGIN
        UPDATE public.talent_application_assessments
        SET application_id = gen_random_uuid()
        WHERE id = v_first;

        RAISE EXCEPTION 'Missing context was accepted.';
    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE 'PASS 9: Missing context rejected';
    END;


    -- Test 10: Duplicate assessment IDs rejected.

    BEGIN
        UPDATE public.talent_application_assessments
        SET id = v_second
        WHERE id = v_first;

        RAISE EXCEPTION 'Duplicate assessment ID accepted.';
    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE 'PASS 10: Duplicate ID rejected';
    END;

    RAISE NOTICE 'ALL 10 ASSESSMENT PERSISTENCE TESTS PASSED';

END;
$$;