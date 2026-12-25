-- Per-candidate outcome for new atomic HUNT imports. Historical batches are not backfilled.
CREATE TABLE talent_private.hunt_import_batch_items (
 job_id uuid NOT NULL, request_id uuid NOT NULL, ordinal integer NOT NULL CHECK (ordinal BETWEEN 1 AND 50),
 candidate_id uuid NOT NULL, created boolean NOT NULL,
 PRIMARY KEY(job_id,request_id,ordinal),
 UNIQUE(job_id,request_id,candidate_id),
 FOREIGN KEY(job_id,request_id) REFERENCES talent_private.hunt_import_batches(job_id,request_id) DEFERRABLE INITIALLY DEFERRED
);
REVOKE ALL ON talent_private.hunt_import_batch_items FROM PUBLIC,anon,authenticated,service_role;

CREATE OR REPLACE FUNCTION public.import_hunt_candidates(p_client_id uuid,p_job_id uuid,p_request_id uuid,p_items jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; existing talent_private.hunt_import_batches%ROWTYPE; item jsonb; saved jsonb;
        created integer := 0; duplicates integer := 0; count_items integer; ordinal integer := 0;
BEGIN
 actor := talent_private.lock_hunt_import(p_client_id,p_job_id);
 IF p_request_id IS NULL OR p_items IS NULL OR jsonb_typeof(p_items) <> 'array' THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid import.';
 END IF;
 count_items := jsonb_array_length(p_items);
 IF count_items NOT BETWEEN 1 AND 50 OR octet_length(p_items::text) > 65536 THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid import.';
 END IF;
 IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_items) AS x(v)
            WHERE CASE WHEN jsonb_typeof(v) = 'object' THEN
                jsonb_typeof(v->'source_url') IS DISTINCT FROM 'string'
                OR jsonb_typeof(v->'source_title') IS DISTINCT FROM 'string'
                OR (SELECT count(*) FROM jsonb_object_keys(v)) <> 2
              ELSE true END) THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid import.';
 END IF;
 IF (SELECT count(DISTINCT v->>'source_url') FROM jsonb_array_elements(p_items) AS x(v)) <> count_items THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Duplicate profiles in import.';
 END IF;
 -- Serialize competing imports for this job, including request-id replay.
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text, 847128));
 SELECT * INTO existing FROM talent_private.hunt_import_batches WHERE job_id=p_job_id AND request_id=p_request_id;
 IF FOUND THEN
   IF existing.actor_id IS DISTINCT FROM actor OR existing.client_id IS DISTINCT FROM p_client_id OR existing.payload_sha256 IS DISTINCT FROM encode(sha256(convert_to(p_items::text,'UTF8')),'hex') THEN
     RAISE SQLSTATE 'PT409' USING MESSAGE='Import request differs from the saved request.';
   END IF;
   RETURN jsonb_build_object('request_id',p_request_id,'created',existing.created_count,'duplicates',existing.duplicate_count);
 END IF;
 FOR item IN SELECT v FROM jsonb_array_elements(p_items) AS x(v) ORDER BY v->>'source_url' LOOP
   IF left(item->>'source_title',1) IN ('=','+','-','@') THEN
     RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid profile.';
   END IF;
   saved := talent_private.save_hunt_candidate(p_client_id,p_job_id,item->>'source_url',item->>'source_title');
   IF (saved->>'created')::boolean THEN created := created + 1; ELSE duplicates := duplicates + 1; END IF;
   ordinal := ordinal + 1;
   INSERT INTO talent_private.hunt_import_batch_items(job_id,request_id,ordinal,candidate_id,created)
   VALUES(p_job_id,p_request_id,ordinal,(saved->'candidate'->>'id')::uuid,(saved->>'created')::boolean);
 END LOOP;
 INSERT INTO talent_private.hunt_import_batches(job_id,client_id,actor_id,request_id,payload_sha256,created_count,duplicate_count)
 VALUES(p_job_id,p_client_id,actor,p_request_id,encode(sha256(convert_to(p_items::text,'UTF8')),'hex'),created,duplicates);
 RETURN jsonb_build_object('request_id',p_request_id,'created',created,'duplicates',duplicates);
END $$;

CREATE FUNCTION public.get_hunt_import_batch_items(p_client_id uuid,p_job_id uuid,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; batch talent_private.hunt_import_batches%ROWTYPE; items jsonb;
BEGIN
 actor := talent_private.lock_hunt_import(p_client_id,p_job_id);
 SELECT * INTO batch FROM talent_private.hunt_import_batches
 WHERE job_id=p_job_id AND client_id=p_client_id AND request_id=p_request_id AND actor_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Import unavailable.'; END IF;
 SELECT COALESCE(jsonb_agg(jsonb_build_object('candidate_id',candidate_id,'created',created) ORDER BY ordinal),'[]'::jsonb)
 INTO items FROM talent_private.hunt_import_batch_items WHERE job_id=p_job_id AND request_id=p_request_id;
 IF jsonb_array_length(items)=0 THEN RETURN jsonb_build_object('available',false,'items','[]'::jsonb); END IF;
 IF jsonb_array_length(items) <> batch.created_count + batch.duplicate_count OR
    (SELECT count(*) FROM talent_private.hunt_import_batch_items WHERE job_id=p_job_id AND request_id=p_request_id AND created) <> batch.created_count THEN
   RAISE SQLSTATE 'PT503' USING MESSAGE='Import audit unavailable.';
 END IF;
 RETURN jsonb_build_object('available',true,'items',items);
END $$;
REVOKE ALL ON FUNCTION public.get_hunt_import_batch_items(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_hunt_import_batch_items(uuid,uuid,uuid) TO authenticated;
