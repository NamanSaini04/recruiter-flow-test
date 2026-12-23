-- Synthetic-only standalone SQL checks. Run only in a disposable database
-- named assessment_generation_test, after the project's fictional fixtures.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'assessment_generation_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
CREATE TABLE talent_private.shortlist_test_marker(marker text PRIMARY KEY);
INSERT INTO talent_private.shortlist_test_marker(marker) VALUES('fictional-shortlist-fixture-v1');
DO $$ BEGIN
 IF has_table_privilege('authenticated','talent_private.shortlist_drafts','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','talent_private.shortlist_releases','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('service_role','talent_private.shortlist_releases','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','talent_private.shortlist_events','SELECT,INSERT,UPDATE,DELETE')
 OR has_function_privilege('anon','public.get_shortlist_draft(uuid,uuid)','EXECUTE')
 OR has_function_privilege('anon','public.release_shortlist(uuid,uuid,bigint,uuid)','EXECUTE')
 OR NOT has_function_privilege('authenticated','public.release_shortlist(uuid,uuid,bigint,uuid)','EXECUTE')
 THEN RAISE EXCEPTION 'Shortlist privilege violation'; END IF;
END $$;
INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by) VALUES
 ('20000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000003','https://www.linkedin.com/in/fictional-shortlist/','Unverified fictional title','recruiter_submitted','00000000-0000-4000-8000-000000000002');
INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES
 ('20000000-0000-4000-8000-000000000020','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','Active');
INSERT INTO public.talent_applications(id,job_id,screening_revision) VALUES
 ('20000000-0000-4000-8000-000000000021','20000000-0000-4000-8000-000000000020',1);
INSERT INTO public.talent_hunt_assessment_requests(id,candidate_id,job_id,actor_id,session_id,competency_revision,competency_framework,evidence_text,state) VALUES
 ('20000000-0000-4000-8000-000000000003','20000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',1,'{"competencies":[{"name":"Python","description":"Fictional Python competency","weight":60},{"name":"SQL","description":"Fictional SQL competency","weight":40}]}','Fictional HUNT evidence','complete');
INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,version,competency_revision,competency_framework,evidence_text,evidence_source,model_id,rubric_version,assessment_result,overall_score,coverage,generated_by) VALUES
 ('20000000-0000-4000-8000-000000000003','20000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000003',1,1,'{"competencies":[{"name":"Python","description":"Fictional Python competency","weight":60},{"name":"SQL","description":"Fictional SQL competency","weight":40}]}','Fictional HUNT evidence','recruiter_submitted_unverified','fictional','v1',
 '{"competencies":[{"competency_name":"Python","score":80,"rationale":"Fictional","evidence":[{"source":"recruiter_submitted_unverified","question_id":null,"quote":"Fictional HUNT evidence"}],"missing_evidence":[]},{"competency_name":"SQL","score":null,"rationale":"Unknown","evidence":[],"missing_evidence":["SQL example"]}]}',NULL,60,'00000000-0000-4000-8000-000000000002');
INSERT INTO public.talent_hunt_assessment_overrides(candidate_id,assessment_id,actor_id,competency_name,previous_value,updated_value,reason) VALUES
 ('20000000-0000-4000-8000-000000000001','20000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000002','SQL','null'::jsonb,'70'::jsonb,'Fictional review');
UPDATE public.talent_application_assessment_contexts SET competency_framework='{"competencies":[{"name":"Python","description":"Fictional Python competency","weight":60},{"name":"SQL","description":"Fictional SQL competency","weight":40}]}' WHERE application_id='00000000-0000-4000-8000-000000000005';
INSERT INTO public.talent_application_assessments(id,application_id,generated_by,model_id,rubric_version,assessment_result,overall_score,coverage,cv_text_available) VALUES
 ('20000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000002','fictional','v1',
 '{"competencies":[{"competency_name":"Python","score":80,"rationale":"Fictional","evidence":[{"source":"cv","question_id":null,"quote":"Fictional evidence"}],"missing_evidence":[]},{"competency_name":"SQL","score":null,"rationale":"Unknown","evidence":[],"missing_evidence":["SQL example"]}]}',NULL,60,true);
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 items jsonb:='[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":"Fictional applicant note"},{"kind":"hunt","id":"20000000-0000-4000-8000-000000000001","note":"Fictional hunt note"}]';
 draft jsonb;
