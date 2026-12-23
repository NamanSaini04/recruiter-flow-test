-- Run only in the rolled-back, fictional full-Supabase fixture documented in
-- docs/HUNT_LOCAL_SUPABASE_VERIFICATION.md, after assessment_context_rpc_smoke.sql.
-- This uses database-simulated claims; it does not exercise GoTrue or HTTP.
SET LOCAL ROLE authenticated;
DO $$
DECLARE
  f jsonb := current_setting('assessment_test.fixture')::jsonb;
  c uuid := (f->>'client_id')::uuid;
  j uuid := (f->>'job_id')::uuid;
  a uuid := (f->>'application_id')::uuid;
  h uuid;
  first_result jsonb;
  again jsonb;
  history jsonb;
  retry_seconds integer;
BEGIN
  PERFORM set_config('request.jwt.claim.sub', '', true);
  PERFORM set_config('request.jwt.claims', (f->'owner_claims')::text, true);
  FOR i IN 1..5 LOOP
    IF public.consume_hunt_search_quota(c,j) <> 0 THEN
      RAISE EXCEPTION 'Owner search quota unexpectedly denied';
    END IF;
  END LOOP;
  retry_seconds := public.consume_hunt_search_quota(c,j);
  IF retry_seconds NOT BETWEEN 1 AND 60 THEN
    RAISE EXCEPTION 'Owner search quota was not enforced';
  END IF;
  first_result := public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-supabase/','Fictional engineer');
  again := public.save_hunt_candidate(c,j,'https://www.linkedin.com/in/fictional-supabase/','Fictional engineer');
  h := (first_result->'candidate'->>'id')::uuid;
  IF first_result->>'created' <> 'true' OR again->>'created' <> 'false'
     OR h IS DISTINCT FROM (again->'candidate'->>'id')::uuid
     OR first_result->'candidate'->>'source_provider' <> 'recruiter_submitted' THEN
    RAISE EXCEPTION 'HUNT save, duplicate or provenance failed';
  END IF;
  BEGIN
    PERFORM public.link_hunt_application(c,j,h,NULL,0,a,'Fictional match',false);
    RAISE EXCEPTION 'Unconfirmed identity link accepted';
  EXCEPTION WHEN SQLSTATE 'PT422' THEN NULL; END;
  PERFORM public.change_hunt_stage(c,j,h,'Hunted','Under Review','Fictional review');
  PERFORM public.link_hunt_application(c,j,h,NULL,0,a,'Fictional identity assertion',true);
  BEGIN
    PERFORM public.link_hunt_application(c,j,h,NULL,0,a,'Stale fictional assertion',true);
    RAISE EXCEPTION 'Stale identity link accepted';
  EXCEPTION WHEN SQLSTATE 'PT409' THEN NULL; END;
  history := public.get_hunt_history(c,j,h,0);
  IF jsonb_array_length(history->'events') <> 2 THEN
    RAISE EXCEPTION 'HUNT history missing';
  END IF;
  PERFORM public.get_application_assessment_context(c,j,a);
  BEGIN
    PERFORM * FROM public.talent_hunt_events;
    RAISE EXCEPTION 'Direct HUNT audit read accepted';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN
    UPDATE public.talent_hunt_candidates SET status='Hired' WHERE id=h;
    RAISE EXCEPTION 'Direct HUNT candidate update accepted';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  PERFORM set_config('request.jwt.claims', (f->'outsider_claims')::text, true);
  BEGIN
    PERFORM public.list_hunt_candidates(c,j,0);
    RAISE EXCEPTION 'Cross-owner HUNT listing accepted';
  EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
  BEGIN
    PERFORM public.consume_hunt_search_quota(c,j);
    RAISE EXCEPTION 'Cross-owner search quota accepted';
  EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
  BEGIN
    PERFORM public.get_application_assessment_context(c,j,a);
    RAISE EXCEPTION 'Cross-owner assessment access accepted';
  EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
  PERFORM set_config('request.jwt.claims', (f->'revoked_claims')::text, true);
  BEGIN
    PERFORM public.list_hunt_candidates(c,j,0);
    RAISE EXCEPTION 'Revoked session accepted';
  EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
  RAISE NOTICE 'PASS: full-schema HUNT duplicate, identity, stage, audit and isolation checks';
END $$;
RESET ROLE;
SET LOCAL ROLE anon;
DO $$ BEGIN
  BEGIN
    PERFORM public.list_hunt_candidates(NULL,NULL,0);
    RAISE EXCEPTION 'Anonymous HUNT RPC accepted';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN
    PERFORM public.consume_hunt_search_quota(NULL,NULL);
    RAISE EXCEPTION 'Anonymous search quota accepted';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  RAISE NOTICE 'PASS: anonymous HUNT RPC denied';
END $$;
RESET ROLE;
