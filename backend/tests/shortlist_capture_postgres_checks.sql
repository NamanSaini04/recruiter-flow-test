-- This file is applied only to a fresh synthetic, network-disabled database.
DO $$ BEGIN
 IF has_function_privilege('authenticated','public.shortlist_release_legacy_internal(uuid,uuid,bigint,uuid)','EXECUTE')
 OR has_function_privilege('authenticated','public.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint)','EXECUTE')
 OR has_function_privilege('authenticated','public.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb)','EXECUTE')
 OR has_function_privilege('anon','public.release_shortlist(uuid,uuid,bigint,uuid)','EXECUTE')
 OR has_function_privilege('anon','public.shortlist_capture_capabilities(uuid,uuid)','EXECUTE') THEN
 RAISE EXCEPTION 'unsafe function grants'; END IF;
END $$;
UPDATE public.talent_application_assessment_contexts SET competency_framework='{"competencies":[{"name":"Python","description":"Fictional Python competency","weight":60},{"name":"SQL","description":"Fictional SQL competency","weight":40}]}' WHERE application_id='00000000-0000-4000-8000-000000000005';
INSERT INTO public.talent_application_assessments(id,application_id,generated_by,model_id,rubric_version,assessment_result,overall_score,coverage,cv_text_available) VALUES
 ('20000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000002','fictional','v1',
 '{"competencies":[{"competency_name":"Python","score":80,"rationale":"Fictional","evidence":[{"source":"cv","question_id":null,"quote":"Fictional evidence"}],"missing_evidence":[]},{"competency_name":"SQL","score":null,"rationale":"Unknown","evidence":[],"missing_evidence":["SQL example"]}]}',NULL,60,true);
INSERT INTO public.talent_candidate_review_events(application_id,actor_id,action,assessment_id,competency_name,previous_value,updated_value,reason)
 VALUES('00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000002','score_override',
 '20000000-0000-4000-8000-000000000002','SQL','null','70','Fictional override reason');
-- An assessment without override events has an empty list, not a fabricated reason.
BEGIN;
DELETE FROM public.talent_candidate_review_events WHERE application_id='00000000-0000-4000-8000-000000000005';
DO $$ DECLARE r jsonb; BEGIN
 r:=talent_private.shortlist_capture_assessment('apply','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000003');
 IF r->'overrides'<>'[]'::jsonb THEN RAISE EXCEPTION 'no-event override fabricated'; END IF;
END $$;
ROLLBACK;
SET test.actor='00000000-0000-4000-8000-000000000002';
SET test.session='00000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
DO $$ DECLARE r jsonb; BEGIN
 IF public.shortlist_capture_capabilities('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003') IS DISTINCT FROM '{"interview_enabled":false,"psychometric_enabled":false}'::jsonb THEN RAISE EXCEPTION 'incorrect default capabilities'; END IF;
 r:=public.save_shortlist_draft('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',0,'',
 '[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":""}]');
 r:=public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1,'30000000-0000-4000-8000-000000000001');
 IF r->'release'->'items'->0 ? 'interviews' OR r->'release'->'items'->0 ? 'psychometric' OR r->'release'->'items'->0->'assessment'->'overrides'->0 ? 'reason' THEN RAISE EXCEPTION 'legacy capture shape changed'; END IF;
 r:=public.save_shortlist_draft('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',2,'',
 '[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":""}]');
END $$;
RESET ROLE;
SET test.actor='00000000-0000-4000-8000-000000000008';
SET test.session='00000000-0000-4000-8000-000000000007';
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_capture_capabilities('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'); RAISE EXCEPTION 'cross-owner capabilities'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
RESET ROLE;
SET test.actor='00000000-0000-4000-8000-000000000002';
SET test.session='00000000-0000-4000-8000-000000000001';
BEGIN;
UPDATE auth.sessions SET not_after=now()-interval '1 second' WHERE id='00000000-0000-4000-8000-000000000001';
SET LOCAL ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_capture_capabilities('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'); RAISE EXCEPTION 'revoked session capabilities'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
ROLLBACK;
UPDATE public.talent_roles SET competency_framework='{"competencies":[{"name":"Python","description":"Fictional competency","weight":100}]}', competency_approved_at=now(), competency_approved_by=owner_id;
UPDATE talent_private.interview_dev_gate SET enabled=true;
SET ROLE authenticated;
DO $$ BEGIN
 PERFORM public.create_interview('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '40000000-0000-4000-8000-000000000001','apply','00000000-0000-4000-8000-000000000005',0,'2026-12-30T10:00:00Z',30,
 'Fictional interviewer','[{"id":"40000000-0000-4000-8000-000000000002","competency_name":"Python","question":"Fictional question?"}]');
 BEGIN
  PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002');
  RAISE EXCEPTION 'release without review';
 EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
