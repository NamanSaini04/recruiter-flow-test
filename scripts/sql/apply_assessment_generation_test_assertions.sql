-- Synthetic authorization, reservation and score checks on the disposable DB.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'assessment_generation_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
DO $$ BEGIN
 IF has_table_privilege('authenticated','talent_private.apply_assessment_requests','SELECT,INSERT,UPDATE,DELETE')
    OR has_table_privilege('authenticated','talent_private.assessment_dev_gate','SELECT,INSERT,UPDATE,DELETE')
    OR has_function_privilege('authenticated','public.check_recruiter_assessment_service()','EXECUTE')
    OR has_function_privilege('anon','public.check_recruiter_assessment_service()','EXECUTE')
    OR NOT has_function_privilege('service_role','public.check_recruiter_assessment_service()','EXECUTE')
    OR has_function_privilege('authenticated','public.finalize_recruiter_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean)','EXECUTE')
    OR has_function_privilege('anon','public.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer)','EXECUTE')
    OR NOT has_function_privilege('service_role','public.finalize_recruiter_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean)','EXECUTE')
 THEN RAISE EXCEPTION 'Invalid assessment grants'; END IF;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
UPDATE talent_private.assessment_dev_gate SET enabled=false WHERE singleton;
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.check_recruiter_assessment_service();
   RAISE EXCEPTION 'Authenticated service check allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN PERFORM public.reserve_recruiter_application_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000010',1,1);
   RAISE EXCEPTION 'Disabled feature allowed reservation'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.list_recruiter_application_assessments('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005',0);
   RAISE EXCEPTION 'Disabled feature allowed history'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.get_recruiter_application_assessment_version(NULL,NULL,NULL,NULL);
   RAISE EXCEPTION 'Disabled feature allowed version read'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.check_recruiter_assessment_service();
   RAISE EXCEPTION 'Disabled feature allowed service check'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.finalize_recruiter_application_assessment(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
   RAISE EXCEPTION 'Disabled feature allowed finalize'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.fail_recruiter_application_assessment(NULL,NULL,NULL);
   RAISE EXCEPTION 'Disabled feature allowed failure release'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
END $$;
RESET ROLE;
UPDATE talent_private.assessment_dev_gate SET enabled=true WHERE singleton;
SET ROLE service_role;
DO $$ BEGIN IF public.check_recruiter_assessment_service() IS DISTINCT FROM true THEN RAISE EXCEPTION 'Service check failed'; END IF; END $$;
RESET ROLE;
SET ROLE anon;
DO $$ BEGIN
 BEGIN PERFORM public.check_recruiter_assessment_service();
   RAISE EXCEPTION 'Anonymous service check allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 a uuid:='00000000-0000-4000-8000-000000000005'; r uuid:='00000000-0000-4000-8000-000000000010'; v jsonb;
BEGIN
 v:=public.reserve_recruiter_application_assessment(c,j,a,r,1,1);
 IF v->>'state'<>'created' THEN RAISE EXCEPTION 'Reservation not created'; END IF;
 v:=public.reserve_recruiter_application_assessment(c,j,a,r,1,1);
 IF v->>'state'<>'pending' THEN RAISE EXCEPTION 'Duplicate request redispatched'; END IF;
 BEGIN PERFORM public.reserve_recruiter_application_assessment(c,j,a,'00000000-0000-4000-8000-000000000011',1,1);
   RAISE EXCEPTION 'Concurrent reservation allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM public.reserve_recruiter_application_assessment(c,j,a,r,2,1);
   RAISE EXCEPTION 'Stale framework accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM * FROM public.talent_application_assessments;
   RAISE EXCEPTION 'Direct assessment read allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
DO $$ BEGIN
 BEGIN PERFORM public.reserve_recruiter_application_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000010',1,1);
   RAISE EXCEPTION 'Cross-owner reservation allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000099',false);
DO $$ BEGIN
 BEGIN PERFORM public.reserve_recruiter_application_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000010',1,1);
   RAISE EXCEPTION 'Revoked session allowed'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
