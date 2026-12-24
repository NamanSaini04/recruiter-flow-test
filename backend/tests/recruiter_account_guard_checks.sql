-- Synthetic Auth and fictional identities only; executed in an isolated DB.
INSERT INTO auth.users(id, email_confirmed_at) VALUES
 ('10000000-0000-4000-8000-000000000001', NULL),
 ('10000000-0000-4000-8000-000000000002', now());
INSERT INTO auth.sessions(id,user_id,not_after) VALUES
 ('20000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000001',NULL),
 ('20000000-0000-4000-8000-000000000002','10000000-0000-4000-8000-000000000002',NULL),
 ('20000000-0000-4000-8000-000000000003','10000000-0000-4000-8000-000000000001',now()-interval '1 minute');
INSERT INTO public.talent_clients(id,owner_id) VALUES
 ('30000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000001'),
 ('30000000-0000-4000-8000-000000000002','10000000-0000-4000-8000-000000000002');

DO $$ BEGIN
 IF has_table_privilege('authenticated','auth.users','SELECT')
 OR has_table_privilege('authenticated','auth.sessions','SELECT')
 OR has_function_privilege('anon','talent_private.active_recruiter_session()','EXECUTE')
 OR has_function_privilege('service_role','talent_private.active_recruiter_session()','EXECUTE')
 OR NOT has_function_privilege('authenticated','talent_private.active_recruiter_session()','EXECUTE') THEN
  RAISE EXCEPTION 'Unexpected Auth or session-helper privileges.';
 END IF;
 IF NOT (SELECT prosecdef AND provolatile='s' FROM pg_proc
          WHERE oid='talent_private.active_recruiter_session()'::regprocedure) THEN
  RAISE EXCEPTION 'Session helper changed execution or volatility.';
 END IF;
END $$;

SET test.claims='{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000001"}';
SET ROLE authenticated;
-- Preserve the legacy behavior for an unconfirmed but otherwise valid owner.
DO $$ BEGIN
 IF talent_private.active_recruiter_session() IS DISTINCT FROM true
 OR (SELECT count(*) FROM public.talent_clients)<>1
 OR public.test_legacy_actor() <> '10000000-0000-4000-8000-000000000001'::uuid THEN
  RAISE EXCEPTION 'Valid legacy owner was denied.'; END IF;
END $$;
-- The shared RLS helper must remain usable in read-only transactions.
BEGIN READ ONLY;
SELECT public.assert_visible_clients(1);
COMMIT;

RESET ROLE;
UPDATE auth.users SET banned_until=now()+interval '1 hour' WHERE id='10000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
SELECT public.assert_denied();
RESET ROLE;
UPDATE auth.users SET banned_until=now()-interval '1 hour' WHERE id='10000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
SELECT public.assert_visible_clients(1);
RESET ROLE;
UPDATE auth.users SET deleted_at=now(),banned_until=NULL WHERE id='10000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
SELECT public.assert_denied();
RESET ROLE;
UPDATE auth.users SET deleted_at=NULL WHERE id='10000000-0000-4000-8000-000000000001';

-- Expired, revoked, mismatched and malformed sessions remain denied.
SET ROLE authenticated;
SET test.claims='{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000003"}';
SELECT public.assert_denied();
SET test.claims='{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000002"}';
SELECT public.assert_denied();
SET test.claims='{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"not-a-uuid"}';
SELECT public.assert_denied();
SET test.claims='{"sub":"10000000-0000-4000-8000-000000000001","role":"anon","session_id":"20000000-0000-4000-8000-000000000001"}';
SELECT public.assert_denied();
SET test.claims='{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000001"}';
RESET ROLE;
DELETE FROM auth.sessions WHERE id='20000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
SELECT public.assert_denied();
RESET ROLE;
INSERT INTO auth.sessions(id,user_id) VALUES ('20000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000001');
