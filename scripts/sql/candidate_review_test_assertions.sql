-- Run only after candidate_review_test_setup.sql and the candidate-review migration.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'candidate_review_test' THEN RAISE EXCEPTION 'Disposable test database required'; END IF; END $$;
CREATE FUNCTION public.test_reject_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
  IF NEW.reason = 'simulate audit failure' THEN RAISE EXCEPTION 'synthetic audit failure'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER test_audit_failure BEFORE INSERT ON public.talent_candidate_review_events FOR EACH ROW EXECUTE FUNCTION public.test_reject_audit();
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$
DECLARE c constant uuid := '00000000-0000-4000-8000-000000000004';
 j constant uuid := '00000000-0000-4000-8000-000000000003';
 a constant uuid := '00000000-0000-4000-8000-000000000005';
 s constant uuid := '00000000-0000-4000-8000-000000000006'; v jsonb; first_event bigint; second_event bigint;
BEGIN
  BEGIN PERFORM public.change_candidate_stage(c,j,a,'Applied','Hired','skip'); RAISE EXCEPTION 'invalid transition allowed';
    EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  BEGIN PERFORM public.change_candidate_stage(c,j,a,'Applied','Screening',E'\n \t'); RAISE EXCEPTION 'blank reason allowed';
    EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
  BEGIN PERFORM public.change_candidate_stage(c,j,a,'Applied','Screening',U&'\00A0\200B'); RAISE EXCEPTION 'invisible reason allowed';
    EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
  v := public.change_candidate_stage(c,j,a,'Applied','Screening','Reviewed application');
  IF v->>'stage' <> 'Screening' THEN RAISE EXCEPTION 'stage failed'; END IF;
  BEGIN PERFORM public.change_candidate_stage(c,j,a,'Screening','Under Review','simulate audit failure'); RAISE EXCEPTION 'failure not raised';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM <> 'synthetic audit failure' THEN RAISE; END IF; END;
  IF public.get_candidate_review(c,j,a,0)->>'stage' <> 'Screening' THEN RAISE EXCEPTION 'stage was not rolled back'; END IF;
  BEGIN PERFORM public.change_candidate_stage(c,j,a,'Applied','Screening','stale'); RAISE EXCEPTION 'stale stage allowed';
    EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  v := public.override_candidate_score(c,j,a,s,'Python',80,NULL,75,'Recruiter review');
  first_event := (v->>'event_id')::bigint;
  BEGIN PERFORM public.override_candidate_score(c,j,a,s,'Python',80,NULL,70,'stale'); RAISE EXCEPTION 'stale score allowed';
    EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  BEGIN PERFORM public.override_candidate_score(c,j,a,s,'Python',75,first_event,70,U&'\00A0\200B'); RAISE EXCEPTION 'invisible score reason allowed';
    EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
  v := public.override_candidate_score(c,j,a,s,'Python',75,first_event,80,'Reconsidered');
  second_event := (v->>'event_id')::bigint;
  BEGIN PERFORM public.override_candidate_score(c,j,a,s,'Python',80,NULL,70,'stale ABA'); RAISE EXCEPTION 'stale ABA allowed';
    EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  PERFORM public.override_candidate_score(c,j,a,s,'Python',80,second_event,70,'Additional review');
  PERFORM public.override_candidate_score(c,j,a,s,'SQL',NULL,NULL,40,'Manual evidence assessment');
  BEGIN PERFORM public.override_candidate_score(c,j,a,s,'Unknown',NULL,NULL,40,'review'); RAISE EXCEPTION 'unknown skill allowed';
    EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
  v := public.get_candidate_review(c,j,a,0);
  IF v->>'stage' <> 'Screening' OR jsonb_array_length(v->'events') <> 5 OR jsonb_array_length(v->'overrides') <> 2
    OR (v->'overrides'->0->>'score')::int <> 70 OR v->'events'->0->>'actor_id' <> '00000000-0000-4000-8000-000000000002'
    OR v->'events'->0->>'reason' <> 'Manual evidence assessment' OR v->'events'->0->'previous_value' <> 'null'::jsonb
    THEN RAISE EXCEPTION 'review history or overrides wrong: %',v; END IF;
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Applied','Screening','review');
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Screening','Under Review','review');
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Under Review','Interview','review');
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Interview','Shortlist','review');
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Shortlist','Offer','review');
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Offer','Hired','review');
  BEGIN PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000010','Hired','Rejected','review'); RAISE EXCEPTION 'terminal hired changed';
    EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000011','Applied','Rejected','review');
  BEGIN PERFORM public.change_candidate_stage(c,j,'00000000-0000-4000-8000-000000000011','Rejected','Screening','review'); RAISE EXCEPTION 'terminal rejected changed';
    EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  BEGIN INSERT INTO public.talent_candidate_review_events(application_id,actor_id,action,previous_value,updated_value,reason)
    VALUES(a,auth.uid(),'stage','"Screening"','"Hired"','bypass'); RAISE EXCEPTION 'direct write allowed';
    EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN UPDATE public.talent_applications SET status='Hired' WHERE id=a; RAISE EXCEPTION 'direct stage write allowed';
    EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN UPDATE public.talent_candidate_review_events SET reason='changed' WHERE application_id=a; RAISE EXCEPTION 'audit update allowed';
    EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN DELETE FROM public.talent_candidate_review_events WHERE application_id=a; RAISE EXCEPTION 'audit delete allowed';
    EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN PERFORM talent_private.lock_candidate_review_actor(); RAISE EXCEPTION 'private helper exposed';
    EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN PERFORM public.get_candidate_review('00000000-0000-4000-8000-000000000099',j,a,0); RAISE EXCEPTION 'cross-client read allowed';
    EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
  PERFORM set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
  PERFORM set_config('test.session','00000000-0000-4000-8000-000000000007',false);
  BEGIN PERFORM public.change_candidate_stage(c,j,a,'Screening','Under Review','cross tenant'); RAISE EXCEPTION 'cross-tenant write allowed';
    EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
  BEGIN PERFORM public.get_candidate_review(c,j,a,0); RAISE EXCEPTION 'cross-tenant read allowed';
    EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
  PERFORM set_config('test.session','00000000-0000-4000-8000-000000000099',false);
  BEGIN PERFORM public.get_candidate_review(c,j,a,0); RAISE EXCEPTION 'revoked session allowed';
    EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
INSERT INTO public.talent_application_assessments(id,application_id,assessment_result,generated_at)
 SELECT '00000000-0000-4000-8000-000000000009', application_id, assessment_result, generated_at + interval '1 second'
 FROM public.talent_application_assessments WHERE id='00000000-0000-4000-8000-000000000006';
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$ BEGIN
 BEGIN PERFORM public.override_candidate_score('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
  '00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000006','Python',70,NULL,60,'stale assessment');
  RAISE EXCEPTION 'stale assessment allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 IF jsonb_array_length(public.get_candidate_review('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
  '00000000-0000-4000-8000-000000000005',0)->'overrides') <> 0 THEN RAISE EXCEPTION 'old overrides applied to new assessment'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN
 IF (SELECT assessment_result->'competencies'->0->>'score' FROM public.talent_application_assessments WHERE id='00000000-0000-4000-8000-000000000006') <> '80'
    OR (SELECT assessment_result->'competencies'->0->'evidence'->0->>'quote' FROM public.talent_application_assessments WHERE id='00000000-0000-4000-8000-000000000006') <> 'fictional evidence'
    THEN RAISE EXCEPTION 'original AI data changed'; END IF;
END $$;
SELECT 'candidate review migration tests passed' AS result;
