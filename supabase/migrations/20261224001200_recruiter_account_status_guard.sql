-- Harden the existing recruiter-session guard without changing ownership,
-- account-confirmation policy, or the roles authorized by legacy paths.
-- This remains a STABLE, read-only check so it is safe in RLS policies and
-- read-only transactions. It observes the statement's MVCC snapshot: an
-- in-flight statement or an older repeatable-read transaction is not revoked
-- atomically by a concurrent account change.
CREATE OR REPLACE FUNCTION talent_private.active_recruiter_session()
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
        SELECT 1
        FROM auth.sessions s
        JOIN auth.users u ON u.id = s.user_id
        WHERE s.id = sid AND s.user_id = actor
          AND (s.not_after IS NULL OR s.not_after > statement_timestamp())
          AND u.deleted_at IS NULL
          AND (u.banned_until IS NULL OR u.banned_until <= statement_timestamp())
    );
EXCEPTION WHEN invalid_text_representation THEN
    RETURN false;
END;
$guard$;
