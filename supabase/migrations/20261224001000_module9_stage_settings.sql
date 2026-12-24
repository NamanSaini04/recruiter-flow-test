-- Isolated stage-weight foundation. Do not enable either database gate remotely.
-- Existing roles and shortlist snapshots are not changed or backfilled.
CREATE TABLE talent_private.m9_stage_gate(singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),enabled boolean NOT NULL DEFAULT false);
INSERT INTO talent_private.m9_stage_gate(singleton) VALUES(true);
CREATE TABLE talent_private.m9_stage_default_head(singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),revision integer NOT NULL CHECK(revision>=1));
CREATE TABLE talent_private.m9_stage_default_versions(revision integer PRIMARY KEY CHECK(revision>=1),weights jsonb NOT NULL,actor_id uuid,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
INSERT INTO talent_private.m9_stage_default_head(singleton,revision) VALUES(true,1);
INSERT INTO talent_private.m9_stage_default_versions(revision,weights) VALUES(1,'{"cv":"30","questionnaire":"10","psychometric":"25","interview":"35"}'::jsonb);
-- A deleted job detaches its head without deleting history or blocking legacy
-- deletion. A later job with the same UUID receives a new incarnation.
CREATE TABLE talent_private.m9_stage_job_head(incarnation_id uuid PRIMARY KEY,live_job_id uuid UNIQUE REFERENCES public.talent_roles(id) ON DELETE SET NULL,job_id uuid NOT NULL,client_id uuid NOT NULL,revision integer NOT NULL CHECK(revision>=1),CHECK(live_job_id IS NULL OR live_job_id=job_id));
CREATE TABLE talent_private.m9_stage_job_versions(incarnation_id uuid NOT NULL REFERENCES talent_private.m9_stage_job_head(incarnation_id),job_id uuid NOT NULL,client_id uuid NOT NULL,revision integer NOT NULL CHECK(revision>=1),source_default_revision integer,weights jsonb NOT NULL,actor_id uuid,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(incarnation_id,revision));
CREATE TABLE talent_private.m9_stage_receipts(actor_id uuid NOT NULL,request_id uuid NOT NULL,operation text NOT NULL CHECK(operation IN ('default','job')),client_id uuid,job_id uuid,incarnation_id uuid,expected_revision integer NOT NULL,weights jsonb NOT NULL,result_revision integer NOT NULL,changed boolean NOT NULL,PRIMARY KEY(actor_id,request_id));
CREATE TABLE talent_private.m9_stage_events(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,actor_id uuid,operation text NOT NULL CHECK(operation IN ('default_update','job_snapshot','job_update')),client_id uuid,job_id uuid,incarnation_id uuid,previous_revision integer NOT NULL,revision integer NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX m9_stage_events_scope ON talent_private.m9_stage_events(incarnation_id,id DESC);
REVOKE ALL ON talent_private.m9_stage_gate,talent_private.m9_stage_default_head,talent_private.m9_stage_default_versions,talent_private.m9_stage_job_head,talent_private.m9_stage_job_versions,talent_private.m9_stage_receipts,talent_private.m9_stage_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.m9_stage_events_id_seq FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_stage_lock_gate() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE enabled boolean;
BEGIN
 PERFORM talent_private.m9_lock_gate();
 SELECT g.enabled INTO enabled FROM talent_private.m9_stage_gate g WHERE singleton FOR SHARE;
 IF enabled IS DISTINCT FROM true THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Stage settings unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_lock_gate() FROM PUBLIC,anon,authenticated,service_role;

-- Four JSON strings avoid lossy floating-point transport. JSONB canonicalizes
-- duplicate object keys before this function; it cannot detect duplicates.
CREATE FUNCTION talent_private.m9_stage_weights(p_weights jsonb) RETURNS jsonb LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE k text; s text; n numeric; total numeric:=0; result jsonb:='{}'::jsonb; significant text;
BEGIN
 IF p_weights IS NULL OR jsonb_typeof(p_weights)<>'object' OR pg_column_size(p_weights)>4096
  OR (SELECT count(*) FROM jsonb_object_keys(p_weights))<>4 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage weights.'; END IF;
 FOREACH k IN ARRAY ARRAY['cv','questionnaire','psychometric','interview'] LOOP
  IF NOT (p_weights ? k) OR jsonb_typeof(p_weights->k)<>'string' THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage weights.'; END IF;
  s:=p_weights->>k;
  IF length(s)>260 OR s !~ '^(0|[1-9][0-9]{0,2})(\.[0-9]+)?$'
   OR (position('.' IN s)>0 AND length(split_part(s,'.',2))>256) THEN
   RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage weights.'; END IF;
  significant:=regexp_replace(replace(s,'.',''),'^0+','');
  IF length(significant)>256 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage weights.'; END IF;
  n:=s::numeric;
  IF n<0 OR n>100 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage weights.'; END IF;
  total:=total+n;
  result:=result||jsonb_build_object(k,trim_scale(n)::text);
 END LOOP;
 IF total<>100 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage weights.'; END IF;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_weights(jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_stage_snapshot_job() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE access_enabled boolean; settings_enabled boolean; v integer; w jsonb; actor uuid; incarnation uuid;
BEGIN
 -- Never alter legacy creation while either opt-in gate is off.
 SELECT g.enabled INTO access_enabled FROM talent_private.m9_access_gate g WHERE singleton FOR SHARE;
 IF access_enabled IS DISTINCT FROM true THEN RETURN NEW; END IF;
 SELECT g.enabled INTO settings_enabled FROM talent_private.m9_stage_gate g WHERE singleton FOR SHARE;
 IF settings_enabled IS DISTINCT FROM true THEN RETURN NEW; END IF;
 SELECT h.revision INTO v FROM talent_private.m9_stage_default_head h WHERE singleton FOR SHARE;
 SELECT weights INTO w FROM talent_private.m9_stage_default_versions WHERE revision=v;
 IF v IS NULL OR w IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Stage settings unavailable.'; END IF;
 actor:=auth.uid();
 incarnation:=gen_random_uuid();
 INSERT INTO talent_private.m9_stage_job_head(incarnation_id,live_job_id,job_id,client_id,revision) VALUES(incarnation,NEW.id,NEW.id,NEW.client_id,1);
 INSERT INTO talent_private.m9_stage_job_versions(incarnation_id,job_id,client_id,revision,source_default_revision,weights,actor_id) VALUES(incarnation,NEW.id,NEW.client_id,1,v,w,actor);
 INSERT INTO talent_private.m9_stage_events(actor_id,operation,client_id,job_id,incarnation_id,previous_revision,revision) VALUES(actor,'job_snapshot',NEW.client_id,NEW.id,incarnation,0,1);
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_snapshot_job() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_stage_snapshot_after_insert AFTER INSERT ON public.talent_roles FOR EACH ROW EXECUTE FUNCTION talent_private.m9_stage_snapshot_job();

-- A privileged scope move is a new incarnation, even when gates are off.  Do
-- not let moving a job away and back revive a previous client's settings.
CREATE FUNCTION talent_private.m9_stage_detach_scope() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NEW.client_id IS DISTINCT FROM OLD.client_id THEN
  UPDATE talent_private.m9_stage_job_head SET live_job_id=NULL WHERE live_job_id=OLD.id;
 END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_detach_scope() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER m9_stage_detach_after_scope_change AFTER UPDATE OF client_id ON public.talent_roles FOR EACH ROW EXECUTE FUNCTION talent_private.m9_stage_detach_scope();

CREATE FUNCTION talent_private.m9_stage_default_json(p_revision integer) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('revision',v.revision,'weights',v.weights,'actor_id',v.actor_id,'created_at',v.created_at)
 FROM talent_private.m9_stage_default_versions v WHERE v.revision=p_revision
$$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_default_json(integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.m9_stage_job_json(p_incarnation_id uuid,p_revision integer) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('client_id',v.client_id,'job_id',v.job_id,'revision',v.revision,'source_default_revision',v.source_default_revision,'weights',v.weights,'actor_id',v.actor_id,'created_at',v.created_at)
 FROM talent_private.m9_stage_job_versions v WHERE v.incarnation_id=p_incarnation_id AND v.revision=p_revision
$$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_job_json(uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_stage_get_defaults(p_revision integer DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; v integer; result jsonb;
BEGIN
 PERFORM talent_private.m9_stage_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_revision IS NOT NULL AND p_revision<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revision.'; END IF;
 SELECT coalesce(p_revision,h.revision) INTO v FROM talent_private.m9_stage_default_head h WHERE singleton FOR SHARE;
 result:=talent_private.m9_stage_default_json(v);
 IF result IS NULL THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Stage settings unavailable.'; END IF;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION public.m9_stage_get_defaults(integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_stage_set_defaults(p_expected_revision integer,p_request_id uuid,p_weights jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; normalized jsonb; prior talent_private.m9_stage_receipts%ROWTYPE; v integer; old jsonb; changed boolean;
BEGIN
 PERFORM talent_private.m9_stage_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_expected_revision IS NULL OR p_expected_revision<1 OR p_request_id IS NULL OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage request.'; END IF;
 normalized:=talent_private.m9_stage_weights(p_weights);
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734122));
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||':'||p_request_id::text,734120));
 SELECT * INTO prior FROM talent_private.m9_stage_receipts WHERE actor_id=actor AND request_id=p_request_id;
 IF FOUND THEN
  IF prior.operation<>'default' OR prior.expected_revision<>p_expected_revision OR prior.weights<>normalized THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Stage request conflict.'; END IF;
  RETURN jsonb_build_object('snapshot',talent_private.m9_stage_default_json(prior.result_revision),'changed',prior.changed,'replayed',true);
 END IF;
 SELECT revision INTO v FROM talent_private.m9_stage_default_head WHERE singleton FOR UPDATE;
 IF v IS DISTINCT FROM p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Stage settings changed.'; END IF;
 SELECT weights INTO old FROM talent_private.m9_stage_default_versions WHERE revision=v;
 IF old IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Stage settings unavailable.'; END IF;
 changed:=old<>normalized;
 IF changed THEN
  IF v>=2147483647 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Stage settings capacity unavailable.'; END IF;
  v:=v+1;
  INSERT INTO talent_private.m9_stage_default_versions(revision,weights,actor_id) VALUES(v,normalized,actor);
  UPDATE talent_private.m9_stage_default_head SET revision=v WHERE singleton;
  INSERT INTO talent_private.m9_stage_events(actor_id,operation,previous_revision,revision) VALUES(actor,'default_update',p_expected_revision,v);
 END IF;
 IF (SELECT count(*) FROM talent_private.m9_stage_receipts WHERE actor_id=actor)>=10000 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Stage settings capacity unavailable.'; END IF;
 INSERT INTO talent_private.m9_stage_receipts VALUES(actor,p_request_id,'default',NULL,NULL,NULL,p_expected_revision,normalized,v,changed);
 RETURN jsonb_build_object('snapshot',talent_private.m9_stage_default_json(v),'changed',changed,'replayed',false);
END $$;
REVOKE ALL ON FUNCTION public.m9_stage_set_defaults(integer,uuid,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.m9_stage_lock_job(p_client_id uuid,p_job_id uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_client_id IS NULL OR p_job_id IS NULL THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid job scope.'; END IF;
 PERFORM 1 FROM public.talent_roles WHERE id=p_job_id AND client_id=p_client_id FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Job unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_stage_lock_job(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.m9_stage_get_job(p_client_id uuid,p_job_id uuid,p_revision integer DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; v integer; result jsonb; incarnation uuid;
BEGIN
 PERFORM talent_private.m9_stage_lock_gate(); actor:=talent_private.m9_lock_admin(); PERFORM talent_private.m9_stage_lock_job(p_client_id,p_job_id);
 IF p_revision IS NOT NULL AND p_revision<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revision.'; END IF;
 SELECT coalesce(p_revision,h.revision),h.incarnation_id INTO v,incarnation FROM talent_private.m9_stage_job_head h WHERE h.live_job_id=p_job_id AND h.client_id=p_client_id FOR SHARE;
 IF v IS NULL AND p_revision IS NULL THEN RETURN jsonb_build_object('configured',false,'snapshot',NULL); END IF;
 result:=talent_private.m9_stage_job_json(incarnation,v);
 IF result IS NULL OR result->>'client_id'<>p_client_id::text THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Stage settings unavailable.'; END IF;
 RETURN jsonb_build_object('configured',true,'snapshot',result);
END $$;
REVOKE ALL ON FUNCTION public.m9_stage_get_job(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_stage_set_job(p_client_id uuid,p_job_id uuid,p_expected_revision integer,p_request_id uuid,p_weights jsonb) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; normalized jsonb; prior talent_private.m9_stage_receipts%ROWTYPE; v integer; source_v integer; old jsonb; changed boolean; incarnation uuid;
BEGIN
 PERFORM talent_private.m9_stage_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF p_expected_revision IS NULL OR p_expected_revision<0 OR p_request_id IS NULL OR p_request_id='00000000-0000-0000-0000-000000000000'::uuid THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid stage request.'; END IF;
 PERFORM talent_private.m9_stage_lock_job(p_client_id,p_job_id);
 normalized:=talent_private.m9_stage_weights(p_weights);
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text,734122));
 PERFORM pg_advisory_xact_lock(hashtextextended(actor::text||':'||p_request_id::text,734120));
 SELECT * INTO prior FROM talent_private.m9_stage_receipts WHERE actor_id=actor AND request_id=p_request_id;
 IF FOUND THEN
  IF prior.operation<>'job' OR prior.client_id IS DISTINCT FROM p_client_id OR prior.job_id IS DISTINCT FROM p_job_id OR prior.expected_revision<>p_expected_revision OR prior.weights<>normalized THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Stage request conflict.'; END IF;
  PERFORM 1 FROM talent_private.m9_stage_job_head WHERE live_job_id=p_job_id AND client_id=p_client_id AND incarnation_id=prior.incarnation_id FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Stage request conflict.'; END IF;
  RETURN jsonb_build_object('snapshot',talent_private.m9_stage_job_json(prior.incarnation_id,prior.result_revision),'changed',prior.changed,'replayed',true);
 END IF;
 -- Serializes initialization of an unconfigured legacy job as well as updates.
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,734121));
 SELECT revision,incarnation_id INTO v,incarnation FROM talent_private.m9_stage_job_head WHERE live_job_id=p_job_id AND client_id=p_client_id FOR UPDATE;
 IF NOT FOUND THEN
  IF p_expected_revision<>0 THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Stage settings changed.'; END IF;
  v:=1; changed:=true; source_v:=NULL; incarnation:=gen_random_uuid();
  INSERT INTO talent_private.m9_stage_job_head(incarnation_id,live_job_id,job_id,client_id,revision) VALUES(incarnation,p_job_id,p_job_id,p_client_id,v);
 ELSE
  IF v<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Stage settings changed.'; END IF;
  SELECT weights,source_default_revision INTO old,source_v FROM talent_private.m9_stage_job_versions WHERE incarnation_id=incarnation AND revision=v;
  IF old IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Stage settings unavailable.'; END IF;
  changed:=old<>normalized;
  IF changed THEN
   IF v>=2147483647 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Stage settings capacity unavailable.'; END IF;
   v:=v+1; UPDATE talent_private.m9_stage_job_head SET revision=v WHERE incarnation_id=incarnation;
  END IF;
 END IF;
 IF changed THEN
  INSERT INTO talent_private.m9_stage_job_versions(incarnation_id,job_id,client_id,revision,source_default_revision,weights,actor_id) VALUES(incarnation,p_job_id,p_client_id,v,source_v,normalized,actor);
  INSERT INTO talent_private.m9_stage_events(actor_id,operation,client_id,job_id,incarnation_id,previous_revision,revision) VALUES(actor,'job_update',p_client_id,p_job_id,incarnation,p_expected_revision,v);
 END IF;
 IF (SELECT count(*) FROM talent_private.m9_stage_receipts WHERE actor_id=actor)>=10000 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Stage settings capacity unavailable.'; END IF;
 INSERT INTO talent_private.m9_stage_receipts VALUES(actor,p_request_id,'job',p_client_id,p_job_id,incarnation,p_expected_revision,normalized,v,changed);
 RETURN jsonb_build_object('snapshot',talent_private.m9_stage_job_json(incarnation,v),'changed',changed,'replayed',false);
END $$;
REVOKE ALL ON FUNCTION public.m9_stage_set_job(uuid,uuid,integer,uuid,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.m9_stage_history(p_client_id uuid DEFAULT NULL,p_job_id uuid DEFAULT NULL,p_offset integer DEFAULT 0) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean; incarnation uuid;
BEGIN
 PERFORM talent_private.m9_stage_lock_gate(); actor:=talent_private.m9_lock_admin();
 IF (p_client_id IS NULL)<>(p_job_id IS NULL) OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid history scope.'; END IF;
 IF p_job_id IS NOT NULL THEN
  PERFORM talent_private.m9_stage_lock_job(p_client_id,p_job_id);
  SELECT incarnation_id INTO incarnation FROM talent_private.m9_stage_job_head WHERE live_job_id=p_job_id AND client_id=p_client_id FOR SHARE;
  IF NOT FOUND THEN RETURN jsonb_build_object('events','[]'::jsonb,'has_more',false); END IF;
 END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY t.id DESC),'[]'::jsonb) INTO items FROM
  (SELECT id,actor_id,operation,client_id,job_id,previous_revision,revision,created_at FROM talent_private.m9_stage_events
   WHERE incarnation_id IS NOT DISTINCT FROM incarnation AND job_id IS NOT DISTINCT FROM p_job_id AND client_id IS NOT DISTINCT FROM p_client_id ORDER BY id DESC LIMIT 50 OFFSET p_offset) t;
 SELECT EXISTS(SELECT 1 FROM talent_private.m9_stage_events WHERE incarnation_id IS NOT DISTINCT FROM incarnation AND job_id IS NOT DISTINCT FROM p_job_id AND client_id IS NOT DISTINCT FROM p_client_id ORDER BY id DESC OFFSET p_offset+50 LIMIT 1) INTO more;
 RETURN jsonb_build_object('events',items,'has_more',more);
END $$;
REVOKE ALL ON FUNCTION public.m9_stage_history(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.m9_stage_get_defaults(integer),public.m9_stage_set_defaults(integer,uuid,jsonb),public.m9_stage_get_job(uuid,uuid,integer),public.m9_stage_set_job(uuid,uuid,integer,uuid,jsonb),public.m9_stage_history(uuid,uuid,integer) TO authenticated;