-- Elapsed time alone must not permit overlapping provider work.
UPDATE talent_private.apply_assessment_requests SET created_at=clock_timestamp()-interval '6 minutes'
 WHERE request_id='00000000-0000-4000-8000-000000000010';
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$ BEGIN
 IF public.reserve_recruiter_application_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000010',1,1)->>'state'<>'pending' THEN
  RAISE EXCEPTION 'Old pending request unexpectedly released'; END IF;
 BEGIN PERFORM public.reserve_recruiter_application_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000011',1,1);
  RAISE EXCEPTION 'Old pending request permitted overlap'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$
DECLARE result jsonb:='{"competencies":[{"competency_name":"Python","score":80,"evidence":[{"source":"cv","question_id":null,"quote":"Fictional project"}],"rationale":"Fictional rationale","missing_evidence":[]}]}';
 saved public.talent_application_assessments%ROWTYPE;
BEGIN
 BEGIN PERFORM public.fail_recruiter_application_assessment('00000000-0000-4000-8000-000000000010','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000099');
  RAISE EXCEPTION 'Revoked session released a reservation'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
 SELECT * INTO STRICT saved FROM public.finalize_recruiter_application_assessment(
  '00000000-0000-4000-8000-000000000010','00000000-0000-4000-8000-000000000004',
  '00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005',
  '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',1,1,'fictional-model','v1',result,true);
 IF saved.overall_score<>80 OR saved.coverage<>100 THEN RAISE EXCEPTION 'Incorrect persisted score'; END IF;
 PERFORM * FROM public.finalize_recruiter_application_assessment(
  '00000000-0000-4000-8000-000000000010','00000000-0000-4000-8000-000000000004',
  '00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005',
  '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',1,1,'fictional-model','v1',result,true);
 BEGIN
  PERFORM * FROM public.finalize_recruiter_application_assessment(
   '00000000-0000-4000-8000-000000000010','00000000-0000-4000-8000-000000000004',
   '00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005',
   '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',1,1,'different-model','v1',result,true);
  RAISE EXCEPTION 'Conflicting finalization accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 a uuid:='00000000-0000-4000-8000-000000000005'; r uuid:='00000000-0000-4000-8000-000000000010'; v jsonb;
BEGIN
 v:=public.reserve_recruiter_application_assessment(c,j,a,r,1,1);
 IF v->>'state'<>'complete' OR (v->>'assessment_id')::uuid<>r THEN RAISE EXCEPTION 'Completed retry failed'; END IF;
 v:=public.list_recruiter_application_assessments(c,j,a,0);
 IF jsonb_array_length(v->'assessments')<>1 THEN RAISE EXCEPTION 'History unavailable'; END IF;
 IF NOT EXISTS(SELECT 1 FROM public.get_recruiter_application_assessment_version(c,j,a,r) x WHERE x.assessment_id=r AND x.overall_score=80) THEN
  RAISE EXCEPTION 'Historical version unavailable'; END IF;
 v:=public.reserve_recruiter_application_assessment(c,j,a,'00000000-0000-4000-8000-000000000011',1,1);
 IF v->>'state'<>'created' THEN RAISE EXCEPTION 'Next version not reserved'; END IF;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$ BEGIN
 IF NOT public.fail_recruiter_application_assessment('00000000-0000-4000-8000-000000000011','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001') THEN
  RAISE EXCEPTION 'Failure not recorded'; END IF;
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003'; a uuid:='00000000-0000-4000-8000-000000000005'; v jsonb;
BEGIN
 v:=public.reserve_recruiter_application_assessment(c,j,a,'00000000-0000-4000-8000-000000000011',1,1);
 IF v->>'state'<>'failed' THEN RAISE EXCEPTION 'Failed key redispatched'; END IF;
 v:=public.reserve_recruiter_application_assessment(c,j,a,'00000000-0000-4000-8000-000000000012',1,1);
 IF v->>'state'<>'created' THEN RAISE EXCEPTION 'Retry key not reserved'; END IF;
END $$;
RESET ROLE;
SET ROLE service_role;
SELECT public.fail_recruiter_application_assessment('00000000-0000-4000-8000-000000000012','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001');
RESET ROLE;
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.reserve_recruiter_application_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000013',1,1);
 RAISE EXCEPTION 'Shared quota not enforced'; EXCEPTION WHEN SQLSTATE 'PT429' THEN NULL; END;
END $$;
RESET ROLE;
SELECT 'APPLY isolated assessment authorization, idempotency, persistence and quota checks passed' AS result;