UPDATE talent_private.psych_dev_gate SET enabled=true;
INSERT INTO talent_private.psych_templates(id,client_id,job_id,owner_id,kind)
 VALUES('50000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','integrated');
INSERT INTO talent_private.psych_template_versions(template_id,version,label,spec,created_by)
 VALUES('50000000-0000-4000-8000-000000000001',1,'fictional','{"layer":"foundation","source_version":"fictional-demo-v1","private":"DO NOT EXPORT"}','00000000-0000-4000-8000-000000000002');
INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash,status,response_version)
 VALUES('50000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','apply','00000000-0000-4000-8000-000000000005','50000000-0000-4000-8000-000000000001',1,'{"layer":"foundation","source_version":"fictional-demo-v1","private":"DO NOT EXPORT"}','[]',repeat('a',64),'completed',1);
INSERT INTO talent_private.psych_response_versions(assignment_id,version,request_id,capability_hash,base_version,responses,result)
 VALUES('50000000-0000-4000-8000-000000000002',1,'50000000-0000-4000-8000-000000000003',repeat('a',64),0,'[{"private":"DO NOT EXPORT"}]','{"fictional":true}');
-- The default-off legacy path must not need service credentials and must not
-- reveal or silently include content protected by disabled gates.
BEGIN;
UPDATE talent_private.interview_dev_gate SET enabled=false;
UPDATE talent_private.psych_dev_gate SET enabled=false;
SET LOCAL ROLE authenticated;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000003');
 IF r->'release'->'items'->0 ? 'interviews' OR r->'release'->'items'->0 ? 'psychometric' THEN RAISE EXCEPTION 'closed gate was captured'; END IF;
END $$;
ROLLBACK;
-- Either enabled domain requires a reviewed attestation, including if its
-- result set is empty; fallback cannot omit enabled information.
BEGIN;
UPDATE talent_private.interview_dev_gate SET enabled=false;
UPDATE talent_private.psych_dev_gate SET enabled=true;
UPDATE talent_private.psych_assignments SET candidate_id='00000000-0000-4000-8000-000000000099';
SET LOCAL ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000003'); RAISE EXCEPTION 'enabled empty domain bypassed review'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
-- Closed gates must not expose whether hidden records exist.  Move only
-- synthetic rows in a rolled-back transaction and compare complete previews.
BEGIN;
UPDATE talent_private.interview_dev_gate SET enabled=false;
UPDATE talent_private.psych_dev_gate SET enabled=false;
SET LOCAL ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',3);
 IF r->'items'->0->'interviews' IS DISTINCT FROM 'null'::jsonb OR r->'items'->0->'psychometric' IS DISTINCT FROM 'null'::jsonb THEN RAISE EXCEPTION 'disabled domain was captured'; END IF;
 PERFORM set_config('test.hidden_preview',r::text,true);
END $$;
RESET ROLE;
UPDATE talent_private.interviews SET candidate_id='00000000-0000-4000-8000-000000000099';
UPDATE talent_private.psych_assignments SET candidate_id='00000000-0000-4000-8000-000000000099';
SET LOCAL ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',3);
 IF r IS DISTINCT FROM current_setting('test.hidden_preview')::jsonb THEN RAISE EXCEPTION 'closed gate leaked hidden record existence'; END IF;