BEGIN
 IF public.get_shortlist_draft(c,j)->>'revision'<>'0' THEN RAISE EXCEPTION 'Initial draft not empty'; END IF;
 draft:=public.save_shortlist_draft(c,'20000000-0000-4000-8000-000000000020',0,'Fictional APPLY-only',
  '[{"kind":"apply","id":"20000000-0000-4000-8000-000000000021","note":"Fictional"}]');
 IF jsonb_array_length(public.get_shortlist_history(c,'20000000-0000-4000-8000-000000000020',0)->'events')<>1 THEN
   RAISE EXCEPTION 'APPLY-only audit history should remain available when HUNT gate is off'; END IF;
 BEGIN PERFORM public.save_shortlist_draft(c,j,0,'Fictional shortlist note',items); RAISE EXCEPTION 'Disabled HUNT assessment gate bypass'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.save_shortlist_draft(c,j,0,'',items || jsonb_build_array(items->0)); RAISE EXCEPTION 'Duplicate selection accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.save_shortlist_draft(c,j,0,'',jsonb_build_array((items->0)||'{"score":100}'::jsonb)); RAISE EXCEPTION 'Client score accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.save_shortlist_draft(c,j,0,U&'\202E',jsonb_build_array(items->0)); RAISE EXCEPTION 'Invisible note accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
END $$;
RESET ROLE;
UPDATE talent_private.assessment_dev_gate SET enabled=true WHERE singleton;
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 a uuid:='00000000-0000-4000-8000-000000000005'; aid uuid:='20000000-0000-4000-8000-000000000002';
 items jsonb:='[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":"Fictional applicant note"},{"kind":"hunt","id":"20000000-0000-4000-8000-000000000001","note":"Fictional hunt note"}]';
 saved jsonb; release jsonb; previous jsonb; e bigint;
BEGIN
 saved:=public.save_shortlist_draft(c,j,0,'Fictional shortlist note',items);
 IF saved->>'revision'<>'1' OR saved->'items'->0->>'label'<>'Fictional Applicant'
  OR (saved->'items'->0) ? 'assessment_id' OR (saved->'items'->0) ? 'override_watermark' THEN RAISE EXCEPTION 'Draft result invalid'; END IF;
 BEGIN PERFORM public.save_shortlist_draft(c,j,0,'stale',items); RAISE EXCEPTION 'Stale draft allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 e:=(public.override_candidate_score(c,j,a,aid,'SQL',NULL,NULL,70,'Fictional review')->>'event_id')::bigint;
 BEGIN PERFORM public.release_shortlist(c,j,1,'20000000-0000-4000-8000-000000000010'); RAISE EXCEPTION 'Stale score released'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 saved:=public.save_shortlist_draft(c,j,1,'Fictional shortlist note',items);
 release:=public.release_shortlist(c,j,2,'20000000-0000-4000-8000-000000000010');
 previous:=release->'release';
 IF release->>'revision'<>'3' OR previous->>'version'<>'1' OR previous->'items'->0->'assessment'->>'overall_score' IS NOT NULL
  OR (previous->'items'->0->'assessment'->>'coverage')::numeric<>60
  OR (previous->'items'->0->'assessment'->>'adjusted_overall_score')::numeric<>76
  OR (previous->'items'->0->'assessment'->>'adjusted_coverage')::numeric<>100
  OR previous->'items'->0->'assessment'->'assessment_result'->'competencies'->0->'evidence'->0->>'quote'<>'Fictional evidence'
  OR previous->'items'->1->>'label'<>'Unverified fictional title'
  OR (previous->'items'->1->'assessment'->>'adjusted_overall_score')::numeric<>76
  OR previous->'items'->1->'assessment'->'assessment_result'->'competencies'->0->'evidence'->0->>'source'<>'recruiter_submitted_unverified'
 THEN RAISE EXCEPTION 'Snapshot fields or score incorrect: %',previous; END IF;
 IF public.release_shortlist(c,j,2,'20000000-0000-4000-8000-000000000010')<>release THEN RAISE EXCEPTION 'Release replay changed'; END IF;
 BEGIN PERFORM public.release_shortlist(c,j,3,'20000000-0000-4000-8000-000000000010'); RAISE EXCEPTION 'Request ID reused'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 saved:=public.save_shortlist_draft(c,j,3,'Changed later',items);
 IF public.get_shortlist_release(c,j,1)<>previous THEN RAISE EXCEPTION 'Released snapshot changed'; END IF;
 IF (public.list_shortlist_releases(c,j,0)->'releases'->0->>'version')::int<>1 OR jsonb_array_length(public.get_shortlist_history(c,j,0)->'events')<>4 THEN RAISE EXCEPTION 'History missing'; END IF;
 IF jsonb_array_length(public.get_shortlist_history(c,j,0)->'events'->3->'details'->'added')<>2
    OR public.get_shortlist_history(c,j,0)->'events'->0->'details'->>'shortlist_note_changed'<>'true' THEN RAISE EXCEPTION 'Audit details missing'; END IF;
 IF public.reconcile_shortlist_release(c,j,2,'20000000-0000-4000-8000-000000000010')->'release'<>previous THEN RAISE EXCEPTION 'Completed reconciliation failed'; END IF;
 IF public.reconcile_shortlist_release(c,j,4,'20000000-0000-4000-8000-000000000011')->>'state'<>'cancelled' THEN RAISE EXCEPTION 'Cancellation failed'; END IF;
 IF public.reconcile_shortlist_release(c,j,4,'20000000-0000-4000-8000-000000000011')->>'state'<>'cancelled' THEN RAISE EXCEPTION 'Cancellation replay failed'; END IF;
 BEGIN PERFORM public.release_shortlist(c,j,4,'20000000-0000-4000-8000-000000000011'); RAISE EXCEPTION 'Cancelled release was not fenced'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 IF jsonb_array_length(public.get_shortlist_history(c,j,0)->'events')<>5
    OR public.get_shortlist_history(c,j,0)->'events'->0->>'action'<>'release_cancelled'
    OR public.get_shortlist_history(c,j,0)->'events'->0->'details'->>'request_id'<>'20000000-0000-4000-8000-000000000011'
    THEN RAISE EXCEPTION 'Cancellation audit invalid or failed action was audited as a release'; END IF;
 IF public.release_shortlist(c,j,2,'20000000-0000-4000-8000-000000000010')<>release THEN RAISE EXCEPTION 'Replay after draft edit changed'; END IF;
