-- Synthetic fixture only: verify HUNT and APPLY spend the same global budget.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'assessment_generation_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
UPDATE talent_private.assessment_dev_gate SET enabled=true WHERE singleton;
BEGIN;
INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at)
 SELECT gen_random_uuid(),clock_timestamp() FROM generate_series(1,9);
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',true);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',true);
SET LOCAL ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 a uuid:='00000000-0000-4000-8000-000000000005'; x uuid;
BEGIN
 x:=(public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/cross-quota-hunt/','Fictional engineer')->'candidate'->>'id')::uuid;
 IF public.reserve_hunt_assessment(c,j,x,'20000000-0000-4000-8000-000000000001','Fictional professional evidence',true,true)->>'state'<>'created' THEN
   RAISE EXCEPTION 'HUNT reservation failed'; END IF;
 BEGIN PERFORM public.reserve_recruiter_application_assessment(c,j,a,'20000000-0000-4000-8000-000000000002',1,1);
   RAISE EXCEPTION 'APPLY ignored shared HUNT quota'; EXCEPTION WHEN SQLSTATE 'PT429' THEN NULL; END;
END $$;
ROLLBACK;
BEGIN;
INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at)
 SELECT gen_random_uuid(),clock_timestamp() FROM generate_series(1,9);
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',true);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',true);
SET LOCAL ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 a uuid:='00000000-0000-4000-8000-000000000005'; x uuid;
BEGIN
 x:=(public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/cross-quota-apply/','Fictional engineer')->'candidate'->>'id')::uuid;
 IF public.reserve_recruiter_application_assessment(c,j,a,'20000000-0000-4000-8000-000000000003',1,1)->>'state'<>'created' THEN
   RAISE EXCEPTION 'APPLY reservation failed'; END IF;
 BEGIN PERFORM public.reserve_hunt_assessment(c,j,x,'20000000-0000-4000-8000-000000000004','Fictional professional evidence',true,true);
   RAISE EXCEPTION 'HUNT ignored shared APPLY quota'; EXCEPTION WHEN SQLSTATE 'PT429' THEN NULL; END;
END $$;
ROLLBACK;
SELECT 'Shared HUNT and APPLY global assessment quota checks passed' AS result;