END $$;
ROLLBACK;
-- Preview is owner/session scoped; an unowned job or revoked session cannot
-- receive even the private service projection.
SET ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000008','00000000-0000-4000-8000-000000000007',3); RAISE EXCEPTION 'cross-owner service preview'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000007',3); RAISE EXCEPTION 'wrong session service preview'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
-- An override's stored reason/actor/time are part of the content digest,
-- even when the score and event ID stay unchanged.
BEGIN;
SET LOCAL ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',3);
 IF r->'items'->0->'assessment'->'overrides'->0->>'reason'<>'Fictional override reason'
  OR r->'items'->0->'assessment'->'overrides'->0->>'actor_id'<>'00000000-0000-4000-8000-000000000002'
  OR r->'items'->0->'assessment'->'overrides'->0->>'created_at' IS NULL THEN RAISE EXCEPTION 'override provenance missing'; END IF;
 PERFORM set_config('test.stale_override_fp',(r->'fingerprint')::text,true);
END $$;
RESET ROLE;
UPDATE public.talent_candidate_review_events SET reason='Changed fictional reason' WHERE application_id='00000000-0000-4000-8000-000000000005';
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000002',3,current_setting('test.stale_override_fp')::jsonb); RAISE EXCEPTION 'stale override reason attested'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
-- A changed psychometric result with unchanged version/identity must not be
-- attested: the fingerprint binds the whole public result projection.
BEGIN;
SET LOCAL ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',3);
 PERFORM set_config('test.stale_psych_fp',(r->'fingerprint')::text,true);
END $$;
RESET ROLE;
UPDATE talent_private.psych_response_versions SET result='{"fictional":false}' WHERE assignment_id='50000000-0000-4000-8000-000000000002' AND version=1;
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000002',3,current_setting('test.stale_psych_fp')::jsonb); RAISE EXCEPTION 'stale psych result attested'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
-- A changed visible label after review prevents attestation of that review.
BEGIN;
SET LOCAL ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',3);
 PERFORM set_config('test.stale_fp',(r->'fingerprint')::text,true);
END $$;
RESET ROLE;
UPDATE public.talent_applications SET candidate_name='Changed fictional name' WHERE id='00000000-0000-4000-8000-000000000005';
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000002',3,current_setting('test.stale_fp')::jsonb); RAISE EXCEPTION 'stale label attested'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
SET ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',3);
 IF NOT (r->'items'->0->'psychometric'->0 ? 'spec') OR NOT (r->'items'->0->'psychometric'->0 ? 'responses') THEN RAISE EXCEPTION 'private service projection missing'; END IF;
 PERFORM set_config('test.capture_fingerprint',(r->'fingerprint')::text,false);
 PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000002',3,r->'fingerprint');
END $$;
RESET ROLE;
BEGIN;
UPDATE talent_private.interview_dev_gate SET enabled=false;
UPDATE talent_private.psych_dev_gate SET enabled=false;
SET LOCAL ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002'); RAISE EXCEPTION 'reviewed request downgraded after gate change'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
BEGIN;
UPDATE public.talent_application_assessments SET assessment_result=jsonb_set(assessment_result,'{competencies,0,rationale}','"Changed fictional rationale"') WHERE id='20000000-0000-4000-8000-000000000002';
SET LOCAL ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002'); RAISE EXCEPTION 'stale AI content released'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
BEGIN;
UPDATE talent_private.interviews SET notes='Concurrent fictional edit',revision=revision+1;
SET LOCAL ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002'); RAISE EXCEPTION 'stale interview released'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
SET ROLE authenticated;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002');
 IF jsonb_array_length(r->'release'->'items'->0->'interviews')<>1 OR jsonb_array_length(r->'release'->'items'->0->'psychometric')<>1 THEN RAISE EXCEPTION 'evidence missing'; END IF;
 IF r->'release'->'items'->0->'assessment'->'overrides'->0->>'reason'<>'Fictional override reason' OR r->'release'->'items'->0->'assessment'->'overrides'->0->>'actor_id'<>'00000000-0000-4000-8000-000000000002' THEN RAISE EXCEPTION 'captured override provenance missing'; END IF;
 IF r::text LIKE '%DO NOT EXPORT%' OR r::text LIKE '%responses%' OR r::text LIKE '%capability%' THEN RAISE EXCEPTION 'private psych source leaked'; END IF;
 PERFORM set_config('test.capture_snapshot',(r->'release')::text,false);
