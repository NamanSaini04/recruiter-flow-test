-- Session-aware recruiter RLS and RPC authorization.
-- Apply once, through a migration runner with a single transaction.
-- Do not execute without a transaction.
-- Derived from local rehearsal (57/57 checks reported passed).
-- Preserve original ownership policies and RPC ACLs.
-- No user data or auth.sessions modifications; no candidate RPC changes.

SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '5s';
SET LOCAL search_path = public, extensions;
DO $preflight$
BEGIN
    IF current_user <> 'postgres' OR current_database() <> 'postgres' THEN
        RAISE EXCEPTION 'Expected local postgres administrator.';
    END IF;
    IF to_regnamespace('talent_private') IS NOT NULL THEN
        RAISE EXCEPTION 'Unexpected existing talent_private schema. Stop for review.';
    END IF;
    IF NOT has_schema_privilege(current_user, 'auth', 'USAGE')
       OR NOT has_table_privilege(current_user, 'auth.sessions', 'SELECT')
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolbypassrls) THEN
        RAISE EXCEPTION 'Expected audited auth.sessions privileges unavailable.';
    END IF;
    IF (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname='public' AND p.prosecdef) <> 9 THEN
        RAISE EXCEPTION 'Public security-definer function inventory changed.';
    END IF;
    IF to_regprocedure('public.activate_requisition(uuid,uuid,integer,integer)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.activate_requisition(uuid,uuid,integer,integer)')), chr(10)||chr(13)))
          IS DISTINCT FROM 'f89653ab8e06c396ee5afc3597dd3b11' THEN
        RAISE EXCEPTION 'Audited function changed: activate_requisition. Stop for review.';
    END IF;
    IF to_regprocedure('public.approve_competency_framework(uuid,uuid,integer)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.approve_competency_framework(uuid,uuid,integer)')), chr(10)||chr(13)))
          IS DISTINCT FROM '5b352a738a30e3158c205409fce8daf2' THEN
        RAISE EXCEPTION 'Audited function changed: approve_competency_framework. Stop for review.';
    END IF;
    IF to_regprocedure('public.approve_screening_questionnaire(uuid,uuid,integer,integer)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.approve_screening_questionnaire(uuid,uuid,integer,integer)')), chr(10)||chr(13)))
          IS DISTINCT FROM 'cdff72b0ed186da13d61557e6c93172f' THEN
        RAISE EXCEPTION 'Audited function changed: approve_screening_questionnaire. Stop for review.';
    END IF;
    IF to_regprocedure('public.get_application_link(uuid,uuid)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.get_application_link(uuid,uuid)')), chr(10)||chr(13)))
          IS DISTINCT FROM '42766c7e2d509ab9508ed584e28b113c' THEN
        RAISE EXCEPTION 'Audited function changed: get_application_link. Stop for review.';
    END IF;
    IF to_regprocedure('public.get_public_requisition(uuid)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.get_public_requisition(uuid)')), chr(10)||chr(13)))
          IS DISTINCT FROM 'f9a786c523cd9c4a81baf288d6e9e5fe' THEN
        RAISE EXCEPTION 'Audited function changed: get_public_requisition. Stop for review.';
    END IF;
    IF to_regprocedure('public.issue_application_link(uuid,uuid)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.issue_application_link(uuid,uuid)')), chr(10)||chr(13)))
          IS DISTINCT FROM '8b2c0e6edb98712c65d83ed1ab013299' THEN
        RAISE EXCEPTION 'Audited function changed: issue_application_link. Stop for review.';
    END IF;
    IF to_regprocedure('public.revoke_application_link(uuid,uuid)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.revoke_application_link(uuid,uuid)')), chr(10)||chr(13)))
          IS DISTINCT FROM '565e31d4c3b4f13980530585cc6dcd8c' THEN
        RAISE EXCEPTION 'Audited function changed: revoke_application_link. Stop for review.';
    END IF;
    IF to_regprocedure('public.save_candidate_application(uuid,uuid,text,text,integer,jsonb,boolean)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.save_candidate_application(uuid,uuid,text,text,integer,jsonb,boolean)')), chr(10)||chr(13)))
          IS DISTINCT FROM 'b7d22a8f1288d7dab3703e2e3077e3eb' THEN
        RAISE EXCEPTION 'Audited function changed: save_candidate_application. Stop for review.';
    END IF;
    IF to_regprocedure('public.save_screening_questionnaire(uuid,uuid,integer,integer,jsonb)') IS NULL
       OR md5(rtrim(pg_get_functiondef(to_regprocedure('public.save_screening_questionnaire(uuid,uuid,integer,integer,jsonb)')), chr(10)||chr(13)))
          IS DISTINCT FROM 'b1914e95c0e9d638eb97c398cfa1465a' THEN
        RAISE EXCEPTION 'Audited function changed: save_screening_questionnaire. Stop for review.';
    END IF;
