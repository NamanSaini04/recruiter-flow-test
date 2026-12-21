-- Requires screening_approval_and_activation.sql
-- to have run in the same transaction.

SELECT set_config(
    'verification.draft',
    gen_random_uuid()::text,
    true
);

INSERT INTO public.talent_roles (
    id, client_id, owner_id, title, location
)
VALUES (
    current_setting('verification.draft')::uuid,
    current_setting('verification.client')::uuid,
    current_setting('verification.owner')::uuid,
    'Draft test requisition',
    'Dubai'
);

SET LOCAL ROLE authenticated;

SELECT set_config(
    'request.jwt.claim.sub',
    current_setting('verification.owner'),
    true
);
SELECT set_config(
    'request.jwt.claims',
    jsonb_build_object('sub', current_setting('verification.owner'), 'role', 'authenticated',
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

    v_draft uuid :=
        current_setting('verification.draft')::uuid;

    v_token uuid;
    v_repeat uuid;

BEGIN

    -- 01: No link exists initially.

    IF EXISTS (
        SELECT 1
        FROM public.get_application_link(
            v_client, v_job
        )
    ) THEN
        RAISE EXCEPTION 'Unexpected existing link';
    END IF;

    RAISE NOTICE 'PASS LINK 01: No initial application link';


    -- 02: Draft requisitions cannot receive links.

    BEGIN
        PERFORM *
        FROM public.issue_application_link(
            v_client, v_draft
        );

        RAISE EXCEPTION 'Unexpected draft application link';

    EXCEPTION WHEN SQLSTATE 'PT409' THEN
        RAISE NOTICE 'PASS LINK 02: Draft link rejected';
    END;


    -- 03: Other accounts cannot manage the link.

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

    BEGIN
        PERFORM *
        FROM public.issue_application_link(
            v_client, v_job
        );

        RAISE EXCEPTION 'Unexpected cross-account link';

    EXCEPTION WHEN SQLSTATE 'PT404' THEN
        RAISE NOTICE 'PASS LINK 03: Cross-account access rejected';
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


    -- 04: Issue a link.

    SELECT l.token
    INTO v_token
    FROM public.issue_application_link(
        v_client, v_job
    ) AS l;

    IF v_token IS NULL THEN
        RAISE EXCEPTION 'Link token missing';
    END IF;

    RAISE NOTICE 'PASS LINK 04: Application link issued';


    -- 05: Repeated issuance is idempotent.

    SELECT l.token
    INTO v_repeat
    FROM public.issue_application_link(
        v_client, v_job
    ) AS l;

    IF v_repeat IS DISTINCT FROM v_token THEN
        RAISE EXCEPTION 'Link unexpectedly changed';
    END IF;

    PERFORM set_config(
        'verification.link_token',
        v_token::text,
        true
    );

    RAISE NOTICE 'PASS LINK 05: Link issuance is idempotent';


    -- 06: Direct table access rejected.

    BEGIN
        PERFORM *
        FROM public.talent_application_links;

        RAISE EXCEPTION 'Unexpected direct table access';

    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS LINK 06: Direct table access rejected';
    END;

END;
$$;


-- Verify anonymous candidate access.

RESET ROLE;
SET LOCAL ROLE anon;

SELECT set_config('request.jwt.claim.sub', '', true);
SELECT set_config('request.jwt.claims', '{}', true);

DO $$
DECLARE
    v_public jsonb;

    v_token uuid :=
        current_setting('verification.link_token')::uuid;

BEGIN

    -- 07: Public response excludes private fields.

    SELECT to_jsonb(r)
    INTO v_public
    FROM public.get_public_requisition(v_token) AS r;

    IF v_public IS NULL
        OR v_public->>'title' IS DISTINCT FROM 'Data Analyst'
        OR jsonb_array_length(v_public->'questions')
            IS DISTINCT FROM 2
        OR v_public ?| ARRAY[
            'owner_id',
            'client_id',
            'hiring_manager_notes',
            'hiring_manager_email',
            'competency_framework',
            'screening_questionnaire'
        ]
    THEN
        RAISE EXCEPTION 'Invalid public requisition response';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            v_public->'questions'
        ) AS q(item)
        WHERE q.item ?| ARRAY[
            'evaluation_guidance',
            'competency_name'
        ]
        OR NOT (q.item ? 'question_id')
        OR NOT (q.item ? 'question')
    ) THEN
        RAISE EXCEPTION 'Private question metadata exposed';
    END IF;

    RAISE NOTICE 'PASS LINK 07: Public response is limited';


    -- 08: Unknown tokens return no records.

    IF EXISTS (
        SELECT 1
        FROM public.get_public_requisition(
            gen_random_uuid()
        )
    ) THEN
        RAISE EXCEPTION 'Unexpected unknown token response';
    END IF;

    RAISE NOTICE 'PASS LINK 08: Unknown token rejected';


    -- 09: Anonymous users cannot issue links.

    BEGIN
        PERFORM *
        FROM public.issue_application_link(
            current_setting('verification.client')::uuid,
            current_setting('verification.job')::uuid
        );

        RAISE EXCEPTION 'Unexpected anonymous link creation';

    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS LINK 09: Anonymous management rejected';
    END;

END;
$$;


-- Verify revocation and regeneration.

RESET ROLE;
SET LOCAL ROLE authenticated;

SELECT set_config(
    'request.jwt.claim.sub',
    current_setting('verification.owner'),
    true
);
SELECT set_config(
    'request.jwt.claims',
    jsonb_build_object('sub', current_setting('verification.owner'), 'role', 'authenticated',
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

DO $$
DECLARE
    v_client uuid :=
        current_setting('verification.client')::uuid;

    v_job uuid :=
        current_setting('verification.job')::uuid;

    v_old_token uuid :=
        current_setting('verification.link_token')::uuid;

    v_new_token uuid;

BEGIN

    -- 10: Revoke the existing link.

    PERFORM public.revoke_application_link(
        v_client, v_job
    );

    PERFORM public.revoke_application_link(
        v_client, v_job
    );

    IF EXISTS (
        SELECT 1
        FROM public.get_application_link(
            v_client, v_job
        )
    ) THEN
        RAISE EXCEPTION 'Revoked link remains available';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.get_public_requisition(v_old_token)
    ) THEN
        RAISE EXCEPTION 'Revoked token still works';
    END IF;

    RAISE NOTICE 'PASS LINK 10: Revocation successful';


    -- 11: Reissuing generates a different token.

    SELECT l.token
    INTO v_new_token
    FROM public.issue_application_link(
        v_client, v_job
    ) AS l;

    IF v_new_token IS NULL
        OR v_new_token = v_old_token
    THEN
        RAISE EXCEPTION 'Application token was not rotated';
    END IF;

    PERFORM set_config(
        'verification.new_link_token',
        v_new_token::text,
        true
    );

    RAISE NOTICE 'PASS LINK 11: New token issued';

END;
$$;


RESET ROLE;
SET LOCAL ROLE anon;

SELECT set_config('request.jwt.claim.sub', '', true);
SELECT set_config('request.jwt.claims', '{}', true);

DO $$
BEGIN

    -- 12: Only the replacement token works.

    IF EXISTS (
        SELECT 1
        FROM public.get_public_requisition(
            current_setting('verification.link_token')::uuid
        )
    ) OR NOT EXISTS (
        SELECT 1
        FROM public.get_public_requisition(
            current_setting('verification.new_link_token')::uuid
        )
    ) THEN
        RAISE EXCEPTION 'Link replacement failed';
    END IF;

    RAISE NOTICE 'PASS LINK 12: Only replacement token works';

END;
$$;

RESET ROLE;
