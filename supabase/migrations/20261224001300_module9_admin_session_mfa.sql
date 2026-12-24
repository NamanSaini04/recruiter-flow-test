-- Strengthen the existing isolated Module 9 Admin guard only. This does not
-- enforce MFA on legacy APIs, service-role RPCs or Storage. The role and
-- stage-settings gates remain off by default; never enable them remotely.
--
-- This assumes the local Auth schema has sessions.aal and factor_id with
-- GoTrue v2.199.0 semantics. A full local Auth integration test is still
-- required. An incompatible/missing schema makes the gated guard fail closed
-- without blocking unrelated migrations.
-- The JWT does not identify the factor. An old AAL2 token may be usable again
-- if its same live session is re-elevated with another verified factor. This
-- guard does not establish token-to-factor binding or universal Admin MFA.
CREATE OR REPLACE FUNCTION talent_private.m9_lock_admin() RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; session_id uuid; factor_id uuid;
BEGIN
 -- Check exact source column/enum types before querying optional fields. The
 -- schema check runs only when this already-gated development guard is used;
 -- it does not establish which Auth binary/version supplies the schema.
 IF NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=to_regclass('auth.sessions')
  AND a.attname='factor_id' AND a.atttypid='uuid'::regtype AND NOT a.attisdropped)
 OR NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=to_regclass('auth.sessions')
  AND a.attname='aal' AND a.atttypid=to_regtype('auth.aal_level') AND NOT a.attisdropped)
 OR NOT EXISTS (SELECT 1 FROM pg_enum e WHERE e.enumtypid=to_regtype('auth.aal_level') AND e.enumlabel='aal2')
 OR NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=to_regclass('auth.mfa_factors')
  AND a.attname='id' AND a.atttypid='uuid'::regtype AND NOT a.attisdropped)
 OR NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=to_regclass('auth.mfa_factors')
  AND a.attname='user_id' AND a.atttypid='uuid'::regtype AND NOT a.attisdropped)
 OR NOT EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=to_regclass('auth.mfa_factors')
  AND a.attname='status' AND a.atttypid=to_regtype('auth.factor_status') AND NOT a.attisdropped)
 OR NOT EXISTS (SELECT 1 FROM pg_enum e WHERE e.enumtypid=to_regtype('auth.factor_status') AND e.enumlabel='verified') THEN
  RAISE SQLSTATE 'PT503' USING MESSAGE='Administrator verification unavailable.';
 END IF;
 -- Existing actor helper holds the session and account locks to transaction
 -- end; use the same lock ordering before Admin and factor membership checks.
 actor:=talent_private.m9_lock_actor();
 IF auth.jwt()->>'aal' IS DISTINCT FROM 'aal2' THEN
  RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator verification required.'; END IF;
 PERFORM 1 FROM talent_private.m9_admins a WHERE a.user_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator access unavailable.'; END IF;
 session_id:=(auth.jwt()->>'session_id')::uuid;
 SELECT s.factor_id INTO factor_id FROM auth.sessions s
  WHERE s.id=session_id AND s.user_id=actor AND s.aal::text='aal2'
   AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND OR factor_id IS NULL THEN
  RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator verification required.'; END IF;
 PERFORM 1 FROM auth.mfa_factors f WHERE f.id=factor_id AND f.user_id=actor AND f.status='verified' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT403' USING MESSAGE='Administrator verification required.'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_lock_admin() FROM PUBLIC,anon,authenticated,service_role;
