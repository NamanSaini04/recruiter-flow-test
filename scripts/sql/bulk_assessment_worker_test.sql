-- Fictional synthetic worker/guard checks; run after bulk_assessment_test_assertions.sql.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'bulk_assessment_test' THEN RAISE EXCEPTION 'Disposable DB required'; END IF; END $$;
INSERT INTO public.talent_applications VALUES('00000000-0000-4000-8000-000000000301','00000000-0000-4000-8000-000000000003',1,'[{"answer":"Fictional"}]');
INSERT INTO public.talent_application_assessment_contexts VALUES('00000000-0000-4000-8000-000000000301',1,1,
 '{"competencies":[{"name":"SQL","weight":100}]}','{"questions":[]}');
INSERT INTO talent_private.bulk_assessment_fixtures(kind,candidate_id,job_id,source_snapshot,context_snapshot,cv_sha256,mock_draft,expected_result)
SELECT 'apply',a.id,a.job_id,to_jsonb(a),to_jsonb(c),repeat('a',64),
 '{"competencies":[{"competency_name":"SQL","score":50,"evidence_ids":["e1"],"rationale":"Fictional","missing_evidence":[]}]}'::jsonb,
 '{"competencies":[{"competency_name":"SQL","score":50,"evidence":[],"rationale":"Fictional","missing_evidence":[]}]}'::jsonb
FROM public.talent_applications a JOIN public.talent_application_assessment_contexts c ON c.application_id=a.id;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$
DECLARE result jsonb; client uuid:='00000000-0000-4000-8000-000000000004'; job uuid:='00000000-0000-4000-8000-000000000003';
BEGIN
 result:=public.create_bulk_assessment(client,job,'20000000-0000-4000-8000-000000000001',
 '[{"kind":"hunt","candidate_id":"00000000-0000-4000-8000-000000000101"},{"kind":"apply","candidate_id":"00000000-0000-4000-8000-000000000301"},{"kind":"hunt","candidate_id":"00000000-0000-4000-8000-000000000102"}]');
 IF jsonb_array_length(result->'items')<>3 THEN RAISE EXCEPTION 'worker batch'; END IF;
END $$;
-- Different recruiter cannot see or cancel the owner batch.
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
DO $$ BEGIN
 PERFORM public.get_bulk_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','20000000-0000-4000-8000-000000000001');
 RAISE EXCEPTION 'cross-owner access'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END $$;
RESET ROLE;
SET ROLE service_role;
DO $$ DECLARE a jsonb; b jsonb; c jsonb;
BEGIN
 a:=public.claim_bulk_assessment('30000000-0000-4000-8000-000000000001');
 b:=public.claim_bulk_assessment('30000000-0000-4000-8000-000000000002');
 c:=public.claim_bulk_assessment('30000000-0000-4000-8000-000000000003');
 IF a->>'kind'<>'hunt' OR b->>'kind'<>'apply' OR c IS NOT NULL THEN RAISE EXCEPTION 'shared worker cap failed'; END IF;
 IF a->'fixture'->'context_snapshot'->'competency_framework' IS NULL THEN RAISE EXCEPTION 'HUNT framework missing'; END IF;
 PERFORM set_config('test.hunt',a::text,false); PERFORM set_config('test.apply',b::text,false);
END $$;
DO $$ DECLARE a jsonb:=current_setting('test.hunt')::jsonb; b jsonb:=current_setting('test.apply')::jsonb; r jsonb;
BEGIN
 r:=public.dispatch_bulk_assessment((a->>'item_id')::uuid,(a->>'claim_token')::uuid);
 IF r->>'kind'<>'hunt' OR r->>'evidence_text'<>'Fictional SQL evidence' THEN RAISE EXCEPTION 'HUNT dispatch'; END IF;
 r:=public.dispatch_bulk_assessment((b->>'item_id')::uuid,(b->>'claim_token')::uuid);
 IF r->>'kind'<>'apply' OR r->'source_snapshot'->'answers' IS NULL OR r->'context_snapshot'->'screening_questionnaire' IS NULL THEN RAISE EXCEPTION 'APPLY dispatch'; END IF;
 BEGIN PERFORM public.dispatch_bulk_assessment((a->>'item_id')::uuid,(a->>'claim_token')::uuid);
  RAISE EXCEPTION 'duplicate dispatch'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM public.finish_bulk_assessment((a->>'item_id')::uuid,(a->>'claim_token')::uuid,'failed',NULL);
  RAISE EXCEPTION 'ambiguous failure released'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 IF public.release_bulk_assessment_claim((a->>'item_id')::uuid,(a->>'claim_token')::uuid) THEN RAISE EXCEPTION 'ambiguous work requeued'; END IF;
