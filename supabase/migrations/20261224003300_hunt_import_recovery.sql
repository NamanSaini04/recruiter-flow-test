-- Separate, default-off recoverable import. The existing atomic RPC is unchanged.
CREATE TABLE talent_private.hunt_recovery_batches (
 job_id uuid NOT NULL, client_id uuid NOT NULL, actor_id uuid NOT NULL, request_id uuid NOT NULL,
 payload_sha256 text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job_id,request_id)
);
CREATE TABLE talent_private.hunt_recovery_items (
 job_id uuid NOT NULL, request_id uuid NOT NULL, ordinal integer NOT NULL CHECK(ordinal BETWEEN 1 AND 50),
 source_url text NOT NULL, source_title text NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','processing','successful','duplicate','failed')),
 candidate_id uuid, attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 100),
 last_operation uuid, error_code text CHECK(error_code IS NULL OR error_code='invalid_profile'),
 PRIMARY KEY(job_id,request_id,ordinal), UNIQUE(job_id,request_id,source_url),
 FOREIGN KEY(job_id,request_id) REFERENCES talent_private.hunt_recovery_batches(job_id,request_id) ON DELETE RESTRICT,
 CHECK ((status IN ('successful','duplicate')) = (candidate_id IS NOT NULL)),
 CHECK ((status='failed') = (error_code IS NOT NULL))
);
CREATE TABLE talent_private.hunt_recovery_events (
 job_id uuid NOT NULL, request_id uuid NOT NULL, ordinal integer NOT NULL, attempt integer NOT NULL,
 operation_id uuid NOT NULL, actor_id uuid NOT NULL, outcome text NOT NULL CHECK(outcome IN ('successful','duplicate','failed')),
 occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(job_id,request_id,ordinal,attempt), UNIQUE(job_id,request_id,operation_id),
 FOREIGN KEY(job_id,request_id,ordinal) REFERENCES talent_private.hunt_recovery_items(job_id,request_id,ordinal) ON DELETE RESTRICT
);
REVOKE ALL ON talent_private.hunt_recovery_batches,talent_private.hunt_recovery_items,talent_private.hunt_recovery_events FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.hunt_recovery_view(p_job uuid,p_request uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('request_id',b.request_id,'created_at',b.created_at,'items',
   COALESCE((SELECT jsonb_agg(jsonb_build_object('ordinal',i.ordinal,'source_url',i.source_url,'source_title',i.source_title,
    'status',i.status,'candidate_id',i.candidate_id,'attempt',i.attempt,'error_code',i.error_code) ORDER BY i.ordinal)
    FROM talent_private.hunt_recovery_items i WHERE i.job_id=b.job_id AND i.request_id=b.request_id),'[]'::jsonb))
 FROM talent_private.hunt_recovery_batches b WHERE b.job_id=p_job AND b.request_id=p_request
$$;
REVOKE ALL ON FUNCTION talent_private.hunt_recovery_view(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.start_hunt_recovery(p_client_id uuid,p_job_id uuid,p_request_id uuid,p_items jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; existing talent_private.hunt_recovery_batches%ROWTYPE; digest text; item jsonb; n integer := 0;
BEGIN
 actor:=talent_private.lock_hunt_import(p_client_id,p_job_id);
 IF p_request_id IS NULL OR p_items IS NULL OR jsonb_typeof(p_items)<>'array' THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid import.'; END IF;
 IF jsonb_array_length(p_items) NOT BETWEEN 1 AND 50 OR octet_length(p_items::text)>65536 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid import.'; END IF;
 IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_items) x(v) WHERE CASE WHEN jsonb_typeof(v)='object' THEN
  jsonb_typeof(v->'source_url') IS DISTINCT FROM 'string' OR jsonb_typeof(v->'source_title') IS DISTINCT FROM 'string'
  OR (SELECT count(*) FROM jsonb_object_keys(v))<>2 OR (v->>'source_url') !~ '^https://www\.linkedin\.com/in/[a-z0-9][a-z0-9_-]{0,99}/$'
  OR char_length(v->>'source_title') NOT BETWEEN 1 AND 200 OR (v->>'source_title') <> btrim(v->>'source_title')
  OR left(v->>'source_title',1) IN ('=','+','-','@') OR (v->>'source_title') ~ '[@]' OR talent_private.hunt_has_forbidden_controls(v->>'source_title')
  OR (v->>'source_title') !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]' ELSE true END) THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid import.'; END IF;
 IF (SELECT count(DISTINCT v->>'source_url') FROM jsonb_array_elements(p_items) x(v))<>jsonb_array_length(p_items) THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Duplicate profiles.'; END IF;
 digest:=encode(sha256(convert_to(p_items::text,'UTF8')),'hex');
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,847129));
 SELECT * INTO existing FROM talent_private.hunt_recovery_batches WHERE job_id=p_job_id AND request_id=p_request_id;
 IF FOUND THEN
   IF existing.actor_id IS DISTINCT FROM actor OR existing.client_id IS DISTINCT FROM p_client_id OR existing.payload_sha256 IS DISTINCT FROM digest THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Import request differs.'; END IF;
   RETURN talent_private.hunt_recovery_view(p_job_id,p_request_id);
 END IF;
 IF (SELECT count(*) FROM talent_private.hunt_recovery_batches WHERE job_id=p_job_id)>=100 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Import history capacity reached.'; END IF;
 INSERT INTO talent_private.hunt_recovery_batches(job_id,client_id,actor_id,request_id,payload_sha256) VALUES(p_job_id,p_client_id,actor,p_request_id,digest);
 FOR item IN SELECT v FROM jsonb_array_elements(p_items) x(v) LOOP
   n:=n+1; INSERT INTO talent_private.hunt_recovery_items(job_id,request_id,ordinal,source_url,source_title) VALUES(p_job_id,p_request_id,n,item->>'source_url',item->>'source_title');
 END LOOP;
 RETURN talent_private.hunt_recovery_view(p_job_id,p_request_id);
