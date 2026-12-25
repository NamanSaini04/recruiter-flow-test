-- Isolated-development HUNT import. Both API and database gates default off.
-- Records, deduplication, audit and receipt are committed in one transaction.
CREATE TABLE talent_private.hunt_import_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton), enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.hunt_import_gate(singleton) VALUES (true);
REVOKE ALL ON talent_private.hunt_import_gate FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE talent_private.hunt_import_batches (
 job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
 client_id uuid NOT NULL,
 actor_id uuid NOT NULL,
 request_id uuid NOT NULL,
 payload_sha256 text NOT NULL,
 created_count integer NOT NULL CHECK (created_count BETWEEN 0 AND 50),
 duplicate_count integer NOT NULL CHECK (duplicate_count BETWEEN 0 AND 50),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY (job_id,request_id)
);
REVOKE ALL ON talent_private.hunt_import_batches FROM PUBLIC, anon, authenticated, service_role;

CREATE FUNCTION talent_private.lock_hunt_import(p_client_id uuid, p_job_id uuid) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE is_enabled boolean; actor uuid;
BEGIN
 SELECT enabled INTO is_enabled FROM talent_private.hunt_import_gate WHERE singleton FOR SHARE;
 IF is_enabled IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Import unavailable.'; END IF;
 PERFORM talent_private.m9_guard_hunt_rpc(p_client_id,p_job_id);
 actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_hunt_import(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.import_hunt_candidates(p_client_id uuid,p_job_id uuid,p_request_id uuid,p_items jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; existing talent_private.hunt_import_batches%ROWTYPE; item jsonb; saved jsonb;
        created integer := 0; duplicates integer := 0; count_items integer;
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
 END LOOP;
 INSERT INTO talent_private.hunt_import_batches(job_id,client_id,actor_id,request_id,payload_sha256,created_count,duplicate_count)
 VALUES(p_job_id,p_client_id,actor,p_request_id,encode(sha256(convert_to(p_items::text,'UTF8')),'hex'),created,duplicates);
 RETURN jsonb_build_object('request_id',p_request_id,'created',created,'duplicates',duplicates);
END $$;

CREATE FUNCTION public.list_hunt_import_history(p_client_id uuid,p_job_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; history jsonb;
BEGIN
 actor := talent_private.lock_hunt_import(p_client_id,p_job_id);
 SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.created_at DESC,x.request_id DESC),'[]'::jsonb) INTO history
 FROM (SELECT request_id,actor_id,created_count,duplicate_count,created_at FROM talent_private.hunt_import_batches
       WHERE job_id=p_job_id AND client_id=p_client_id ORDER BY created_at DESC,request_id DESC LIMIT 25) x;
 RETURN jsonb_build_object('events',history);
END $$;
REVOKE ALL ON FUNCTION public.import_hunt_candidates(uuid,uuid,uuid,jsonb), public.list_hunt_import_history(uuid,uuid)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.import_hunt_candidates(uuid,uuid,uuid,jsonb), public.list_hunt_import_history(uuid,uuid) TO authenticated;
