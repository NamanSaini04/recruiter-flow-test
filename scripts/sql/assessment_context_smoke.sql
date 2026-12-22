DO $$
DECLARE
    v_role public.talent_roles%ROWTYPE;
    v_app uuid := gen_random_uuid();
    v_bad_app uuid := gen_random_uuid();
    v_bad_revision integer;
    v_answers jsonb;
    v_db_role text;
BEGIN

    -- Check 1: No incorrect historical backfill.

    IF EXISTS (
        SELECT 1
        FROM public.talent_application_assessment_contexts
    ) THEN
        RAISE EXCEPTION 'Unexpected historical contexts';
    END IF;

    RAISE NOTICE 'PASS 1: No incorrect backfill';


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


    -- Check 2: Correct assessment context captured.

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
    VALUES (
        v_app,
        v_role.id,
        'Synthetic Assessment Candidate',
        'snapshot-' || v_app::text || '@example.test',
        v_app::text || '/cv.pdf',
        100,
        v_answers,
        v_role.screening_revision
    );

    IF NOT EXISTS (
        SELECT 1
        FROM public.talent_application_assessment_contexts
        WHERE application_id = v_app
          AND competency_revision = v_role.competency_revision
          AND screening_revision = v_role.screening_revision
          AND competency_framework = v_role.competency_framework
          AND screening_questionnaire = v_role.screening_questionnaire
    ) THEN
        RAISE EXCEPTION 'Assessment context mismatch';
    END IF;

    RAISE NOTICE 'PASS 2: Correct assessment context';


    -- Check 3: Reject incorrect revision.

    v_bad_revision :=
        CASE
            WHEN v_role.screening_revision = 1 THEN 2
            ELSE v_role.screening_revision - 1
        END;

    BEGIN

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
        VALUES (
            v_bad_app,
            v_role.id,
            'Synthetic Invalid Candidate',
            'invalid-' || v_bad_app::text || '@example.test',
            v_bad_app::text || '/cv.pdf',
            100,
            v_answers,
            v_bad_revision
        );

        RAISE EXCEPTION 'Incorrect revision accepted';

    EXCEPTION
        WHEN SQLSTATE 'PT409' THEN
            NULL;
    END;

    IF EXISTS (
        SELECT 1
        FROM public.talent_applications
        WHERE id = v_bad_app
    ) OR EXISTS (
        SELECT 1
        FROM public.talent_application_assessment_contexts
        WHERE application_id = v_bad_app
    ) THEN
        RAISE EXCEPTION 'Incomplete application remained';
    END IF;

    RAISE NOTICE 'PASS 3: Incorrect revision rejected';


    -- Check 4: Row-level security.

    IF NOT EXISTS (
        SELECT 1
        FROM pg_class
        WHERE oid =
            'public.talent_application_assessment_contexts'::regclass
        AND relrowsecurity
    ) THEN
        RAISE EXCEPTION 'RLS not enabled';
    END IF;

    RAISE NOTICE 'PASS 4: RLS enabled';


    -- Check 5: Restricted permissions.

    FOREACH v_db_role IN ARRAY
        ARRAY['anon', 'authenticated', 'service_role']
    LOOP

        IF has_table_privilege(
            v_db_role,
            'public.talent_application_assessment_contexts',
            'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'
        ) OR has_function_privilege(
            v_db_role,
            'public.capture_application_assessment_context()',
            'EXECUTE'
        ) THEN
            RAISE EXCEPTION
                'Unexpected permissions for %', v_db_role;
        END IF;

    END LOOP;

    RAISE NOTICE 'PASS 5: Direct permissions restricted';


    -- Check 6: Cascade deletion.

    DELETE FROM public.talent_applications
    WHERE id = v_app;

    IF EXISTS (
        SELECT 1
        FROM public.talent_application_assessment_contexts
        WHERE application_id = v_app
    ) THEN
        RAISE EXCEPTION 'Orphaned assessment context';
    END IF;

    RAISE NOTICE 'PASS 6: Cascade deletion';

END;
$$;