END $$;
RESET ROLE;
-- Both the reserved model marker and the exact administrator-registered mock
-- are enforced in the existing assessment tables, in the insert transaction.
DO $$ DECLARE a jsonb:=current_setting('test.hunt')::jsonb; b jsonb:=current_setting('test.apply')::jsonb; result jsonb;
BEGIN
 result:=a->'fixture'->'expected_result';
 BEGIN
  INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,competency_revision,competency_framework,model_id,assessment_result,coverage,generated_by)
  VALUES('90000000-0000-4000-8000-000000000001',(a->>'candidate_id')::uuid,(a->>'job_id')::uuid,1,a->'fixture'->'context_snapshot'->'competency_framework','fictional-mock-only',result,100,(a->>'actor_id')::uuid);
  RAISE EXCEPTION 'mock marker forged'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN
  INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,competency_revision,competency_framework,model_id,assessment_result,coverage,generated_by)
  VALUES((a->>'item_id')::uuid,(a->>'candidate_id')::uuid,(a->>'job_id')::uuid,1,a->'fixture'->'context_snapshot'->'competency_framework','fictional-mock-only','{}',100,(a->>'actor_id')::uuid);
  RAISE EXCEPTION 'mock result forged'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 UPDATE public.talent_hunt_candidates SET source_title='Changed' WHERE id=(a->>'candidate_id')::uuid;
 BEGIN
  INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,competency_revision,competency_framework,model_id,assessment_result,coverage,generated_by)
  VALUES((a->>'item_id')::uuid,(a->>'candidate_id')::uuid,(a->>'job_id')::uuid,1,a->'fixture'->'context_snapshot'->'competency_framework','fictional-mock-only',result,100,(a->>'actor_id')::uuid);
  RAISE EXCEPTION 'changed HUNT source accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 UPDATE public.talent_hunt_candidates SET source_title='Fictional candidate' WHERE id=(a->>'candidate_id')::uuid;
 UPDATE public.talent_applications SET answers='[]' WHERE id=(b->>'candidate_id')::uuid;
 BEGIN
  INSERT INTO public.talent_application_assessments(id,application_id,model_id,assessment_result,coverage,generated_by)
  VALUES((b->>'item_id')::uuid,(b->>'candidate_id')::uuid,'fictional-mock-only',b->'fixture'->'expected_result',100,(b->>'actor_id')::uuid);
  RAISE EXCEPTION 'changed APPLY answers accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 UPDATE public.talent_applications SET answers='[{"answer":"Fictional"}]' WHERE id=(b->>'candidate_id')::uuid;
 INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,competency_revision,competency_framework,model_id,assessment_result,coverage,generated_by)
 VALUES((a->>'item_id')::uuid,(a->>'candidate_id')::uuid,(a->>'job_id')::uuid,1,a->'fixture'->'context_snapshot'->'competency_framework','fictional-mock-only',result,100,(a->>'actor_id')::uuid);
 INSERT INTO public.talent_application_assessments(id,application_id,model_id,assessment_result,coverage,generated_by)
 VALUES((b->>'item_id')::uuid,(b->>'candidate_id')::uuid,'fictional-mock-only',b->'fixture'->'expected_result',100,(b->>'actor_id')::uuid);
 -- A normal preexisting assessment path is unaffected.
 INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,competency_revision,competency_framework,model_id,assessment_result,coverage,generated_by)
 VALUES('90000000-0000-4000-8000-000000000002',(a->>'candidate_id')::uuid,(a->>'job_id')::uuid,1,a->'fixture'->'context_snapshot'->'competency_framework','ordinary-model',result,100,(a->>'actor_id')::uuid);
END $$;
SET ROLE service_role;
DO $$ DECLARE a jsonb:=current_setting('test.hunt')::jsonb; b jsonb:=current_setting('test.apply')::jsonb;
BEGIN
 IF NOT public.finish_bulk_assessment((a->>'item_id')::uuid,(a->>'claim_token')::uuid,'completed',(a->>'item_id')::uuid) THEN RAISE EXCEPTION 'finish'; END IF;
 IF public.reconcile_bulk_assessments()<>1 THEN RAISE EXCEPTION 'saved APPLY crash reconciliation'; END IF;
 IF public.reconcile_bulk_assessments()<>0 THEN RAISE EXCEPTION 'reconciliation not idempotent'; END IF;
END $$;
RESET ROLE;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$ DECLARE result jsonb;
BEGIN
 result:=public.cancel_bulk_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','20000000-0000-4000-8000-000000000001');
 IF result->>'state'<>'cancelled' OR result->'items'->0->>'state'<>'completed' OR result->'items'->1->>'state'<>'completed'
  OR result->'items'->2->>'state'<>'cancelled' THEN RAISE EXCEPTION 'cancel state'; END IF;
END $$;
RESET ROLE;
SELECT 'PASS: synthetic bulk fixture, authorization, limits, fencing, source integrity and reconciliation checks';
-- An interrupted claim is recoverable only before the dispatch fence; an old
-- worker token cannot start work after a replacement worker claims the item.
SET ROLE authenticated;
SELECT public.create_bulk_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '20000000-0000-4000-8000-000000000002','[{"kind":"hunt","candidate_id":"00000000-0000-4000-8000-000000000103"}]')->>'state';
RESET ROLE;
SET ROLE service_role;
DO $$ DECLARE a jsonb; BEGIN a:=public.claim_bulk_assessment('30000000-0000-4000-8000-000000000001');
 PERFORM set_config('test.expired_claim',a::text,false); END $$;
RESET ROLE;
UPDATE talent_private.bulk_assessment_items SET lease_until=clock_timestamp()-interval '1 second'
 WHERE id=(current_setting('test.expired_claim')::jsonb->>'item_id')::uuid;
SET ROLE service_role;
DO $$ DECLARE old jsonb:=current_setting('test.expired_claim')::jsonb; replacement jsonb;
BEGIN
 replacement:=public.claim_bulk_assessment('30000000-0000-4000-8000-000000000002');
 IF replacement->>'item_id'<>old->>'item_id' OR replacement->>'claim_token'=old->>'claim_token' THEN RAISE EXCEPTION 'pre-dispatch recovery failed'; END IF;
 BEGIN PERFORM public.dispatch_bulk_assessment((old->>'item_id')::uuid,(old->>'claim_token')::uuid);
   RAISE EXCEPTION 'expired claim dispatched'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
SET ROLE authenticated;
SELECT public.cancel_bulk_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '20000000-0000-4000-8000-000000000002')->>'state';
RESET ROLE;
SELECT 'PASS: interrupted pre-dispatch claim safely recovered and old worker fenced';