END $$;
RESET ROLE;
UPDATE talent_private.interviews SET notes='Changed after release',revision=revision+1;
UPDATE public.talent_application_assessments SET assessment_result=jsonb_set(assessment_result,'{competencies,0,rationale}','"Changed after release"') WHERE id='20000000-0000-4000-8000-000000000002';
UPDATE talent_private.psych_response_versions SET result='{"changed":true}';
SET ROLE authenticated;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.get_shortlist_request_result('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002');
 IF r->>'state'<>'completed' OR r->'release' IS DISTINCT FROM current_setting('test.capture_snapshot')::jsonb OR r->'fingerprint' IS DISTINCT FROM current_setting('test.capture_fingerprint')::jsonb THEN RAISE EXCEPTION 'idempotent receipt changed'; END IF;
 r:=public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',2);
 IF r IS DISTINCT FROM current_setting('test.capture_snapshot')::jsonb THEN RAISE EXCEPTION 'released snapshot changed'; END IF;
END $$;
RESET ROLE;
-- A new session of the same owner may recover an already committed receipt,
-- but may not commit using another session's uncommitted attestation.
INSERT INTO auth.sessions(id,user_id) VALUES('00000000-0000-4000-8000-000000000009','00000000-0000-4000-8000-000000000002');
SET ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',4);
 PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000009',4,r->'fingerprint');
END $$;
RESET ROLE;
SET test.session='00000000-0000-4000-8000-000000000009';
SET ROLE authenticated;
DO $$ DECLARE r jsonb; BEGIN
 PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',2);
 r:=public.get_shortlist_request_result('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002');
 IF r->>'state'<>'completed' OR r->'release' IS DISTINCT FROM current_setting('test.capture_snapshot')::jsonb THEN RAISE EXCEPTION 'same-owner status replay failed'; END IF;
 r:=public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002');
 IF r->'release' IS DISTINCT FROM current_setting('test.capture_snapshot')::jsonb THEN RAISE EXCEPTION 'same-owner release replay failed'; END IF;
 r:=public.reconcile_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002');
 IF r->>'state'<>'completed' THEN RAISE EXCEPTION 'same-owner reconciliation failed'; END IF;
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',4,'30000000-0000-4000-8000-000000000009'); RAISE EXCEPTION 'different-session uncommitted release'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 r:=public.reconcile_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',4,'30000000-0000-4000-8000-000000000009');
 IF r->>'state'<>'cancelled' THEN RAISE EXCEPTION 'different-session fencing failed'; END IF;
END $$;
RESET ROLE;
SET test.session='00000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',4,'30000000-0000-4000-8000-000000000009'); RAISE EXCEPTION 'fenced request committed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
UPDATE talent_private.psych_dev_gate SET enabled=false;
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',2); RAISE EXCEPTION 'disabled psych gate leaked'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.reconcile_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',3,'30000000-0000-4000-8000-000000000002'); RAISE EXCEPTION 'disabled psych gate leaked replay'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1);
END $$;
RESET ROLE;

-- Fictional HUNT-specific gates and the distinct HUNT/APPLY provenance path.
RESET ROLE;
SET test.actor='00000000-0000-4000-8000-000000000002';
SET test.session='00000000-0000-4000-8000-000000000001';
UPDATE talent_private.assessment_dev_gate SET enabled=true;
UPDATE talent_private.interview_dev_gate SET enabled=true,hunt_enabled=true;
UPDATE talent_private.psych_dev_gate SET enabled=true,hunt_enabled=true;
INSERT INTO public.talent_roles(id,client_id,owner_id,status,competency_framework,competency_approved_by,competency_approved_at)
 VALUES('70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','Active',
 '{"competencies":[{"name":"Python","description":"Fictional competency","weight":100}]}','00000000-0000-4000-8000-000000000002',now());
INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by)
 VALUES('70000000-0000-4000-8000-000000000002','70000000-0000-4000-8000-000000000001','https://www.linkedin.com/in/fictional-capture/','Fictional unverified title','recruiter_submitted','00000000-0000-4000-8000-000000000002');
