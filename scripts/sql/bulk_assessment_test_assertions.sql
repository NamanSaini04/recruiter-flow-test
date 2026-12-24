-- Fictional synthetic test only; run after the two bulk migrations in isolated DB.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'bulk_assessment_test' THEN RAISE EXCEPTION 'Disposable DB required'; END IF; END $$;
DO $$ BEGIN
 IF has_table_privilege('authenticated','talent_private.bulk_assessment_fixtures','SELECT') OR
    has_table_privilege('service_role','talent_private.bulk_assessment_fixtures','INSERT') OR
    has_table_privilege('service_role','talent_private.bulk_assessment_dev_gate','UPDATE') OR
    has_function_privilege('authenticated','public.claim_bulk_assessment(uuid)','EXECUTE') OR
    has_function_privilege('anon','public.create_bulk_assessment(uuid,uuid,uuid,jsonb)','EXECUTE') THEN
   RAISE EXCEPTION 'Bulk permissions unsafe'; END IF;
END $$;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
SET ROLE authenticated;
DO $$ BEGIN
 PERFORM public.create_bulk_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '10000000-0000-4000-8000-000000000001','[{"kind":"hunt","candidate_id":"00000000-0000-4000-8000-000000000101"}]');
 RAISE EXCEPTION 'Gate unexpectedly open'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END $$;
RESET ROLE;
UPDATE talent_private.assessment_dev_gate SET enabled=true;
-- Migration 003 sets readiness but not the enabled gate.
SET ROLE authenticated;
DO $$ BEGIN
 PERFORM public.create_bulk_assessment('00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',
 '10000000-0000-4000-8000-000000000001','[{"kind":"hunt","candidate_id":"00000000-0000-4000-8000-000000000101"}]');
 RAISE EXCEPTION 'Bulk gate unexpectedly open'; EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END $$;
RESET ROLE;
UPDATE talent_private.bulk_assessment_dev_gate SET enabled=true;
INSERT INTO public.talent_hunt_candidates(id,job_id,source_title)
SELECT ('00000000-0000-4000-8000-'||lpad(i::text,12,'0'))::uuid,'00000000-0000-4000-8000-000000000003','Fictional candidate'
FROM generate_series(101,201) i;
INSERT INTO talent_private.bulk_assessment_fixtures(kind,candidate_id,job_id,source_snapshot,context_snapshot,evidence_text,mock_draft,expected_result)
SELECT 'hunt',c.id,c.job_id,to_jsonb(c),to_jsonb(r),'Fictional SQL evidence',
 '{"competencies":[{"competency_name":"SQL","score":50,"evidence_ids":["e1"],"rationale":"Fictional","missing_evidence":[]}]}'::jsonb,
 '{"competencies":[{"competency_name":"SQL","score":50,"evidence":[],"rationale":"Fictional","missing_evidence":[]}]}'::jsonb
FROM public.talent_hunt_candidates c JOIN public.talent_roles r ON r.id=c.job_id;
SET ROLE authenticated;
-- The request is permanent, ordered and exactly bound; batches of all four sizes.
DO $$
DECLARE size integer; items jsonb; result jsonb; batch uuid; client uuid:='00000000-0000-4000-8000-000000000004';
 job uuid:='00000000-0000-4000-8000-000000000003';
BEGIN
 FOREACH size IN ARRAY ARRAY[10,25,50,100] LOOP
  batch:=('10000000-0000-4000-8000-'||lpad(size::text,12,'0'))::uuid;
  SELECT jsonb_agg(jsonb_build_object('kind','hunt','candidate_id',('00000000-0000-4000-8000-'||lpad(i::text,12,'0'))::uuid) ORDER BY i)
    INTO items FROM generate_series(101,100+size) i;
  result:=public.create_bulk_assessment(client,job,batch,items);
  IF result->>'state'<>'pending' OR jsonb_array_length(result->'items')<>size THEN RAISE EXCEPTION 'Incorrect batch size %',size; END IF;
  IF public.create_bulk_assessment(client,job,batch,items)->>'id'<>batch::text THEN RAISE EXCEPTION 'Idempotency failed'; END IF;
  BEGIN PERFORM public.create_bulk_assessment(client,job,batch,'[]'); RAISE EXCEPTION 'Invalid payload accepted';
    EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
  PERFORM public.cancel_bulk_assessment(client,job,batch);
 END LOOP;
 SELECT jsonb_agg(jsonb_build_object('kind','hunt','candidate_id',('00000000-0000-4000-8000-'||lpad(i::text,12,'0'))::uuid) ORDER BY i)
    INTO items FROM generate_series(101,201) i;
 BEGIN PERFORM public.create_bulk_assessment(client,job,'10000000-0000-4000-8000-000000000101',items);
   RAISE EXCEPTION '101 accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 items:=jsonb_build_array(items->0,items->0);
 BEGIN PERFORM public.create_bulk_assessment(client,job,'10000000-0000-4000-8000-000000000102',items);
   RAISE EXCEPTION 'duplicate accepted'; EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
 items:=jsonb_build_array(items->0,jsonb_build_object('kind','hunt','candidate_id','aaaaaaaa-0000-4000-8000-000000000001'));
 BEGIN PERFORM public.create_bulk_assessment(client,job,'10000000-0000-4000-8000-000000000103',items);
   RAISE EXCEPTION 'unregistered fixture accepted'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 BEGIN PERFORM public.get_bulk_assessment(client,job,'10000000-0000-4000-8000-000000000103');
   RAISE EXCEPTION 'ineligible batch was not rolled back'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
 result:=public.reconcile_bulk_assessment(client,job,'10000000-0000-4000-8000-000000000104');
 IF result->>'state'<>'cancelled' THEN RAISE EXCEPTION 'tombstone failed'; END IF;
 BEGIN PERFORM public.create_bulk_assessment(client,job,'10000000-0000-4000-8000-000000000104',jsonb_build_array(items->0));
   RAISE EXCEPTION 'late request accepted'; EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
END $$;
RESET ROLE;