END;
$preflight$;

-- A private helper checks the signed request claims supplied by PostgREST.
-- No JWT parsing in untrusted client code, and no direct auth.sessions grants.
CREATE SCHEMA talent_private AUTHORIZATION postgres;
REVOKE ALL ON SCHEMA talent_private FROM PUBLIC, anon, authenticated, service_role;
GRANT USAGE ON SCHEMA talent_private TO authenticated;

CREATE FUNCTION talent_private.active_recruiter_session()
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $guard$
DECLARE
    claims jsonb;
    actor uuid;
    sid uuid;
BEGIN
    claims := auth.jwt();
    IF jsonb_typeof(claims) IS DISTINCT FROM 'object'
       OR claims->>'role' IS DISTINCT FROM 'authenticated'
       OR jsonb_typeof(claims->'sub') IS DISTINCT FROM 'string'
       OR jsonb_typeof(claims->'session_id') IS DISTINCT FROM 'string' THEN
        RETURN false;
    END IF;
    actor := (claims->>'sub')::uuid;
    sid := (claims->>'session_id')::uuid;
    IF actor IS NULL OR sid IS NULL OR auth.uid() IS DISTINCT FROM actor THEN
        RETURN false;
    END IF;
    RETURN EXISTS (
        SELECT 1 FROM auth.sessions s
        WHERE s.id = sid AND s.user_id = actor
          AND (s.not_after IS NULL OR s.not_after > statement_timestamp())
    );
EXCEPTION WHEN invalid_text_representation THEN
    RETURN false;
END;
$guard$;
REVOKE ALL ON FUNCTION talent_private.active_recruiter_session()
    FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION talent_private.active_recruiter_session()
    TO authenticated;

CREATE POLICY require_active_recruiter_session
ON public.talent_clients
AS RESTRICTIVE FOR ALL TO authenticated
USING ((SELECT talent_private.active_recruiter_session()))
WITH CHECK ((SELECT talent_private.active_recruiter_session()));

CREATE POLICY require_active_recruiter_session
ON public.talent_roles
AS RESTRICTIVE FOR ALL TO authenticated
USING ((SELECT talent_private.active_recruiter_session()))
WITH CHECK ((SELECT talent_private.active_recruiter_session()));

CREATE POLICY require_active_recruiter_session
ON public.talent_applications
AS RESTRICTIVE FOR ALL TO authenticated
USING ((SELECT talent_private.active_recruiter_session()))
WITH CHECK ((SELECT talent_private.active_recruiter_session()));

CREATE POLICY require_active_recruiter_session
ON public.talent_application_links
AS RESTRICTIVE FOR ALL TO authenticated
USING ((SELECT talent_private.active_recruiter_session()))
WITH CHECK ((SELECT talent_private.active_recruiter_session()));

CREATE OR REPLACE FUNCTION public.activate_requisition(p_client_id uuid, p_job_id uuid, p_expected_competency_revision integer, p_expected_screening_revision integer)
 RETURNS SETOF talent_roles
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE
    v_owner uuid;
    v_role public.talent_roles%ROWTYPE;
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;
    v_owner := auth.uid();

    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Authentication required.';
    END IF;

    IF p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 0
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid revision.';
    END IF;

    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
            USING MESSAGE = 'Requisition unavailable.';
    END IF;

    IF v_role.competency_revision
        IS DISTINCT FROM p_expected_competency_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Competency framework changed.';
    END IF;

    IF v_role.screening_revision
        IS DISTINCT FROM p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening questionnaire changed.';
    END IF;

    PERFORM public.require_current_screening(v_role);

    IF v_role.screening_approved_at IS NULL
        OR v_role.screening_approved_by
            IS DISTINCT FROM v_owner
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Approve the screening questionnaire first.';
    END IF;

    -- Repeated activation is idempotent.

    IF v_role.status = 'Active' THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Only draft requisitions can be activated.';
    END IF;

    UPDATE public.talent_roles AS r
    SET status = 'Active'
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$function$;

