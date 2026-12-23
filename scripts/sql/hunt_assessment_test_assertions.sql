-- Synthetic test only, after hunt_assessment_test_setup and migration.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'candidate_review_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
DO $$ BEGIN
 IF has_table_privilege('authenticated','public.talent_hunt_assessments','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('service_role','public.talent_hunt_assessments','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','public.talent_hunt_assessment_requests','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','public.talent_hunt_assessment_overrides','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','talent_private.assessment_generation_quota','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','talent_private.assessment_dev_gate','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('service_role','talent_private.assessment_dev_gate','SELECT,INSERT,UPDATE,DELETE')
 OR has_function_privilege('authenticated','talent_private.require_assessment_dev_enabled()','EXECUTE')
 OR has_function_privilege('service_role','talent_private.require_assessment_dev_enabled()','EXECUTE')
 OR has_function_privilege('authenticated','public.finalize_hunt_assessment(uuid,uuid,uuid,text,text,jsonb)','EXECUTE')
 OR has_function_privilege('anon','public.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean)','EXECUTE')
 OR NOT has_function_privilege('service_role','public.finalize_hunt_assessment(uuid,uuid,uuid,text,text,jsonb)','EXECUTE')
 THEN RAISE EXCEPTION 'Assessment privilege violation'; END IF;
END $$;
-- Migration default must fail closed, even through direct authenticated RPCs.
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.reserve_hunt_assessment(NULL,NULL,NULL,NULL,NULL,true,true); RAISE EXCEPTION 'disabled reserve accepted'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.get_hunt_assessment(NULL,NULL,NULL,0,NULL); RAISE EXCEPTION 'disabled read accepted'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.list_hunt_assessments(NULL,NULL,NULL,0); RAISE EXCEPTION 'disabled history accepted'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.override_hunt_competency_score(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL); RAISE EXCEPTION 'disabled override accepted'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN UPDATE talent_private.assessment_dev_gate SET enabled=true; RAISE EXCEPTION 'direct gate modification allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.finalize_hunt_assessment(NULL,NULL,NULL,NULL,NULL,NULL); RAISE EXCEPTION 'disabled finalize accepted'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.fail_hunt_assessment(NULL,NULL,NULL); RAISE EXCEPTION 'disabled fail accepted'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
END $$;
RESET ROLE;
-- Explicit administrator-only opt-in in this disposable test database.
UPDATE talent_private.assessment_dev_gate SET enabled=true WHERE singleton;
SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 x uuid; req uuid:='10000000-0000-4000-8000-000000000001'; result jsonb;
BEGIN
 x:=(public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/hunt-assessment-fixture/','Fictional Engineer')->'candidate'->>'id')::uuid;
 PERFORM set_config('test.hunt_assessment_candidate',x::text,false);
 BEGIN PERFORM public.reserve_hunt_assessment(c,j,x,req,'Fictional Python evidence',false,true); RAISE EXCEPTION 'missing attestation accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.reserve_hunt_assessment(c,j,x,req,'Fictional Python evidence',true,false); RAISE EXCEPTION 'search evidence accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 result:=public.reserve_hunt_assessment(c,j,x,req,'Fictional Python evidence',true,true);
 IF result->>'state'<>'created' OR result->>'evidence_source'<>'recruiter_submitted_unverified' THEN RAISE EXCEPTION 'reservation invalid'; END IF;
 IF public.reserve_hunt_assessment(c,j,x,req,'Fictional Python evidence',true,true)->>'state'<>'pending' THEN RAISE EXCEPTION 'retry dispatched twice'; END IF;
 BEGIN PERFORM public.reserve_hunt_assessment(c,j,x,req,'Different evidence',true,true); RAISE EXCEPTION 'conflicting request allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM public.reserve_hunt_assessment(c,j,x,gen_random_uuid(),'Fictional Python evidence',true,true); RAISE EXCEPTION 'concurrent request allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM public.finalize_hunt_assessment(req,'00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','fixture','v1','{}'); RAISE EXCEPTION 'direct finalize allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$
DECLARE req uuid:='10000000-0000-4000-8000-000000000001'; owner_id uuid:='00000000-0000-4000-8000-000000000002'; sess uuid:='00000000-0000-4000-8000-000000000001'; a jsonb;
 result jsonb:='{"competencies":[{"competency_name":"Python","score":80,"evidence":[{"source":"recruiter_submitted_unverified","question_id":null,"quote":"Fictional Python evidence"}],"rationale":"Fictional","missing_evidence":[]},{"competency_name":"SQL","score":null,"evidence":[],"rationale":"No evidence","missing_evidence":["SQL examples"]}]}'::jsonb;
BEGIN
 BEGIN PERFORM public.finalize_hunt_assessment(req,owner_id,sess,'fixture','v1',jsonb_set(result,'{competencies,0,evidence,0,quote}','"invented"')); RAISE EXCEPTION 'invented quote accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.finalize_hunt_assessment(req,owner_id,sess,'fixture','v1',jsonb_set(result,'{competencies,0,evidence,0,source}','"cv"')); RAISE EXCEPTION 'wrong source accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 a:=public.finalize_hunt_assessment(req,owner_id,sess,'fixture','v1',result);
 IF (a->>'version')::integer<>1 OR (a->>'coverage')::numeric<>60 OR a->'overall_score'<>'null'::jsonb OR a->>'evidence_source'<>'recruiter_submitted_unverified' THEN RAISE EXCEPTION 'result incorrect'; END IF;
 IF public.finalize_hunt_assessment(req,owner_id,sess,'fixture','v1',result)<>a THEN RAISE EXCEPTION 'finalize retry not idempotent'; END IF;
 BEGIN PERFORM public.finalize_hunt_assessment(req,owner_id,sess,'different','v1',result); RAISE EXCEPTION 'conflicting finalize accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 x uuid:=current_setting('test.hunt_assessment_candidate')::uuid; req uuid:='10000000-0000-4000-8000-000000000001'; a jsonb; event bigint;
BEGIN
 IF public.reserve_hunt_assessment(c,j,x,req,'Fictional Python evidence',true,true)->>'state'<>'complete' THEN RAISE EXCEPTION 'completed retry failed'; END IF;
 a:=public.get_hunt_assessment(c,j,x,0,NULL);
 IF a->>'is_latest'<>'true' OR a->'assessment'->>'id'<>req::text THEN RAISE EXCEPTION 'latest read failed'; END IF;
 BEGIN PERFORM public.override_hunt_competency_score(c,j,x,req,'Python',80,NULL,70,U&'\202E'); RAISE EXCEPTION 'invisible reason accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 event:=(public.override_hunt_competency_score(c,j,x,req,'Python',80,NULL,70,'Recruiter review')->>'event_id')::bigint;
 BEGIN PERFORM public.override_hunt_competency_score(c,j,x,req,'Python',80,NULL,90,'Stale review'); RAISE EXCEPTION 'stale override accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 a:=public.get_hunt_assessment(c,j,x,0,NULL);
 IF (a->'assessment'->'assessment_result'->'competencies'->0->>'score')::integer<>80
    OR (a->'overrides'->0->>'score')::integer<>70 OR (a->'overrides'->0->>'event_id')::bigint<>event
    OR jsonb_array_length(a->'events')<>1 THEN RAISE EXCEPTION 'override mutated original or failed audit'; END IF;
 IF public.reserve_hunt_assessment(c,j,x,'10000000-0000-4000-8000-000000000002','Second fictional source',true,true)->>'state'<>'created' THEN RAISE EXCEPTION 'new version reservation failed'; END IF;
END $$;
RESET ROLE;
SET ROLE service_role;
DO $$
DECLARE result jsonb:='{"competencies":[{"competency_name":"Python","score":null,"evidence":[],"rationale":"No example","missing_evidence":["Python"]},{"competency_name":"SQL","score":60,"evidence":[{"source":"recruiter_submitted_unverified","question_id":null,"quote":"Second fictional source"}],"rationale":"Fictional","missing_evidence":[]}]}'::jsonb;
BEGIN
 PERFORM public.finalize_hunt_assessment('10000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','fixture','v1',result);
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 x uuid:=current_setting('test.hunt_assessment_candidate')::uuid; old_id uuid:='10000000-0000-4000-8000-000000000001'; a jsonb;
BEGIN
 a:=public.get_hunt_assessment(c,j,x,0,old_id);
 IF a->>'is_latest'<>'false' OR (a->'assessment'->>'version')::integer<>1 OR jsonb_array_length(a->'overrides')<>1 THEN RAISE EXCEPTION 'historical version read failed'; END IF;
 IF jsonb_array_length(public.list_hunt_assessments(c,j,x,0)->'assessments')<>2 THEN RAISE EXCEPTION 'version list failed'; END IF;
 BEGIN PERFORM public.override_hunt_competency_score(c,j,x,old_id,'Python',70,NULL,90,'Old version'); RAISE EXCEPTION 'old version override accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
DO $$ DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003'; x uuid:=current_setting('test.hunt_assessment_candidate')::uuid;
BEGIN
 BEGIN PERFORM public.get_hunt_assessment(c,j,x,0,NULL); RAISE EXCEPTION 'cross-owner assessment read'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.list_hunt_assessments(c,j,x,0); RAISE EXCEPTION 'cross-owner history read'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.reserve_hunt_assessment(c,j,x,gen_random_uuid(),'Fictional source',true,true); RAISE EXCEPTION 'cross-owner reservation'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000099',false);
DO $$ BEGIN
 BEGIN PERFORM public.get_hunt_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',current_setting('test.hunt_assessment_candidate')::uuid,0,NULL); RAISE EXCEPTION 'revoked session read'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
SELECT 'PASS HUNT assessment provenance, permissions, idempotency, version history and overrides' AS result;
