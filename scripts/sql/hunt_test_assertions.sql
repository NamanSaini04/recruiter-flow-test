-- Only for the disposable candidate_review_test database and synthetic fixture.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'candidate_review_test' THEN RAISE EXCEPTION 'Disposable test database required'; END IF; END $$;
DO $$ BEGIN
 IF NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.talent_hunt_candidates'::regclass)
 OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid='public.talent_hunt_events'::regclass)
 OR has_table_privilege('authenticated','public.talent_hunt_candidates','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','public.talent_hunt_events','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('service_role','public.talent_hunt_events','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('authenticated','talent_private.hunt_search_quota','SELECT,INSERT,UPDATE,DELETE')
 OR has_table_privilege('service_role','talent_private.hunt_search_quota','SELECT,INSERT,UPDATE,DELETE')
 OR has_function_privilege('anon','public.consume_hunt_search_quota(uuid,uuid)','EXECUTE')
 OR has_function_privilege('service_role','public.consume_hunt_search_quota(uuid,uuid)','EXECUTE')
 OR NOT has_function_privilege('authenticated','public.consume_hunt_search_quota(uuid,uuid)','EXECUTE')
 OR has_function_privilege('anon','public.save_hunt_candidate(uuid,uuid,text,text)','EXECUTE')
 THEN RAISE EXCEPTION 'HUNT permission check failed'; END IF;
END $$;
INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES
 ('00000000-0000-4000-8000-000000000012','00000000-0000-4000-8000-000000000013','00000000-0000-4000-8000-000000000008','Active');
INSERT INTO public.talent_applications(id,job_id) VALUES
 ('00000000-0000-4000-8000-000000000014','00000000-0000-4000-8000-000000000012');
SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
DO $$
DECLARE c uuid := '00000000-0000-4000-8000-000000000004'; j uuid := '00000000-0000-4000-8000-000000000003';
        a uuid := '00000000-0000-4000-8000-000000000005'; x uuid; first_result jsonb; again jsonb; history jsonb;
BEGIN
 BEGIN PERFORM public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-invalid/','person@example.test'); RAISE EXCEPTION 'contact details accepted as title'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-invalid/',U&'\00A0'); RAISE EXCEPTION 'blank title accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-invalid/',U&'Name\202Eofficer'); RAISE EXCEPTION 'bidi title accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-invalid/',U&'Name\+01BCA0officer'); RAISE EXCEPTION 'supplementary format title accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 first_result := public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-person/','Fictional Person - Engineer');
 x := (first_result->'candidate'->>'id')::uuid;
 IF (first_result->>'created')::boolean IS NOT TRUE OR first_result->'candidate'->>'status'<>'Hunted'
    OR first_result->'candidate'->>'source_provider'<>'recruiter_submitted' THEN RAISE EXCEPTION 'save failed'; END IF;
 again := public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-person/','Changed title');
 IF (again->>'created')::boolean IS NOT FALSE OR (again->'candidate'->>'id')::uuid <> x
    OR again->'candidate'->>'source_title'<>'Fictional Person - Engineer' THEN RAISE EXCEPTION 'duplicate changed record'; END IF;
 IF jsonb_array_length(public.list_hunt_candidates(c,j,0)->'candidates')<>1 THEN RAISE EXCEPTION 'list failed'; END IF;
 PERFORM set_config('test.hunt_id',x::text,false);
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Hunted','Interview','Skip'); RAISE EXCEPTION 'invalid transition allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Hunted','Under Review',U&'\00A0'); RAISE EXCEPTION 'blank reason allowed'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Hunted','Under Review',U&'\202E'); RAISE EXCEPTION 'invisible reason allowed'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Hunted','Under Review',U&'Reason\2066'); RAISE EXCEPTION 'bidi reason allowed'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 PERFORM public.change_hunt_stage(c,j,x,'Hunted','Under Review','Fictional review');
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Hunted','Rejected','Stale'); RAISE EXCEPTION 'stale transition allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,gen_random_uuid(),'Wrong application',true); RAISE EXCEPTION 'wrong application allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,'00000000-0000-4000-8000-000000000014','Other job',true); RAISE EXCEPTION 'cross-job application allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,a,'Unconfirmed',false); RAISE EXCEPTION 'unconfirmed identity allowed'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,a,'Unconfirmed',NULL); RAISE EXCEPTION 'null identity confirmation allowed'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,a,U&'\202E',true); RAISE EXCEPTION 'invisible link reason allowed'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 PERFORM public.link_hunt_application(c,j,x,NULL,0,a,'Confirmed fictional match',true);
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,NULL,'Stale link',false); RAISE EXCEPTION 'stale link allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 history := public.get_hunt_history(c,j,x,0);
 IF jsonb_array_length(history->'events')<>2 OR history->'events'->0->>'action'<>'link_application'
    OR history->'events'->0->>'updated_value'<>a::text OR history->'events'->1->>'previous_value'<>'Hunted'
    OR history->'events'->1->>'updated_value'<>'Under Review' OR history->'events'->1->>'reason'<>'Fictional review'
    OR history->'events'->1->>'actor_id'<>'00000000-0000-4000-8000-000000000002' OR history->'events'->1->>'created_at' IS NULL
    THEN RAISE EXCEPTION 'audit history invalid'; END IF;
 PERFORM public.link_hunt_application(c,j,x,a,1,NULL,'Remove link',false);
 PERFORM public.link_hunt_application(c,j,x,NULL,2,a,'Relink',true);
 BEGIN PERFORM public.link_hunt_application(c,j,x,a,1,NULL,'Stale ABA link',false); RAISE EXCEPTION 'ABA link allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 BEGIN PERFORM * FROM public.talent_hunt_events; RAISE EXCEPTION 'direct event read allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN UPDATE public.talent_hunt_candidates SET status='Hired' WHERE id=x; RAISE EXCEPTION 'direct candidate update allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
