DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM storage.buckets
        WHERE id = 'talent-candidate-cvs'
        AND public = false
        AND file_size_limit = 5242880
        AND allowed_mime_types =
            ARRAY['application/pdf']::text[]
    ) THEN
        RAISE EXCEPTION 'CV bucket configuration invalid.';
    END IF;

    RAISE NOTICE 'PASS 01: Private CV bucket configured';


    IF NOT EXISTS (
        SELECT 1
        FROM pg_class
        WHERE oid = 'public.talent_applications'::regclass
        AND relrowsecurity
    ) THEN
        RAISE EXCEPTION 'RLS is disabled.';
    END IF;

    RAISE NOTICE 'PASS 02: Application RLS enabled';


    IF has_table_privilege(
        'anon',
        'public.talent_applications',
        'SELECT'
    ) THEN
        RAISE EXCEPTION 'Anonymous applicant access allowed.';
    END IF;

    RAISE NOTICE 'PASS 03: Anonymous applicant access blocked';


    IF NOT has_table_privilege(
        'authenticated',
        'public.talent_applications',
        'SELECT'
    ) THEN
        RAISE EXCEPTION 'Recruiter read privilege missing.';
    END IF;

    RAISE NOTICE 'PASS 04: Recruiter read privilege exists';


    IF has_table_privilege(
        'authenticated',
        'public.talent_applications',
        'INSERT'
    )
    OR has_table_privilege(
        'authenticated',
        'public.talent_applications',
        'UPDATE'
    )
    OR has_table_privilege(
        'authenticated',
        'public.talent_applications',
        'DELETE'
    ) THEN
        RAISE EXCEPTION 'Direct application writes allowed.';
    END IF;

    RAISE NOTICE 'PASS 05: Direct application writes blocked';


    IF has_function_privilege(
        'anon',
        'public.save_candidate_application(uuid,uuid,text,text,integer,jsonb,boolean)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Anonymous submission RPC allowed.';
    END IF;

    RAISE NOTICE 'PASS 06: Anonymous RPC access blocked';


    IF has_function_privilege(
        'authenticated',
        'public.save_candidate_application(uuid,uuid,text,text,integer,jsonb,boolean)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Direct authenticated RPC access allowed.';
    END IF;

    RAISE NOTICE 'PASS 07: Direct recruiter RPC access blocked';


    IF NOT has_function_privilege(
        'service_role',
        'public.save_candidate_application(uuid,uuid,text,text,integer,jsonb,boolean)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Backend RPC access missing.';
    END IF;

    RAISE NOTICE 'PASS 08: Trusted backend RPC access exists';
END;
$$;


SET LOCAL ROLE service_role;


DO $$
BEGIN
    BEGIN
        PERFORM public.save_candidate_application(
            gen_random_uuid(),
            gen_random_uuid(),
            'Demo Candidate',
            'candidate@example.test',
            1024,
            '[]'::jsonb,
            false
        );

        RAISE EXCEPTION 'Missing privacy acknowledgement accepted';

    EXCEPTION
        WHEN SQLSTATE 'PT422' THEN
            RAISE NOTICE 'PASS 09: Privacy acknowledgement required';
    END;


    BEGIN
        PERFORM public.save_candidate_application(
            gen_random_uuid(),
            gen_random_uuid(),
            'Demo Candidate',
            'candidate@example.test',
            5242881,
            '[]'::jsonb,
            true
        );

        RAISE EXCEPTION 'Oversized CV accepted';

    EXCEPTION
        WHEN SQLSTATE 'PT422' THEN
            RAISE NOTICE 'PASS 10: Oversized CV rejected';
    END;


    BEGIN
        PERFORM public.save_candidate_application(
            gen_random_uuid(),
            gen_random_uuid(),
            'Demo Candidate',
            'candidate@example.test',
            1024,
            '[]'::jsonb,
            true
        );

        RAISE EXCEPTION 'Unknown application token accepted';

    EXCEPTION
        WHEN SQLSTATE 'PT404' THEN
            RAISE NOTICE 'PASS 11: Unknown application token rejected';
    END;
END;
$$;


RESET ROLE;