CREATE OR REPLACE FUNCTION public.approve_competency_framework(p_client_id uuid, p_job_id uuid, p_expected_revision integer)
 RETURNS SETOF talent_roles
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE
    v_owner uuid;
    v_role public.talent_roles%ROWTYPE;
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;
    v_owner := auth.uid();

    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Authentication required.';
    END IF;

    IF p_expected_revision IS NULL
       OR p_expected_revision < 0 THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid competency revision.';
    END IF;

    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = p_job_id
      AND r.client_id = p_client_id
      AND r.owner_id = v_owner
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
            USING MESSAGE = 'Requisition unavailable.';
    END IF;

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Only draft requisitions can be approved.';
    END IF;

    IF v_role.competency_revision <> p_expected_revision THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Framework changed. Review it again.';
    END IF;

    IF v_role.competency_framework IS NULL
       OR public.valid_competency_framework(
           v_role.competency_framework
       ) IS DISTINCT FROM TRUE THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'A valid competency framework is required.';
    END IF;

    IF v_role.competency_approved_at IS NOT NULL THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    UPDATE public.talent_roles AS r
    SET competency_approved_at = clock_timestamp(),
        competency_approved_by = v_owner
    WHERE r.id = p_job_id
      AND r.client_id = p_client_id
      AND r.owner_id = v_owner
      AND r.competency_revision = p_expected_revision
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$function$;

CREATE OR REPLACE FUNCTION public.approve_screening_questionnaire(p_client_id uuid, p_job_id uuid, p_expected_competency_revision integer, p_expected_screening_revision integer)
 RETURNS SETOF talent_roles
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE
    v_owner uuid;
    v_role public.talent_roles%ROWTYPE;
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;
    v_owner := auth.uid();

    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Authentication required.';
    END IF;

    IF p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 0
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid revision.';
    END IF;

    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
            USING MESSAGE = 'Requisition unavailable.';
    END IF;

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE =
                'Only draft requisitions can be edited.';
    END IF;

    IF v_role.competency_revision
        IS DISTINCT FROM p_expected_competency_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Competency framework changed.';
    END IF;

    IF v_role.screening_revision
        IS DISTINCT FROM p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening questionnaire changed.';
    END IF;

    PERFORM public.require_current_screening(v_role);

    -- Repeated approval is idempotent.

    IF v_role.screening_approved_at IS NOT NULL
        AND v_role.screening_approved_by = v_owner
    THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    UPDATE public.talent_roles AS r
    SET
        screening_approved_at = now(),
        screening_approved_by = v_owner
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$function$;

CREATE OR REPLACE FUNCTION public.get_application_link(p_client_id uuid, p_job_id uuid)
 RETURNS TABLE(token uuid, issued_at timestamp with time zone)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;

    PERFORM public.require_active_application_job(
        p_client_id,
        p_job_id
    );

    RETURN QUERY
    SELECT l.token, l.issued_at
    FROM public.talent_application_links AS l
    WHERE l.job_id = p_job_id
        AND l.revoked_at IS NULL;
END;
$function$;

CREATE OR REPLACE FUNCTION public.issue_application_link(p_client_id uuid, p_job_id uuid)
 RETURNS TABLE(token uuid, issued_at timestamp with time zone)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;

    PERFORM public.require_active_application_job(
        p_client_id,
        p_job_id
    );

    INSERT INTO public.talent_application_links AS l (
        job_id
    )
    VALUES (p_job_id)

    ON CONFLICT (job_id)
    DO UPDATE SET
        token = gen_random_uuid(),
        issued_at = clock_timestamp(),
        revoked_at = NULL

    WHERE l.revoked_at IS NOT NULL;

    RETURN QUERY
    SELECT l.token, l.issued_at
    FROM public.talent_application_links AS l
    WHERE l.job_id = p_job_id
        AND l.revoked_at IS NULL;
END;
$function$;

CREATE OR REPLACE FUNCTION public.revoke_application_link(p_client_id uuid, p_job_id uuid)
 RETURNS boolean
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;

    PERFORM public.require_active_application_job(
        p_client_id,
        p_job_id
    );

    UPDATE public.talent_application_links AS l
    SET revoked_at = clock_timestamp()
    WHERE l.job_id = p_job_id
        AND l.revoked_at IS NULL;

    RETURN TRUE;