DO $$ DECLARE c uuid := '00000000-0000-4000-8000-000000000004'; j uuid := '00000000-0000-4000-8000-000000000003'; x uuid := current_setting('test.hunt_id')::uuid;
BEGIN
 BEGIN PERFORM public.list_hunt_candidates(c,j,0); RAISE EXCEPTION 'cross-owner list allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Under Review','Interview','Denied'); RAISE EXCEPTION 'cross-owner stage allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.link_hunt_application(c,j,x,NULL,0,NULL,'Denied',false); RAISE EXCEPTION 'cross-owner link allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000099',false);
DO $$ BEGIN
 BEGIN PERFORM public.list_hunt_candidates('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',0); RAISE EXCEPTION 'revoked session allowed'; EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
RESET ROLE;
ALTER TABLE public.talent_hunt_events ADD CONSTRAINT fixture_audit_failure CHECK (reason <> 'force rollback');
SET ROLE authenticated;
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
DO $$ DECLARE c uuid := '00000000-0000-4000-8000-000000000004'; j uuid := '00000000-0000-4000-8000-000000000003'; x uuid := current_setting('test.hunt_id')::uuid; a uuid := '00000000-0000-4000-8000-000000000005';
BEGIN
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Under Review','Interview','force rollback'); RAISE EXCEPTION 'audit failure not triggered'; EXCEPTION WHEN check_violation THEN NULL; END;
 IF public.list_hunt_candidates(c,j,0)->'candidates'->0->>'status'<>'Under Review' THEN RAISE EXCEPTION 'stage changed without audit'; END IF;
 BEGIN PERFORM public.link_hunt_application(c,j,x,a,3,NULL,'force rollback',false); RAISE EXCEPTION 'link audit failure not triggered'; EXCEPTION WHEN check_violation THEN NULL; END;
 IF public.list_hunt_candidates(c,j,0)->'candidates'->0->>'linked_application_id'<>a::text
    OR (public.list_hunt_candidates(c,j,0)->'candidates'->0->>'link_revision')::integer<>3 THEN RAISE EXCEPTION 'link changed without audit'; END IF;
 PERFORM public.change_hunt_stage(c,j,x,'Under Review','Interview','Interview scheduled');
 PERFORM public.change_hunt_stage(c,j,x,'Interview','Shortlist','Selected');
 PERFORM public.change_hunt_stage(c,j,x,'Shortlist','Offer','Offer approved');
 PERFORM public.change_hunt_stage(c,j,x,'Offer','Hired','Accepted');
 BEGIN PERFORM public.change_hunt_stage(c,j,x,'Hired','Rejected','Terminal'); RAISE EXCEPTION 'terminal transition allowed'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
ALTER TABLE public.talent_hunt_events DROP CONSTRAINT fixture_audit_failure;
-- Each authenticated actor has a separate budget; the global budget applies
-- even to an actor who has not exhausted theirs. All data is synthetic.
SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
DO $$ DECLARE retry integer; BEGIN
 FOR i IN 1..5 LOOP
   IF public.consume_hunt_search_quota('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003') <> 0
   THEN RAISE EXCEPTION 'allowed actor quota denied'; END IF;
 END LOOP;
 retry := public.consume_hunt_search_quota('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003');
 IF retry NOT BETWEEN 1 AND 60 THEN RAISE EXCEPTION 'actor quota not enforced'; END IF;
 BEGIN PERFORM public.consume_hunt_search_quota('00000000-0000-4000-8000-000000000013','00000000-0000-4000-8000-000000000012'); RAISE EXCEPTION 'cross-owner quota allowed'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
DO $$ BEGIN
 IF public.consume_hunt_search_quota('00000000-0000-4000-8000-000000000013','00000000-0000-4000-8000-000000000012') <> 0
 THEN RAISE EXCEPTION 'second actor inherited first actor quota'; END IF;
 BEGIN PERFORM * FROM talent_private.hunt_search_quota; RAISE EXCEPTION 'direct quota access allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
RESET ROLE;
INSERT INTO talent_private.hunt_search_quota(actor_id,reserved_at)
 SELECT gen_random_uuid(),clock_timestamp() FROM generate_series(1,24);
DO $$ BEGIN IF (SELECT count(*) FROM talent_private.hunt_search_quota) <> 30 THEN RAISE EXCEPTION 'quota fixture invalid'; END IF; END $$;
SET ROLE authenticated;
DO $$ DECLARE retry integer; BEGIN
 retry := public.consume_hunt_search_quota('00000000-0000-4000-8000-000000000013','00000000-0000-4000-8000-000000000012');
 IF retry NOT BETWEEN 1 AND 60 THEN RAISE EXCEPTION 'global quota not enforced'; END IF;
END $$;
RESET ROLE;
UPDATE talent_private.hunt_search_quota SET reserved_at=clock_timestamp() - interval '61 seconds';
SET ROLE authenticated;
DO $$ BEGIN
 IF public.consume_hunt_search_quota('00000000-0000-4000-8000-000000000013','00000000-0000-4000-8000-000000000012') <> 0
 THEN RAISE EXCEPTION 'expired quota not released'; END IF;
END $$;
RESET ROLE;
DO $$ BEGIN IF (SELECT count(*) FROM talent_private.hunt_search_quota) <> 1 THEN RAISE EXCEPTION 'expired quota not pruned'; END IF; END $$;
DELETE FROM talent_private.hunt_search_quota;
SELECT 'HUNT isolated migration authorization and transaction checks passed' AS result;
