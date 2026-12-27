-- Fictional data only; executed after migration 034 in an isolated test database.
\set ON_ERROR_STOP on
DO $$ BEGIN
 IF current_database()<>'assessment_generation_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF;
 IF has_function_privilege('authenticated','talent_private.shortlist_assessment(text,uuid)','EXECUTE')
 OR has_function_privilege('anon','public.release_shortlist(uuid,uuid,bigint,uuid)','EXECUTE') THEN
  RAISE EXCEPTION 'Shortlist privilege violation'; END IF;
 IF (SELECT snapshot FROM talent_private.shortlist_releases WHERE request_id='30000000-0000-4000-8000-000000000001') IS DISTINCT FROM
    (SELECT snapshot FROM talent_private.provenance_test_original) THEN RAISE EXCEPTION 'Historical snapshot changed'; END IF;
END $$;
UPDATE talent_private.assessment_dev_gate SET enabled=true;
UPDATE talent_private.interview_dev_gate SET enabled=false;
UPDATE talent_private.psych_dev_gate SET enabled=false;
INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by)
 VALUES('80000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000003',
 'https://www.linkedin.com/in/fictional-provenance/','Fictional HUNT profile','recruiter_submitted','00000000-0000-4000-8000-000000000002');
INSERT INTO public.talent_hunt_assessment_requests(id,candidate_id,job_id,actor_id,session_id,competency_revision,competency_framework,evidence_text,state)
 VALUES('80000000-0000-4000-8000-000000000002','80000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000003',
 '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',1,
 '{"competencies":[{"name":"Python","description":"Fictional competency","weight":100}]}','Fictional HUNT evidence','complete');
INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,version,competency_revision,competency_framework,evidence_text,evidence_source,model_id,rubric_version,assessment_result,overall_score,coverage,generated_by)
 VALUES('80000000-0000-4000-8000-000000000002','80000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000003',1,1,
 '{"competencies":[{"name":"Python","description":"Fictional competency","weight":100}]}','Fictional HUNT evidence','recruiter_submitted_unverified','fictional-mock-only','v1',
 '{"competencies":[{"competency_name":"Python","score":80,"rationale":"Fictional","evidence":[{"source":"recruiter_submitted_unverified","question_id":null,"quote":"Fictional HUNT evidence"}],"missing_evidence":[]}]}',80,100,'00000000-0000-4000-8000-000000000002');
INSERT INTO public.talent_hunt_assessment_overrides(candidate_id,assessment_id,actor_id,competency_name,previous_value,updated_value,reason)
 VALUES('80000000-0000-4000-8000-000000000001','80000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000002','Python','80','65','Fictional HUNT review');
SET test.actor='00000000-0000-4000-8000-000000000002';
SET test.session='00000000-0000-4000-8000-000000000001';
-- Legacy direct-RPC APPLY records can contain a forbidden display control.
-- Reject before committing a release rather than losing the API response.
BEGIN;
UPDATE public.talent_candidate_review_events SET reason=U&'Fictional \202Ereason' WHERE application_id='00000000-0000-4000-8000-000000000005';
SET LOCAL ROLE authenticated;
DO $$ DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003'; d jsonb; BEGIN
 d:=public.get_shortlist_draft(c,j);
 d:=public.save_shortlist_draft(c,j,(d->>'revision')::bigint,'',
 '[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":""}]');
 BEGIN PERFORM public.release_shortlist(c,j,(d->>'revision')::bigint,'80000000-0000-4000-8000-000000000004');
  RAISE EXCEPTION 'Unsafe override reason released'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
SET ROLE authenticated;
DO $$
DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003';
 old_snapshot jsonb; draft jsonb; receipt jsonb; snapshot jsonb; revision bigint; a jsonb; h jsonb;
BEGIN
 old_snapshot:=public.get_shortlist_release(c,j,1);
 IF old_snapshot->'items'->0->'assessment'->'overrides'->0 ? 'reason' THEN RAISE EXCEPTION 'Historical override was rewritten'; END IF;
 revision:=(public.get_shortlist_draft(c,j)->>'revision')::bigint;
 draft:=public.save_shortlist_draft(c,j,revision,'Fictional mixed review',
 '[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":"Fictional apply"},{"kind":"hunt","id":"80000000-0000-4000-8000-000000000001","note":"Fictional hunt"}]');
 revision:=(draft->>'revision')::bigint;
 receipt:=public.release_shortlist(c,j,revision,'80000000-0000-4000-8000-000000000003'); snapshot:=receipt->'release';
 a:=snapshot->'items'->0->'assessment'->'overrides'->0; h:=snapshot->'items'->1->'assessment'->'overrides'->0;
 IF a->>'reason'<>'Fictional override reason' OR h->>'reason'<>'Fictional HUNT review'
  OR a->>'actor_id'<>'00000000-0000-4000-8000-000000000002' OR h->>'actor_id'<>'00000000-0000-4000-8000-000000000002'
  OR a->>'created_at' IS NULL OR h->>'created_at' IS NULL OR a->>'event_id' IS NULL OR h->>'event_id' IS NULL
  OR a->>'score'<>'70' OR h->>'score'<>'65' THEN RAISE EXCEPTION 'Mixed override attribution missing'; END IF;
 IF public.release_shortlist(c,j,revision,'80000000-0000-4000-8000-000000000003') IS DISTINCT FROM receipt THEN RAISE EXCEPTION 'Release replay changed'; END IF;
 IF public.get_shortlist_release(c,j,1) IS DISTINCT FROM old_snapshot THEN RAISE EXCEPTION 'Historical release changed'; END IF;