END $$;
RESET ROLE;
-- The shared scoring algorithm defines a zero-weight, unscored competency as
-- not reducing coverage. Real approved frameworks currently require all
-- weights positive; exercise this arithmetic edge in a rolled-back fixture.
BEGIN;
UPDATE public.talent_application_assessment_contexts SET competency_framework=jsonb_set(competency_framework,'{competencies}',competency_framework->'competencies'||'[{"name":"Other","description":"Optional","weight":0}]'::jsonb) WHERE application_id='00000000-0000-4000-8000-000000000005';
UPDATE public.talent_application_assessments SET assessment_result=jsonb_set(assessment_result,'{competencies}',assessment_result->'competencies'||'[{"competency_name":"Other","score":null,"rationale":"Unknown","evidence":[],"missing_evidence":["Optional"]}]'::jsonb) WHERE id='20000000-0000-4000-8000-000000000002';
DO $$ DECLARE value jsonb; BEGIN
 value:=talent_private.shortlist_assessment('apply','00000000-0000-4000-8000-000000000005');
 IF (value->>'adjusted_coverage')::numeric<>100 OR (value->>'adjusted_overall_score')::numeric<>76 THEN RAISE EXCEPTION 'Zero-weight arithmetic mismatch'; END IF;
END $$;
ROLLBACK;
-- A newly finalized assessment after save must not silently replace what the
-- recruiter reviewed. The previously released snapshot remains immutable.
INSERT INTO public.talent_application_assessments(id,application_id,generated_by,model_id,rubric_version,assessment_result,overall_score,coverage,cv_text_available,generated_at)
 SELECT '20000000-0000-4000-8000-000000000004',application_id,generated_by,model_id,rubric_version,assessment_result,overall_score,coverage,cv_text_available,clock_timestamp()+interval '1 second'
 FROM public.talent_application_assessments WHERE id='20000000-0000-4000-8000-000000000002';
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',4,'20000000-0000-4000-8000-000000000012');
  RAISE EXCEPTION 'New assessment bypassed stale binding'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 IF public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1)->'items'->0->'assessment'->>'assessment_id'<>'20000000-0000-4000-8000-000000000002'
  THEN RAISE EXCEPTION 'Prior snapshot followed live assessment'; END IF;
END $$;
RESET ROLE;
UPDATE talent_private.assessment_dev_gate SET enabled=false WHERE singleton;
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_draft('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'); RAISE EXCEPTION 'HUNT draft read with gate off'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.save_shortlist_draft('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',4,'',
  '[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":"Fictional"}]'); RAISE EXCEPTION 'HUNT draft overwrite with gate off'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.reconcile_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',4,'20000000-0000-4000-8000-000000000013'); RAISE EXCEPTION 'HUNT draft cancellation with gate off'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1); RAISE EXCEPTION 'HUNT snapshot read with gate off'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',2,'20000000-0000-4000-8000-000000000010'); RAISE EXCEPTION 'HUNT replay with gate off'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.get_shortlist_history('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',0); RAISE EXCEPTION 'HUNT audit history read with gate off'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_draft('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'); RAISE EXCEPTION 'Cross-owner draft access'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1); RAISE EXCEPTION 'Cross-owner release access'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000099',false);
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_draft('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'); RAISE EXCEPTION 'Revoked session access'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
SELECT 'PASS: fictional shortlist SQL permissions, gates, stale scores, idempotency, snapshots and audit' AS result;