END;
$function$;

CREATE OR REPLACE FUNCTION public.save_screening_questionnaire(p_client_id uuid, p_job_id uuid, p_expected_competency_revision integer, p_expected_screening_revision integer, p_questionnaire jsonb)
 RETURNS SETOF talent_roles
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE
    v_owner uuid;
    v_role public.talent_roles%ROWTYPE;
BEGIN
    IF NOT talent_private.active_recruiter_session() THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Recruiter session expired or invalid.';
    END IF;
    v_owner := auth.uid();

    IF v_owner IS NULL THEN
        RAISE SQLSTATE 'PT401'
            USING MESSAGE = 'Authentication required.';
    END IF;

    IF p_expected_competency_revision IS NULL
        OR p_expected_competency_revision < 0
        OR p_expected_screening_revision IS NULL
        OR p_expected_screening_revision < 0
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid revision.';
    END IF;

    SELECT r.*
    INTO v_role
    FROM public.talent_roles AS r
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE SQLSTATE 'PT404'
            USING MESSAGE = 'Requisition unavailable.';
    END IF;

    IF v_role.status <> 'Draft' THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Only draft requisitions can be edited.';
    END IF;

    IF v_role.competency_revision
        <> p_expected_competency_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Competency framework changed.';
    END IF;

    IF v_role.screening_revision
        <> p_expected_screening_revision
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening questionnaire changed.';
    END IF;

    IF v_role.competency_approved_at IS NULL
        OR v_role.competency_approved_by
            IS DISTINCT FROM v_owner
        OR public.valid_competency_framework(
            v_role.competency_framework
        ) IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Approve the competency framework first.';
    END IF;

    IF public.valid_screening_questionnaire(
        p_questionnaire
    ) IS DISTINCT FROM TRUE
    THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Invalid screening questionnaire.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            p_questionnaire->'questions'
        ) AS q(item)
        WHERE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                v_role.competency_framework->'competencies'
            ) AS c(item)
            WHERE c.item->>'name'
                = q.item->>'competency_name'
        )
    ) THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Unknown competency in questionnaire.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM jsonb_array_elements(
            v_role.competency_framework->'competencies'
        ) AS c(item)
        WHERE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(
                p_questionnaire->'questions'
            ) AS q(item)
            WHERE q.item->>'competency_name'
                = c.item->>'name'
        )
    ) THEN
        RAISE SQLSTATE 'PT422'
            USING MESSAGE = 'Every competency requires a screening question.';
    END IF;

    IF v_role.screening_questionnaire
        IS NOT DISTINCT FROM p_questionnaire

        AND v_role.screening_competency_revision
        IS NOT DISTINCT FROM p_expected_competency_revision
    THEN
        RETURN NEXT v_role;
        RETURN;
    END IF;

    IF v_role.screening_revision = 2147483647 THEN
        RAISE SQLSTATE 'PT409'
            USING MESSAGE = 'Screening revision limit reached.';
    END IF;

    UPDATE public.talent_roles AS r
    SET
        screening_questionnaire = p_questionnaire,
        screening_competency_revision =
            p_expected_competency_revision
    WHERE r.id = p_job_id
        AND r.client_id = p_client_id
        AND r.owner_id = v_owner
    RETURNING r.* INTO v_role;

    RETURN NEXT v_role;
    RETURN;
END;
$function$;


DO $preserve$
BEGIN
    IF md5(rtrim(pg_get_functiondef(to_regprocedure('public.get_public_requisition(uuid)')),chr(10)||chr(13)))
       IS DISTINCT FROM 'f9a786c523cd9c4a81baf288d6e9e5fe' THEN
        RAISE EXCEPTION 'Candidate function unexpectedly changed: get_public_requisition';
    END IF;
    IF md5(rtrim(pg_get_functiondef(to_regprocedure('public.save_candidate_application(uuid,uuid,text,text,integer,jsonb,boolean)')),chr(10)||chr(13)))
       IS DISTINCT FROM 'b7d22a8f1288d7dab3703e2e3077e3eb' THEN
        RAISE EXCEPTION 'Candidate function unexpectedly changed: save_candidate_application';
    END IF;
END;
$preserve$;
