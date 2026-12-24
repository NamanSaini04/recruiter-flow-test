-- Synthetic PostgreSQL assertions. No external provider or real data.
DO $$
DECLARE gate boolean; n integer; mock_id bigint; receipt jsonb; replay jsonb;
 client constant uuid:='10000000-0000-4000-8000-000000000001';
 job constant uuid:='10000000-0000-4000-8000-000000000002';
 owner constant uuid:='10000000-0000-4000-8000-000000000003';
 candidate constant uuid:='10000000-0000-4000-8000-000000000004';
 invite constant uuid:='10000000-0000-4000-8000-000000000005';
BEGIN
 SELECT enabled INTO gate FROM talent_private.m9_notification_dev_gate WHERE singleton;
 IF gate IS DISTINCT FROM false THEN RAISE EXCEPTION 'gate must default off'; END IF;
 IF has_table_privilege('anon','talent_private.m9_mock_notification_intents','SELECT')
  OR has_table_privilege('authenticated','talent_private.m9_mock_notification_intents','SELECT')
  OR has_table_privilege('service_role','talent_private.m9_mock_notification_intents','SELECT')
  OR has_table_privilege('service_role','talent_private.m9_mock_notification_intents','INSERT')
  OR has_table_privilege('authenticated','talent_private.m9_notification_dev_gate','UPDATE')
  OR has_table_privilege('service_role','talent_private.m9_notification_dev_gate','UPDATE')
  OR has_function_privilege('anon','public.m9_process_mock_notification(bigint,uuid)','EXECUTE')
  OR has_function_privilege('authenticated','public.m9_process_mock_notification(bigint,uuid)','EXECUTE')
  OR has_function_privilege('authenticated','public.m9_list_mock_notification_intents(integer)','EXECUTE')
  OR has_function_privilege('service_role','talent_private.m9_enqueue_mock_notification(text,uuid,uuid,uuid,uuid,uuid,text,uuid)','EXECUTE')
  OR NOT has_function_privilege('service_role','public.m9_process_mock_notification(bigint,uuid)','EXECUTE') THEN
  RAISE EXCEPTION 'notification privileges incorrect'; END IF;

 INSERT INTO public.talent_roles(id,client_id,owner_id) VALUES(job,client,owner);
 INSERT INTO talent_private.manager_access(id,client_id,job_id,owner_id) VALUES(invite,client,job,owner);
 INSERT INTO public.talent_applications(id,job_id) VALUES(candidate,job);
 INSERT INTO talent_private.interviews(id,client_id,job_id,owner_id,candidate_kind,candidate_id,status)
  VALUES('10000000-0000-4000-8000-000000000006',client,job,owner,'apply',candidate,'scheduled');
 INSERT INTO talent_private.manager_feedback(invitation_id,request_id,candidate_kind,candidate_id)
  VALUES(invite,'10000000-0000-4000-8000-000000000007','apply',candidate);
 IF EXISTS(SELECT 1 FROM talent_private.m9_mock_notification_intents) THEN RAISE EXCEPTION 'disabled queue wrote'; END IF;
 BEGIN PERFORM public.m9_list_mock_notification_intents(1); RAISE EXCEPTION 'disabled list allowed';
 EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 BEGIN PERFORM public.m9_process_mock_notification(1,'10000000-0000-4000-8000-000000000008'); RAISE EXCEPTION 'disabled process allowed';
 EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;

 UPDATE talent_private.m9_notification_dev_gate SET enabled=true WHERE singleton;
 -- Existing off-period rows are not replayed when the gate is enabled.
 IF EXISTS(SELECT 1 FROM talent_private.m9_mock_notification_intents) THEN RAISE EXCEPTION 'unexpected replay'; END IF;
 INSERT INTO public.talent_applications(id,job_id) VALUES('10000000-0000-4000-8000-000000000009',job);
 INSERT INTO talent_private.interviews(id,client_id,job_id,owner_id,candidate_kind,candidate_id,status)
  VALUES('10000000-0000-4000-8000-000000000010',client,job,owner,'apply',candidate,'scheduled');
 INSERT INTO talent_private.manager_feedback(invitation_id,request_id,candidate_kind,candidate_id)
  VALUES(invite,'10000000-0000-4000-8000-000000000011','apply',candidate);
 SELECT count(*) INTO n FROM talent_private.m9_mock_notification_intents;
 IF n<>3 OR (SELECT count(DISTINCT event_type) FROM talent_private.m9_mock_notification_intents)<>3 THEN
  RAISE EXCEPTION 'missing intended event'; END IF;
 IF EXISTS(SELECT 1 FROM talent_private.m9_mock_notification_intents WHERE client_id<>client OR job_id<>job OR owner_id<>owner) THEN
  RAISE EXCEPTION 'incorrect derived scope'; END IF;
 -- Replaying the same source is idempotent; a mismatched scope is rejected.
 PERFORM talent_private.m9_enqueue_mock_notification('new_applicant',job,'10000000-0000-4000-8000-000000000009',client,job,owner,'apply','10000000-0000-4000-8000-000000000009');
 IF (SELECT count(*) FROM talent_private.m9_mock_notification_intents)<>3 THEN RAISE EXCEPTION 'duplicate intent'; END IF;
 BEGIN
  PERFORM talent_private.m9_enqueue_mock_notification('new_applicant',job,'10000000-0000-4000-8000-000000000009',client,job,'10000000-0000-4000-8000-000000000099','apply','10000000-0000-4000-8000-000000000009');
  RAISE EXCEPTION 'conflicting event accepted';
 EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 -- A source mismatch aborts the whole enabled transaction, including the source row.
 BEGIN
  INSERT INTO talent_private.interviews(id,client_id,job_id,owner_id,candidate_kind,candidate_id,status)
   VALUES('10000000-0000-4000-8000-000000000012',client,job,'10000000-0000-4000-8000-000000000099','apply',candidate,'scheduled');
  RAISE EXCEPTION 'mismatched source accepted';
 EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 IF EXISTS(SELECT 1 FROM talent_private.interviews WHERE id='10000000-0000-4000-8000-000000000012') THEN RAISE EXCEPTION 'source write survived trigger failure'; END IF;
 INSERT INTO talent_private.manager_access(id,client_id,job_id,owner_id)
  VALUES('10000000-0000-4000-8000-000000000016',client,job,'10000000-0000-4000-8000-000000000099');
 BEGIN
  INSERT INTO talent_private.manager_feedback(invitation_id,request_id,candidate_kind,candidate_id)
   VALUES('10000000-0000-4000-8000-000000000016','10000000-0000-4000-8000-000000000017','apply',candidate);
  RAISE EXCEPTION 'mismatched manager scope accepted';
 EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 IF EXISTS(SELECT 1 FROM talent_private.manager_feedback WHERE request_id='10000000-0000-4000-8000-000000000017') THEN RAISE EXCEPTION 'mismatched feedback survived'; END IF;
 BEGIN
  INSERT INTO public.talent_applications(id,job_id) VALUES('10000000-0000-4000-8000-000000000013',job);
  RAISE SQLSTATE 'P0002';
 EXCEPTION WHEN SQLSTATE 'P0002' THEN NULL; END;
 IF EXISTS(SELECT 1 FROM talent_private.m9_mock_notification_intents WHERE candidate_id='10000000-0000-4000-8000-000000000013') THEN
  RAISE EXCEPTION 'intent survived rollback'; END IF;
 BEGIN PERFORM public.m9_list_mock_notification_intents(51); RAISE EXCEPTION 'unbounded listing allowed';
 EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;

 SELECT id INTO mock_id FROM talent_private.m9_mock_notification_intents WHERE event_type='new_applicant';
 receipt:=public.m9_process_mock_notification(mock_id,'10000000-0000-4000-8000-000000000014');
 replay:=public.m9_process_mock_notification(mock_id,'10000000-0000-4000-8000-000000000014');
 IF receipt IS DISTINCT FROM replay OR receipt->>'state'<>'mock_processed' THEN RAISE EXCEPTION 'mock retry changed receipt'; END IF;
 BEGIN PERFORM public.m9_process_mock_notification(mock_id,'10000000-0000-4000-8000-000000000015'); RAISE EXCEPTION 'second mock request accepted';
 EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
 UPDATE talent_private.m9_notification_dev_gate SET enabled=false WHERE singleton;
 BEGIN PERFORM public.m9_process_mock_notification(mock_id,'10000000-0000-4000-8000-000000000014'); RAISE EXCEPTION 'disabled retry allowed';
 EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
 RAISE NOTICE 'PASS: default-off, scope, privacy, atomicity, idempotency and mock-only checks';
END $$;