END $$;
RESET ROLE;
-- Privileged test-only mutation simulates later live source changes, not an
-- allowed application operation; already released snapshots must remain fixed.
UPDATE public.talent_candidate_review_events SET reason='Later APPLY reason' WHERE application_id='00000000-0000-4000-8000-000000000005';
UPDATE public.talent_hunt_assessment_overrides SET reason='Later HUNT reason' WHERE candidate_id='80000000-0000-4000-8000-000000000001';
SET ROLE authenticated;
DO $$ DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003'; v integer; snap jsonb; BEGIN
 v:=(public.list_shortlist_releases(c,j,0)->'releases'->0->>'version')::integer;
 snap:=public.get_shortlist_release(c,j,v);
 IF snap->'items'->0->'assessment'->'overrides'->0->>'reason'<>'Fictional override reason'
 OR snap->'items'->1->'assessment'->'overrides'->0->>'reason'<>'Fictional HUNT review' THEN
  RAISE EXCEPTION 'Released reason changed'; END IF;
END $$;
RESET ROLE;
SET test.actor='00000000-0000-4000-8000-000000000008';
SET test.session='00000000-0000-4000-8000-000000000007';
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1);
 RAISE EXCEPTION 'Wrong owner could read'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
RESET ROLE;
SET test.actor='00000000-0000-4000-8000-000000000002';
SET test.session='00000000-0000-4000-8000-000000000007';
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.get_shortlist_release('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',1);
 RAISE EXCEPTION 'Wrong session could read'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
-- The reviewed path still binds its preview to the exact enriched events.
SET test.actor='00000000-0000-4000-8000-000000000002';
SET test.session='00000000-0000-4000-8000-000000000001';
UPDATE talent_private.interview_dev_gate SET enabled=true,hunt_enabled=true;
SET ROLE authenticated;
DO $$ DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003'; d jsonb; BEGIN
 d:=public.get_shortlist_draft(c,j);
 d:=public.save_shortlist_draft(c,j,(d->>'revision')::bigint,'Fictional reviewed',
 '[{"kind":"apply","id":"00000000-0000-4000-8000-000000000005","note":"Fictional apply"},{"kind":"hunt","id":"80000000-0000-4000-8000-000000000001","note":"Fictional hunt"}]');
 PERFORM set_config('test.provenance_revision',d->>'revision',false);
END $$;
RESET ROLE;
BEGIN;
SET LOCAL ROLE service_role;
DO $$ DECLARE r jsonb; BEGIN
 r:=public.shortlist_capture_preflight('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',current_setting('test.provenance_revision')::bigint);
 PERFORM set_config('test.provenance_stale_fp',(r->'fingerprint')::text,true);
END $$;
RESET ROLE;
UPDATE public.talent_hunt_assessment_overrides SET reason='Changed after review' WHERE candidate_id='80000000-0000-4000-8000-000000000001';
SET LOCAL ROLE service_role;
DO $$ BEGIN
 BEGIN PERFORM public.shortlist_attest_capture('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001','80000000-0000-4000-8000-000000000006',
 current_setting('test.provenance_revision')::bigint,current_setting('test.provenance_stale_fp')::jsonb);
 RAISE EXCEPTION 'Stale HUNT provenance attested'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
ROLLBACK;
SET ROLE service_role;
DO $$ DECLARE c uuid:='00000000-0000-4000-8000-000000000004'; j uuid:='00000000-0000-4000-8000-000000000003'; r jsonb; BEGIN
 r:=public.shortlist_capture_preflight(c,j,'00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',current_setting('test.provenance_revision')::bigint);
 PERFORM public.shortlist_attest_capture(c,j,'00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001',
 '80000000-0000-4000-8000-000000000005',current_setting('test.provenance_revision')::bigint,r->'fingerprint');
 PERFORM set_config('test.provenance_review',r::text,false);
END $$;
RESET ROLE;
SET ROLE authenticated;
DO $$ DECLARE r jsonb; p jsonb:=current_setting('test.provenance_review')::jsonb; BEGIN
 r:=public.release_shortlist('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 current_setting('test.provenance_revision')::bigint,'80000000-0000-4000-8000-000000000005');
 IF r->'release'->'items'->0->'assessment' IS DISTINCT FROM p->'items'->0->'assessment'
 OR r->'release'->'items'->1->'assessment' IS DISTINCT FROM p->'items'->1->'assessment'
 OR r->'release'->'items'->0->'assessment'->'overrides'->0->>'reason'<>'Later APPLY reason'
 OR r->'release'->'items'->1->'assessment'->'overrides'->0->>'reason'<>'Later HUNT reason' THEN
  RAISE EXCEPTION 'Reviewed attribution mismatch'; END IF;
END $$;
RESET ROLE;