END $$;

CREATE FUNCTION public.list_hunt_recovery(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; records jsonb; more boolean;
BEGIN
 actor:=talent_private.lock_hunt_import(p_client_id,p_job_id);
 IF p_offset IS NULL OR p_offset < 0 OR p_offset > 100 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
 SELECT COALESCE(jsonb_agg(talent_private.hunt_recovery_view(p_job_id,x.request_id) ORDER BY x.created_at DESC,x.request_id DESC),'[]'::jsonb) INTO records
 FROM (SELECT request_id,created_at FROM talent_private.hunt_recovery_batches WHERE job_id=p_job_id AND client_id=p_client_id AND actor_id=actor ORDER BY created_at DESC,request_id DESC LIMIT 25 OFFSET p_offset) x;
 SELECT EXISTS(SELECT 1 FROM talent_private.hunt_recovery_batches WHERE job_id=p_job_id AND client_id=p_client_id AND actor_id=actor ORDER BY created_at DESC,request_id DESC OFFSET p_offset+25 LIMIT 1) INTO more;
 RETURN jsonb_build_object('batches',records,'has_more',more);
END $$;

CREATE FUNCTION public.process_hunt_recovery_item(p_client_id uuid,p_job_id uuid,p_request_id uuid,p_ordinal integer,p_expected_attempt integer,p_operation uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; rowitem talent_private.hunt_recovery_items%ROWTYPE; saved jsonb;
BEGIN
 actor:=talent_private.lock_hunt_import(p_client_id,p_job_id);
 IF p_operation IS NULL OR p_ordinal IS NULL OR p_expected_attempt IS NULL OR p_expected_attempt<0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid request.'; END IF;
 PERFORM 1 FROM talent_private.hunt_recovery_batches WHERE job_id=p_job_id AND client_id=p_client_id AND request_id=p_request_id AND actor_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Import unavailable.'; END IF;
 SELECT * INTO rowitem FROM talent_private.hunt_recovery_items WHERE job_id=p_job_id AND request_id=p_request_id AND ordinal=p_ordinal FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Import unavailable.'; END IF;
 IF rowitem.last_operation=p_operation THEN
   IF rowitem.attempt<>p_expected_attempt+1 THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Import operation differs.'; END IF;
   RETURN talent_private.hunt_recovery_view(p_job_id,p_request_id);
 END IF;
 IF EXISTS(SELECT 1 FROM talent_private.hunt_recovery_events WHERE job_id=p_job_id AND request_id=p_request_id AND operation_id=p_operation) THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Import operation differs.'; END IF;
 IF rowitem.status NOT IN ('pending','failed') OR rowitem.attempt<>p_expected_attempt OR rowitem.attempt>=100 THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Import item changed.'; END IF;
 UPDATE talent_private.hunt_recovery_items SET status='processing',error_code=NULL WHERE job_id=p_job_id AND request_id=p_request_id AND ordinal=p_ordinal;
 BEGIN
   saved:=talent_private.save_hunt_candidate(p_client_id,p_job_id,rowitem.source_url,rowitem.source_title);
   UPDATE talent_private.hunt_recovery_items SET status=CASE WHEN (saved->>'created')::boolean THEN 'successful' ELSE 'duplicate' END,
    candidate_id=(saved->'candidate'->>'id')::uuid,attempt=attempt+1,last_operation=p_operation
   WHERE job_id=p_job_id AND request_id=p_request_id AND ordinal=p_ordinal;
 EXCEPTION WHEN SQLSTATE 'PT422' THEN
   UPDATE talent_private.hunt_recovery_items SET status='failed',error_code='invalid_profile',attempt=attempt+1,last_operation=p_operation
   WHERE job_id=p_job_id AND request_id=p_request_id AND ordinal=p_ordinal;
 END;
 INSERT INTO talent_private.hunt_recovery_events(job_id,request_id,ordinal,attempt,operation_id,actor_id,outcome)
 SELECT job_id,request_id,ordinal,attempt,p_operation,actor,status FROM talent_private.hunt_recovery_items
 WHERE job_id=p_job_id AND request_id=p_request_id AND ordinal=p_ordinal;
 RETURN talent_private.hunt_recovery_view(p_job_id,p_request_id);
END $$;
REVOKE ALL ON FUNCTION public.start_hunt_recovery(uuid,uuid,uuid,jsonb),public.list_hunt_recovery(uuid,uuid,integer),public.process_hunt_recovery_item(uuid,uuid,uuid,integer,integer,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.start_hunt_recovery(uuid,uuid,uuid,jsonb),public.list_hunt_recovery(uuid,uuid,integer),public.process_hunt_recovery_item(uuid,uuid,uuid,integer,integer,uuid) TO authenticated;
