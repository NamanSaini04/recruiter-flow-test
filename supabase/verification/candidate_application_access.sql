-- Run ONLY against the local Supabase test database.
-- The synthetic application must already have been submitted.
BEGIN;

DO $$
DECLARE
    v_application uuid;
    v_owner uuid;
    v_path text;
    v_count integer;
BEGIN
    SELECT count(*) INTO v_count
    FROM public.talent_applications
    WHERE candidate_email = 'feature15.demo@example.com';

    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Expected one synthetic application, found %', v_count;
    END IF;

    SELECT a.id, r.owner_id, a.cv_object_path
    INTO v_application, v_owner, v_path
    FROM public.talent_applications a
    JOIN public.talent_roles r ON r.id = a.job_id
    WHERE a.candidate_email = 'feature15.demo@example.com';

    IF NOT EXISTS (
        SELECT 1 FROM storage.objects
        WHERE bucket_id = 'talent-candidate-cvs'
          AND name = v_path
    ) THEN
        RAISE EXCEPTION 'Synthetic CV storage metadata missing';
    END IF;

    IF EXISTS (
        SELECT 1 FROM storage.objects o
        WHERE o.bucket_id = 'talent-candidate-cvs'
          AND NOT EXISTS (
            SELECT 1 FROM public.talent_applications a
            WHERE a.cv_object_path = o.name
          )
    ) THEN
        RAISE EXCEPTION 'Unreferenced CV object found; investigate before cleanup';
    END IF;

    PERFORM set_config('verification.application', v_application::text, true);
    PERFORM set_config('verification.application_owner', v_owner::text, true);
    PERFORM set_config('verification.application_cv', v_path, true);
    PERFORM set_config('verification.unrelated_recruiter', gen_random_uuid()::text, true);
    RAISE NOTICE 'PASS 01: One synthetic application and no unreferenced CVs';
END
$$;

-- Use a real synthetic unrelated user (not merely an arbitrary JWT subject)
-- so the negative ownership test cannot pass just because its session is absent.
INSERT INTO auth.users (id, email)
VALUES (
    current_setting('verification.unrelated_recruiter')::uuid,
    current_setting('verification.unrelated_recruiter') || '@example.invalid'
);

-- Transaction-local synthetic sessions for the verification identities.
-- No credentials or JWTs are generated; the surrounding transaction rolls back.
SELECT set_config('verification.owner_session', gen_random_uuid()::text, true);
SELECT set_config('verification.other_session', gen_random_uuid()::text, true);

INSERT INTO auth.sessions (id, user_id, created_at, updated_at, not_after)
VALUES (
    current_setting('verification.owner_session')::uuid,
    current_setting('verification.application_owner')::uuid,
    statement_timestamp(), statement_timestamp(), statement_timestamp() + interval '10 minutes'
), (
    current_setting('verification.other_session')::uuid,
    current_setting('verification.unrelated_recruiter')::uuid,
    statement_timestamp(), statement_timestamp(), statement_timestamp() + interval '10 minutes'
);

SET LOCAL ROLE authenticated;

SELECT set_config(
    'request.jwt.claim.sub',
    current_setting('verification.application_owner'),
    true
);

SELECT set_config(
    'request.jwt.claims',
    jsonb_build_object(
        'sub', current_setting('verification.application_owner'),
        'role', 'authenticated',
        'session_id', current_setting('verification.owner_session')
    )::text,
    true
);

DO $$
BEGIN
    IF auth.uid() <> current_setting('verification.application_owner')::uuid
       OR auth.uid() IS NULL
       OR NOT talent_private.active_recruiter_session() THEN
        RAISE EXCEPTION 'Owner identity simulation failed';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.talent_applications
        WHERE id = current_setting('verification.application')::uuid
    ) THEN
        RAISE EXCEPTION 'Owner cannot read their application';
    END IF;
    RAISE NOTICE 'PASS 02: Owner can read application through RLS';

    BEGIN
        IF EXISTS (
            SELECT 1 FROM storage.objects
            WHERE bucket_id = 'talent-candidate-cvs'
              AND name = current_setting('verification.application_cv')
        ) THEN
            RAISE EXCEPTION 'Direct CV storage access unexpectedly allowed';
        END IF;
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;
    RAISE NOTICE 'PASS 03: Direct storage metadata access blocked for recruiter';
END
$$;

SELECT set_config(
    'request.jwt.claim.sub',
    current_setting('verification.unrelated_recruiter'),
    true
);

SELECT set_config(
    'request.jwt.claims',
    jsonb_build_object(
        'sub', current_setting('verification.unrelated_recruiter'),
        'role', 'authenticated',
        'session_id', current_setting('verification.other_session')
    )::text,
    true
);

DO $$
BEGIN
    IF auth.uid() <> current_setting('verification.unrelated_recruiter')::uuid
       OR auth.uid() IS NULL
       OR NOT talent_private.active_recruiter_session() THEN
        RAISE EXCEPTION 'Unrelated recruiter identity simulation failed';
    END IF;

    IF EXISTS (
        SELECT 1 FROM public.talent_applications
        WHERE id = current_setting('verification.application')::uuid
    ) THEN
        RAISE EXCEPTION 'Unrelated recruiter can read private application';
    END IF;
    RAISE NOTICE 'PASS 04: Unrelated recruiter blocked by RLS';

    BEGIN
        IF EXISTS (
            SELECT 1 FROM storage.objects
            WHERE bucket_id = 'talent-candidate-cvs'
              AND name = current_setting('verification.application_cv')
        ) THEN
            RAISE EXCEPTION 'Unrelated recruiter can read CV storage metadata';
        END IF;
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;
    RAISE NOTICE 'PASS 05: Unrelated recruiter blocked from storage metadata';
END
$$;

RESET ROLE;
SET LOCAL ROLE anon;

SELECT set_config('request.jwt.claim.sub', '', true);
SELECT set_config('request.jwt.claims', '{}', true);

DO $$
BEGIN
    BEGIN
        IF EXISTS (
            SELECT 1 FROM public.talent_applications
            WHERE id = current_setting('verification.application')::uuid
        ) THEN
            RAISE EXCEPTION 'Anonymous user can read private application';
        END IF;
    EXCEPTION
        WHEN insufficient_privilege THEN NULL;
    END;
    RAISE NOTICE 'PASS 06: Anonymous applicant data access denied';
END
$$;

RESET ROLE;
ROLLBACK;