SET ROLE authenticated;
DO $$ BEGIN
 PERFORM public.save_shortlist_draft('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001',0,'',
 '[{"kind":"hunt","id":"70000000-0000-4000-8000-000000000002","note":"Fictional review"}]');
 PERFORM public.create_interview('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001',
 '70000000-0000-4000-8000-000000000003','hunt','70000000-0000-4000-8000-000000000002',0,'2026-12-30T10:00:00Z',30,
 'Fictional interviewer','[{"id":"70000000-0000-4000-8000-000000000004","competency_name":"Python","question":"Fictional question?"}]');
END $$;
RESET ROLE;
INSERT INTO talent_private.psych_templates(id,client_id,job_id,owner_id,kind)
 VALUES('70000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','integrated');
INSERT INTO talent_private.psych_template_versions(template_id,version,label,spec,created_by)
 VALUES('70000000-0000-4000-8000-000000000005',1,'fictional','{"layer":"foundation","source_version":"fictional-demo-v1"}','00000000-0000-4000-8000-000000000002');
INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash,status,response_version)
 VALUES('70000000-0000-4000-8000-000000000006','00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','hunt','70000000-0000-4000-8000-000000000002','70000000-0000-4000-8000-000000000005',1,'{"layer":"foundation","source_version":"fictional-demo-v1"}','[]',repeat('b',64),'completed',1);
INSERT INTO talent_private.psych_response_versions(assignment_id,version,request_id,capability_hash,base_version,responses,result)
 VALUES('70000000-0000-4000-8000-000000000006',1,'70000000-0000-4000-8000-000000000007',repeat('b',64),0,'[{"private":"DO NOT EXPORT"}]','{"fictional":true}');
SET ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',1);
 IF r->'items'->0->>'kind'<>'hunt' OR jsonb_array_length(r->'items'->0->'interviews')<>1 OR jsonb_array_length(r->'items'->0->'psychometric')<>1 THEN RAISE EXCEPTION 'HUNT capture unavailable'; END IF;
 -- The same UUID already identifies a legacy release on another job.
 BEGIN PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000001',1,r->'fingerprint'); RAISE EXCEPTION 'foreign legacy release ID poisoned'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 PERFORM set_config('test.hunt_fp',(r->'fingerprint')::text,false);
END $$;
RESET ROLE;
-- Toggling the HUNT-specific gate after review invalidates the reviewed
-- fingerprint even though the corresponding global feature stays on.
BEGIN;
UPDATE talent_private.interview_dev_gate SET hunt_enabled=false;
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','70000000-0000-4000-8000-000000000008',1,current_setting('test.hunt_fp')::jsonb); RAISE EXCEPTION 'stale HUNT feature gate accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
SET ROLE service_role;
DO $$ BEGIN
 PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','70000000-0000-4000-8000-000000000008',1,current_setting('test.hunt_fp')::jsonb);
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.release_shortlist('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001',1,'70000000-0000-4000-8000-000000000008');
 IF r->'release'->'items'->0->>'kind'<>'hunt' OR r->'release'->'items'->0->'assessment'<>'null'::jsonb OR jsonb_array_length(r->'release'->'items'->0->'psychometric')<>1 THEN RAISE EXCEPTION 'HUNT snapshot invalid'; END IF;
 IF r::text LIKE '%DO NOT EXPORT%' THEN RAISE EXCEPTION 'HUNT raw responses leaked'; END IF;
END $$;
RESET ROLE;
UPDATE talent_private.psych_dev_gate SET hunt_enabled=false;
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','70000000-0000-4000-8000-000000000001',1); RAISE EXCEPTION 'HUNT snapshot gate bypass'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
END $$;
RESET ROLE;

-- Marker proves the separate concurrency test is pointed at this fixture.
CREATE TABLE talent_private.shortlist_capture_synthetic_marker(singleton boolean PRIMARY KEY CHECK(singleton),marker text NOT NULL);
INSERT INTO talent_private.shortlist_capture_synthetic_marker VALUES(true,'fictional-capture-only-v1');
REVOKE ALL ON talent_private.shortlist_capture_synthetic_marker FROM PUBLIC,anon,authenticated,service_role;
