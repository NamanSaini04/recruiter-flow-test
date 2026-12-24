-- Isolated development preview. It reports no stage score and does not derive
-- completion, rank candidates, mutate records or alter released snapshots.
CREATE TABLE talent_private.m9_score_preview_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton), enabled boolean NOT NULL DEFAULT false,
 hunt_enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.m9_score_preview_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.m9_score_preview_gate FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_score_availability_preview(p_client_id uuid,p_job_id uuid,p_items jsonb)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item jsonb; kind text; ident uuid; key text; seen text[] := ARRAY[]::text[];
 enabled boolean; hunt_enabled boolean; phase text; actor uuid; incarnation uuid; rev integer; weights jsonb;
 items jsonb := '[]'::jsonb; ordered record; configured boolean;
BEGIN
 -- A fixed transaction snapshot can predate Admin bootstrap. Do not serve a
 -- preview from repeatable-read/serializable transactions.
 IF current_setting('transaction_isolation') <> 'read committed' THEN
  RAISE SQLSTATE 'PT503' USING MESSAGE='Score preview unavailable.'; END IF;
 -- Reject malformed input before any candidate access. UUID casts below are
 -- guarded; JSONB itself cannot detect duplicate JSON object keys.
 IF p_client_id IS NULL OR p_job_id IS NULL OR p_client_id='00000000-0000-0000-0000-000000000000'::uuid
  OR p_job_id='00000000-0000-0000-0000-000000000000'::uuid OR p_items IS NULL
  OR jsonb_typeof(p_items)<>'array' OR pg_column_size(p_items)>4096 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid comparison selection.'; END IF;
 IF jsonb_array_length(p_items) NOT BETWEEN 2 AND 4 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid comparison selection.'; END IF;
 FOR item IN SELECT value FROM jsonb_array_elements(p_items) LOOP
  IF jsonb_typeof(item)<>'object' THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid comparison selection.'; END IF;
  IF (SELECT count(*) FROM jsonb_object_keys(item))<>2
   OR NOT(item ? 'kind' AND item ? 'id') OR jsonb_typeof(item->'kind')<>'string'
   OR jsonb_typeof(item->'id')<>'string' OR item->>'kind' NOT IN ('apply','hunt')
   OR item->>'id' !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid comparison selection.'; END IF;
  kind:=item->>'kind'; ident:=(item->>'id')::uuid; key:=kind||':'||ident::text;
  IF ident='00000000-0000-0000-0000-000000000000'::uuid OR key=ANY(seen) THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid comparison selection.'; END IF;
  seen:=array_append(seen,key);
 END LOOP;
 -- Lock both relevant cutover gates before the shared job advisory lock. NOWAIT
 -- avoids a wait cycle with an operator changing a gate in another transaction.
 SELECT g.enabled,g.hunt_enabled INTO enabled,hunt_enabled FROM talent_private.m9_score_preview_gate g WHERE singleton FOR SHARE NOWAIT;
 IF enabled IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Score preview unavailable.'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(p_items) AS x WHERE x->>'kind'='apply') THEN
  SELECT g.access_enabled,g.cutover INTO enabled,phase FROM talent_private.m9_apply_review_gate g WHERE singleton FOR SHARE NOWAIT;
  IF NOT FOUND OR phase NOT IN ('legacy','enforced') OR (phase='enforced' AND enabled IS DISTINCT FROM true) THEN
   RAISE SQLSTATE 'PT503' USING MESSAGE='Score preview unavailable.'; END IF;
 END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(p_items) AS x WHERE x->>'kind'='hunt') THEN
  -- Separate DB opt-in: a direct RPC cannot see the backend environment flag.
  IF hunt_enabled IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Score preview unavailable.'; END IF;
  SELECT g.access_enabled,g.cutover INTO enabled,phase FROM talent_private.m9_hunt_rpc_gate g WHERE singleton FOR SHARE NOWAIT;
  IF NOT FOUND OR phase NOT IN ('legacy','enforced') OR (phase='enforced' AND enabled IS DISTINCT FROM true) THEN
   RAISE SQLSTATE 'PT503' USING MESSAGE='Score preview unavailable.'; END IF;
 END IF;
 IF NOT pg_try_advisory_xact_lock(hashtextextended(p_job_id::text,734115)) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Score preview busy; retry.'; END IF;
 PERFORM talent_private.m9_stage_lock_gate();
 actor:=talent_private.m9_lock_actor();
 -- Do not expose candidate existence to registered Admins while global MFA
 -- remains unresolved. Serialize with database-owner bootstrap/offboarding.
 IF NOT pg_try_advisory_xact_lock(hashtextextended(actor::text,734111)) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Score preview busy; retry.'; END IF;
 IF EXISTS(SELECT 1 FROM talent_private.m9_admins WHERE user_id=actor) THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Score preview unavailable.'; END IF;
 -- Preserve the canonical cutover guards as well as this preview's stricter
 -- explicit recruiter grant and Admin-denial rules. Their row/advisory locks
 -- have already been taken above in a consistent order.
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(p_items) AS x WHERE x->>'kind'='apply') THEN
  PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id); END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(p_items) AS x WHERE x->>'kind'='hunt') THEN
  PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id); END IF;
 IF public.m9_access_check(p_client_id,p_job_id,'recruiter',NULL) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT404' USING MESSAGE='Score preview unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r JOIN public.talent_clients c ON c.id=r.client_id
  WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor
  AND c.owner_id=actor AND r.status='Active' FOR SHARE OF r,c NOWAIT;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Score preview unavailable.'; END IF;
 -- A legacy job may have no settings head to row-lock. Synchronize with
 -- explicit first initialization as well as updates; do not wait while
 -- holding the job, grant and candidate-related locks.
 IF NOT pg_try_advisory_xact_lock(hashtextextended(p_job_id::text,734121)) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Score preview busy; retry.'; END IF;
 -- Same order across requests, while the response retains selection order.
 FOR ordered IN SELECT value->>'kind' AS k,(value->>'id')::uuid AS id FROM jsonb_array_elements(p_items) ORDER BY 1,2 LOOP
  IF ordered.k='apply' THEN
   PERFORM 1 FROM public.talent_applications a WHERE a.id=ordered.id AND a.job_id=p_job_id FOR SHARE NOWAIT;
  ELSE
   PERFORM 1 FROM public.talent_hunt_candidates h WHERE h.id=ordered.id AND h.job_id=p_job_id FOR SHARE NOWAIT;
  END IF;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Score preview unavailable.'; END IF;
 END LOOP;
 SELECT h.incarnation_id,h.revision INTO incarnation,rev FROM talent_private.m9_stage_job_head h
  WHERE h.live_job_id=p_job_id AND h.job_id=p_job_id AND h.client_id=p_client_id FOR SHARE NOWAIT;
 configured:=FOUND;
 IF configured THEN
  SELECT v.weights INTO weights FROM talent_private.m9_stage_job_versions v
   WHERE v.incarnation_id=incarnation AND v.job_id=p_job_id AND v.client_id=p_client_id AND v.revision=rev;
  IF weights IS NULL OR talent_private.m9_stage_weights(weights) IS DISTINCT FROM weights THEN
   RAISE SQLSTATE 'PT503' USING MESSAGE='Score preview unavailable.'; END IF;
 END IF;
 SELECT jsonb_agg(jsonb_build_object('kind',x.value->>'kind','id',((x.value->>'id')::uuid)::text) ORDER BY x.ordinality)
  INTO items FROM jsonb_array_elements(p_items) WITH ORDINALITY x(value,ordinality);
 RETURN jsonb_build_object('client_id',p_client_id,'job_id',p_job_id,'configured',configured,
  'settings',CASE WHEN configured THEN jsonb_build_object('incarnation_id',incarnation,'revision',rev,'weights',weights) ELSE NULL END,
  'candidates',items);
EXCEPTION WHEN lock_not_available THEN
 RAISE SQLSTATE 'PT409' USING MESSAGE='Score preview busy; retry.';
END $$;
REVOKE ALL ON FUNCTION public.m9_score_availability_preview(uuid,uuid,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_score_availability_preview(uuid,uuid,jsonb) TO authenticated;
