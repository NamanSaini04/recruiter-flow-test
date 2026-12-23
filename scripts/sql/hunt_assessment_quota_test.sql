-- Synthetic rolling budget and durable-pending checks; requires hunt_assessment_test_assertions.sql.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'candidate_review_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
DELETE FROM talent_private.assessment_generation_quota;
INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at)
 SELECT gen_random_uuid(),clock_timestamp() FROM generate_series(1,10);
SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
DO $$
DECLARE x uuid := (public.list_hunt_candidates('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',0)->'candidates'->0->>'id')::uuid;
BEGIN
 PERFORM set_config('test.hunt_quota_candidate',x::text,false);
 BEGIN PERFORM public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,gen_random_uuid(),'Fictional evidence',true,true); RAISE EXCEPTION 'global quota not enforced'; EXCEPTION WHEN SQLSTATE 'PT429' THEN NULL; END;
END $$;
RESET ROLE;
DELETE FROM talent_private.assessment_generation_quota;
SET ROLE authenticated;
DO $$ DECLARE x uuid:=current_setting('test.hunt_quota_candidate')::uuid;
BEGIN
 IF public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,'10000000-0000-4000-8000-000000000003','Fictional evidence',true,true)->>'state'<>'created' THEN RAISE EXCEPTION 'reservation failed'; END IF;
END $$;
RESET ROLE;
UPDATE public.talent_hunt_assessment_requests SET created_at=clock_timestamp()-interval '1 day' WHERE id='10000000-0000-4000-8000-000000000003';
SET ROLE authenticated;
DO $$ DECLARE x uuid:=current_setting('test.hunt_quota_candidate')::uuid;
BEGIN
 IF public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,'10000000-0000-4000-8000-000000000003','Fictional evidence',true,true)->>'state'<>'pending' THEN RAISE EXCEPTION 'old pending id reused'; END IF;
 BEGIN PERFORM public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,gen_random_uuid(),'New evidence',true,true); RAISE EXCEPTION 'old pending candidate unblocked'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$ BEGIN
 IF public.fail_hunt_assessment('10000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001') IS NOT TRUE THEN RAISE EXCEPTION 'confirmed failure release did not work'; END IF;
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$ DECLARE x uuid:=current_setting('test.hunt_quota_candidate')::uuid;
BEGIN
 IF public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,'10000000-0000-4000-8000-000000000003','Fictional evidence',true,true)->>'state'<>'failed' THEN RAISE EXCEPTION 'failed id reused'; END IF;
END $$;
RESET ROLE;
DELETE FROM talent_private.assessment_generation_quota;
INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at)
 SELECT '00000000-0000-4000-8000-000000000002',clock_timestamp() FROM generate_series(1,3);
SET ROLE authenticated;
DO $$ DECLARE x uuid:=current_setting('test.hunt_quota_candidate')::uuid;
BEGIN
 BEGIN PERFORM public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,gen_random_uuid(),'Fictional evidence',true,true); RAISE EXCEPTION 'actor quota not enforced'; EXCEPTION WHEN SQLSTATE 'PT429' THEN NULL; END;
END $$;
RESET ROLE;
UPDATE talent_private.assessment_generation_quota SET reserved_at=clock_timestamp()-interval '61 seconds';
SET ROLE authenticated;
DO $$ DECLARE x uuid:=current_setting('test.hunt_quota_candidate')::uuid;
BEGIN
 IF public.reserve_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',x,'10000000-0000-4000-8000-000000000004','Fresh fictional evidence',true,true)->>'state'<>'created' THEN RAISE EXCEPTION 'expired quota not pruned'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN IF (SELECT count(*) FROM talent_private.assessment_generation_quota)<>1 THEN RAISE EXCEPTION 'quota pruning failed'; END IF; END $$;
SELECT 'PASS HUNT assessment quota and durable pending behavior' AS result;
-- Age alone does not prevent a legitimate in-flight generation from finalizing.
BEGIN;
UPDATE public.talent_hunt_assessment_requests SET created_at=clock_timestamp()-interval '1 day' WHERE id='10000000-0000-4000-8000-000000000004';
SET LOCAL ROLE service_role;
DO $$ DECLARE result jsonb:='{"competencies":[{"competency_name":"Python","score":null,"evidence":[],"rationale":"Unavailable","missing_evidence":["Python"]},{"competency_name":"SQL","score":null,"evidence":[],"rationale":"Unavailable","missing_evidence":["SQL"]}]}'::jsonb;
BEGIN
 IF (public.finalize_hunt_assessment('10000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','fixture','v1',result)->>'version')::integer<>3 THEN RAISE EXCEPTION 'old pending request could not finalize'; END IF;
END $$;
ROLLBACK;
-- A pending request cannot finalize after its context changes or session is revoked.
BEGIN;
UPDATE public.talent_roles SET competency_revision=competency_revision+1 WHERE id='00000000-0000-4000-8000-000000000003';
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.finalize_hunt_assessment('10000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','fixture','v1','{}'); RAISE EXCEPTION 'changed framework accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
BEGIN;
DELETE FROM auth.sessions WHERE id='00000000-0000-4000-8000-000000000001';
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.finalize_hunt_assessment('10000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','fixture','v1','{}'); RAISE EXCEPTION 'revoked session finalized'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
 BEGIN PERFORM public.fail_hunt_assessment('10000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001'); RAISE EXCEPTION 'revoked session modified reservation'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
ROLLBACK;
SELECT 'PASS HUNT stale framework and revoked finalize session' AS result;
