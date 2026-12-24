-- Isolated-development psychometric infrastructure. No application role can
-- enable the gate, directly inspect assessment data, or call candidate RPCs.
CREATE TABLE talent_private.psych_dev_gate(singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton), enabled boolean NOT NULL DEFAULT false, hunt_enabled boolean NOT NULL DEFAULT false);
INSERT INTO talent_private.psych_dev_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.psych_dev_gate FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.require_psych_dev() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  PERFORM 1 FROM talent_private.psych_dev_gate WHERE singleton AND enabled FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Psychometric assessment unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_psych_dev() FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.require_psych_hunt(p_kind text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_kind='hunt' THEN
  PERFORM 1 FROM talent_private.psych_dev_gate WHERE singleton AND enabled AND hunt_enabled FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='HUNT assessment unavailable.'; END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_psych_hunt(text) FROM PUBLIC,anon,authenticated,service_role;

CREATE TABLE talent_private.psych_templates(
  id uuid PRIMARY KEY, client_id uuid NOT NULL, job_id uuid NOT NULL, owner_id uuid NOT NULL,
  kind text NOT NULL CHECK(kind IN ('leadership','saboteur','integrated')), created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE talent_private.psych_template_versions(
  template_id uuid NOT NULL REFERENCES talent_private.psych_templates(id) ON DELETE RESTRICT,
  version integer NOT NULL CHECK(version>0), label text NOT NULL, spec jsonb NOT NULL,
  created_by uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(template_id,version)
);
CREATE TABLE talent_private.psych_assignments(
  id uuid PRIMARY KEY, client_id uuid NOT NULL, job_id uuid NOT NULL, owner_id uuid NOT NULL,
  candidate_kind text NOT NULL CHECK(candidate_kind IN ('apply','hunt')), candidate_id uuid NOT NULL,
  template_id uuid NOT NULL, template_version integer NOT NULL, spec jsonb NOT NULL, presentation jsonb NOT NULL,
  capability_hash text UNIQUE NOT NULL CHECK(capability_hash ~ '^[0-9a-f]{64}$'),
  status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','completed','revoked')),
  response_version integer NOT NULL DEFAULT 0 CHECK(response_version>=0),
  link_revision bigint NOT NULL DEFAULT 0 CHECK(link_revision BETWEEN 0 AND 9007199254740991),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY(template_id,template_version) REFERENCES talent_private.psych_template_versions(template_id,version) ON DELETE RESTRICT
);
CREATE INDEX psych_assignments_candidate ON talent_private.psych_assignments(job_id,candidate_kind,candidate_id,created_at DESC,id DESC);
CREATE TABLE talent_private.psych_capability_history(
 capability_hash text PRIMARY KEY CHECK(capability_hash ~ '^[0-9a-f]{64}$'),
 assignment_id uuid NOT NULL REFERENCES talent_private.psych_assignments(id) ON DELETE RESTRICT
);
CREATE TABLE talent_private.psych_response_versions(
  assignment_id uuid NOT NULL REFERENCES talent_private.psych_assignments(id) ON DELETE RESTRICT,
  version integer NOT NULL CHECK(version>0), request_id uuid NOT NULL UNIQUE, capability_hash text NOT NULL,
  base_version integer NOT NULL CHECK(base_version>=0), responses jsonb NOT NULL, result jsonb NOT NULL,
  submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(assignment_id,version)
);
CREATE TABLE talent_private.psych_events(
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, assignment_id uuid NOT NULL REFERENCES talent_private.psych_assignments(id) ON DELETE RESTRICT,
  action text NOT NULL CHECK(action IN ('assigned','reopened','revoked','submitted')), actor_id uuid,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
REVOKE ALL ON talent_private.psych_templates,talent_private.psych_template_versions,talent_private.psych_assignments,talent_private.psych_capability_history,talent_private.psych_response_versions,talent_private.psych_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.psych_events_id_seq FROM PUBLIC,anon,authenticated,service_role;

-- The application supplies only owner-edited templates. Reject unknown fields,
-- invalid answer keys, duplicate identities and oversized content at the DB
-- boundary too; immutable template versions are captured by each assignment.
CREATE FUNCTION talent_private.psych_valid_template(p_kind text,p_label text,p_spec jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE q jsonb; opt jsonb; n integer;
BEGIN
 IF p_kind IS NULL OR p_kind NOT IN ('leadership','saboteur','integrated') OR p_label IS NULL OR p_label<>btrim(p_label)
    OR char_length(p_label) NOT BETWEEN 1 AND 150 OR talent_private.hunt_has_forbidden_controls(p_label)
    OR jsonb_typeof(p_spec) IS DISTINCT FROM 'object' OR p_spec - 'title' - 'layer' - 'source_version' - 'instructions' - 'items' <> '{}'::jsonb
    OR jsonb_typeof(p_spec->'title') IS DISTINCT FROM 'string' OR char_length(btrim(p_spec->>'title')) NOT BETWEEN 1 AND 150
    OR jsonb_typeof(p_spec->'layer') IS DISTINCT FROM 'string' OR char_length(btrim(p_spec->>'layer')) NOT BETWEEN 1 AND 80
    OR jsonb_typeof(p_spec->'source_version') IS DISTINCT FROM 'string' OR char_length(btrim(p_spec->>'source_version')) NOT BETWEEN 1 AND 100
    OR (p_spec ? 'instructions' AND (jsonb_typeof(p_spec->'instructions') IS DISTINCT FROM 'string' OR char_length(p_spec->>'instructions')>3000))
    OR jsonb_typeof(p_spec->'items') IS DISTINCT FROM 'array' OR jsonb_array_length(p_spec->'items') NOT BETWEEN 1 AND 60
    OR octet_length(p_spec::text)>150000 THEN RETURN false; END IF;
 SELECT count(DISTINCT x->>'id') INTO n FROM jsonb_array_elements(p_spec->'items') x;
 IF n<>jsonb_array_length(p_spec->'items') THEN RETURN false; END IF;
 FOR q IN SELECT value FROM jsonb_array_elements(p_spec->'items') LOOP
  IF jsonb_typeof(q) IS DISTINCT FROM 'object' OR q - 'id' - 'part' - 'dimension' - 'pattern' - 'stem' - 'options' <> '{}'::jsonb
    OR jsonb_typeof(q->'id') IS DISTINCT FROM 'string' OR q->>'id' !~ '^[A-Za-z0-9_-]{1,64}$'
    OR q->>'part' NOT IN ('A','B','C') OR jsonb_typeof(q->'part') IS DISTINCT FROM 'string'
    OR jsonb_typeof(q->'stem') IS DISTINCT FROM 'string' OR char_length(btrim(q->>'stem')) NOT BETWEEN 1 AND 3000
    OR (p_kind='leadership' AND q->>'part'='B') OR (p_kind='saboteur' AND q->>'part'='A') THEN RETURN false; END IF;
  IF q->>'part'='A' THEN
   IF jsonb_typeof(q->'dimension') IS DISTINCT FROM 'string' OR char_length(btrim(q->>'dimension')) NOT BETWEEN 1 AND 150 OR q ? 'pattern' THEN RETURN false; END IF;
   IF jsonb_typeof(q->'options') IS DISTINCT FROM 'array' OR jsonb_array_length(q->'options')<>4 THEN RETURN false; END IF;
   SELECT count(DISTINCT o->>'id') INTO n FROM jsonb_array_elements(q->'options') o;
   IF n<>4 THEN RETURN false; END IF;
   FOR opt IN SELECT value FROM jsonb_array_elements(q->'options') LOOP
    IF jsonb_typeof(opt) IS DISTINCT FROM 'object' OR opt - 'id' - 'text' - 'score' <> '{}'::jsonb
      OR jsonb_typeof(opt->'id') IS DISTINCT FROM 'string' OR opt->>'id' !~ '^[A-Za-z0-9_-]{1,64}$'
      OR jsonb_typeof(opt->'text') IS DISTINCT FROM 'string' OR char_length(btrim(opt->>'text')) NOT BETWEEN 1 AND 1500
      OR jsonb_typeof(opt->'score') IS DISTINCT FROM 'number' OR opt->>'score' !~ '^[1-4]$' THEN RETURN false; END IF;
   END LOOP;
  ELSIF q->>'part'='B' THEN
   IF q ? 'options' OR q ? 'dimension' OR jsonb_typeof(q->'pattern') IS DISTINCT FROM 'string' OR char_length(btrim(q->>'pattern')) NOT BETWEEN 1 AND 150 THEN RETURN false; END IF;
  ELSE
   IF q ? 'options' OR q ? 'dimension' OR q ? 'pattern' THEN RETURN false; END IF;
  END IF;
 END LOOP;
 RETURN true;
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
REVOKE ALL ON FUNCTION talent_private.psych_valid_template(text,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.psych_assignment_json(p_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('id',a.id,'status',a.status,'candidate_kind',a.candidate_kind,'candidate_id',a.candidate_id,
  'template_id',a.template_id,'template_version',a.template_version,'template_kind',t.kind,
  'layer',a.spec->>'layer','source_version',a.spec->>'source_version','response_version',a.response_version,'link_revision',a.link_revision)
 FROM talent_private.psych_assignments a JOIN talent_private.psych_templates t ON t.id=a.template_id WHERE a.id=p_id
$$;
REVOKE ALL ON FUNCTION talent_private.psych_assignment_json(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.psych_save_template(p_client_id uuid,p_job_id uuid,p_template_id uuid,p_expected_version integer,p_kind text,p_label text,p_spec jsonb,p_actor_id uuid,p_session_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; template talent_private.psych_templates%ROWTYPE; version integer;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=p_actor_id;
 PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=actor AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
 IF p_template_id IS NULL OR p_expected_version IS NULL OR p_expected_version<0 OR NOT talent_private.psych_valid_template(p_kind,p_label,p_spec)
 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assessment template.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_template_id::text,982681));
 SELECT * INTO template FROM talent_private.psych_templates WHERE id=p_template_id FOR UPDATE;
 IF FOUND THEN
  IF template.owner_id<>actor OR template.client_id<>p_client_id OR template.job_id<>p_job_id OR template.kind<>p_kind
  THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Template unavailable.'; END IF;
 ELSE
  IF p_expected_version<>0 THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Template version changed.'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text,982683));
  IF (SELECT count(*) FROM talent_private.psych_templates WHERE owner_id=actor AND job_id=p_job_id)>=100
   THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Template capacity reached.'; END IF;
  INSERT INTO talent_private.psych_templates(id,client_id,job_id,owner_id,kind) VALUES(p_template_id,p_client_id,p_job_id,actor,p_kind);
 END IF;
 SELECT coalesce(max(v.version),0) INTO version FROM talent_private.psych_template_versions v WHERE template_id=p_template_id;
 IF version<>p_expected_version THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Template version changed.'; END IF;
 IF version>=100 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Template version capacity reached.'; END IF;
 version:=version+1;
 INSERT INTO talent_private.psych_template_versions(template_id,version,label,spec,created_by) VALUES(p_template_id,version,p_label,p_spec,actor);
 RETURN jsonb_build_object('id',p_template_id,'kind',p_kind,'label',p_label,'version',version,'spec',p_spec);
END $$;

CREATE FUNCTION public.psych_list_templates(p_client_id uuid,p_job_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; data jsonb;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 -- Authenticated users may call this RPC directly through PostgREST. Never
 -- return the private scoring key or pattern map, even to a template owner.
 SELECT coalesce(jsonb_agg(jsonb_build_object('id',t.id,'kind',t.kind,'label',v.label,'version',v.version,
   'layer',v.spec->>'layer','source_version',v.spec->>'source_version') ORDER BY t.created_at,t.id),'[]'::jsonb) INTO data
 FROM talent_private.psych_templates t JOIN LATERAL (SELECT * FROM talent_private.psych_template_versions WHERE template_id=t.id ORDER BY version DESC LIMIT 1) v ON true
 WHERE t.client_id=p_client_id AND t.job_id=p_job_id AND t.owner_id=actor;
 RETURN jsonb_build_object('templates',data);
END $$;

-- Presentation has no dimension, scoring key or hidden mapping. It is shuffled
-- once and persisted; question and option IDs remain stable across retries.
CREATE FUNCTION talent_private.psych_presentation(p_spec jsonb) RETURNS jsonb
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT (SELECT jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id',q->>'id','part',q->>'part','stem',q->>'stem',
   'options',CASE WHEN q->>'part'='A' THEN (SELECT jsonb_agg(jsonb_build_object('id',o->>'id','text',o->>'text') ORDER BY random()) FROM jsonb_array_elements(q->'options') o) ELSE NULL END))
   ORDER BY CASE q->>'part' WHEN 'A' THEN 1 WHEN 'B' THEN 2 ELSE 3 END, CASE WHEN q->>'part'='B' THEN random() ELSE ord::double precision END)
   FROM jsonb_array_elements(p_spec->'items') WITH ORDINALITY x(q,ord))
$$;
REVOKE ALL ON FUNCTION talent_private.psych_presentation(jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.psych_assign(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,p_candidate_kind text,p_candidate_id uuid,p_template_id uuid,p_template_version integer,p_capability_hash text,p_actor_id uuid,p_session_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; v talent_private.psych_template_versions%ROWTYPE; old talent_private.psych_assignments%ROWTYPE;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=p_actor_id;
 PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=actor AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
 IF p_assignment_id IS NULL OR p_candidate_kind IS NULL OR p_candidate_kind NOT IN ('apply','hunt') OR p_candidate_id IS NULL
    OR p_template_id IS NULL OR p_template_version IS NULL OR p_template_version<1 OR p_capability_hash IS NULL OR p_capability_hash !~ '^[0-9a-f]{64}$'
 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assessment assignment.'; END IF;
 PERFORM talent_private.require_psych_hunt(p_candidate_kind);
 PERFORM pg_advisory_xact_lock(hashtextextended(p_assignment_id::text,982682));
 SELECT * INTO old FROM talent_private.psych_assignments WHERE id=p_assignment_id FOR UPDATE;
 IF FOUND THEN
  IF old.owner_id<>actor OR old.client_id<>p_client_id OR old.job_id<>p_job_id OR old.candidate_kind<>p_candidate_kind
    OR old.candidate_id<>p_candidate_id OR old.template_id<>p_template_id OR old.template_version<>p_template_version OR old.capability_hash<>p_capability_hash
  THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment request conflict.'; END IF;
  RETURN talent_private.psych_assignment_json(old.id);
 END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_job_id::text || ':' || p_candidate_kind || ':' || p_candidate_id::text,982684));
 IF (SELECT count(*) FROM talent_private.psych_assignments WHERE owner_id=actor AND job_id=p_job_id AND candidate_kind=p_candidate_kind AND candidate_id=p_candidate_id)>=100
  THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Candidate assessment capacity reached.'; END IF;
 IF p_candidate_kind='hunt' THEN
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR SHARE NOWAIT;
 ELSE
  PERFORM 1 FROM public.talent_applications WHERE id=p_candidate_id AND job_id=p_job_id FOR SHARE NOWAIT;
 END IF;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
 SELECT tv.* INTO v FROM talent_private.psych_template_versions tv JOIN talent_private.psych_templates t ON t.id=tv.template_id
 WHERE t.id=p_template_id AND tv.version=p_template_version AND t.client_id=p_client_id AND t.job_id=p_job_id AND t.owner_id=actor FOR SHARE OF t,tv;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Template unavailable.'; END IF;
 INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
 VALUES(p_assignment_id,p_client_id,p_job_id,actor,p_candidate_kind,p_candidate_id,p_template_id,p_template_version,v.spec,talent_private.psych_presentation(v.spec),p_capability_hash);
 INSERT INTO talent_private.psych_capability_history(capability_hash,assignment_id) VALUES(p_capability_hash,p_assignment_id);
 INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) VALUES(p_assignment_id,'assigned',actor);
 RETURN talent_private.psych_assignment_json(p_assignment_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assignment request conflict.';
 WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;

CREATE FUNCTION public.psych_list_assignments(p_client_id uuid,p_job_id uuid,p_candidate_kind text,p_candidate_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; data jsonb;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_candidate_kind IS NULL OR p_candidate_kind NOT IN ('apply','hunt') OR p_candidate_id IS NULL THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid candidate.'; END IF;
 PERFORM talent_private.require_psych_hunt(p_candidate_kind);
 IF p_candidate_kind='hunt' THEN PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id;
 ELSE PERFORM 1 FROM public.talent_applications WHERE id=p_candidate_id AND job_id=p_job_id; END IF;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
 SELECT coalesce(jsonb_agg(talent_private.psych_assignment_json(a.id) || jsonb_build_object('latest_result',r.result) ORDER BY a.created_at DESC,a.id DESC),'[]'::jsonb) INTO data
 FROM talent_private.psych_assignments a LEFT JOIN talent_private.psych_response_versions r ON r.assignment_id=a.id AND r.version=a.response_version
 WHERE a.owner_id=actor AND a.client_id=p_client_id AND a.job_id=p_job_id AND a.candidate_kind=p_candidate_kind AND a.candidate_id=p_candidate_id;
 RETURN jsonb_build_object('assignments',data);
END $$;

CREATE FUNCTION public.psych_rotate_capability(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,p_capability_hash text,p_expected_revision bigint,p_expected_response_version integer,p_actor_id uuid,p_session_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; candidate_kind text; v integer; current_revision bigint;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=p_actor_id;
 PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=actor AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
 IF p_capability_hash IS NULL OR p_capability_hash !~ '^[0-9a-f]{64}$' OR p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_response_version IS NULL OR p_expected_response_version<0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid capability.'; END IF;
 SELECT a.candidate_kind,a.response_version,a.link_revision INTO candidate_kind,v,current_revision FROM talent_private.psych_assignments a WHERE id=p_assignment_id AND owner_id=actor AND client_id=p_client_id AND job_id=p_job_id FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 PERFORM talent_private.require_psych_hunt(candidate_kind);
 IF current_revision<>p_expected_revision OR v<>p_expected_response_version THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment link changed.'; END IF;
 IF v>=100 OR current_revision>=9007199254740991 OR (SELECT count(*) FROM talent_private.psych_events WHERE assignment_id=p_assignment_id)>=198
  THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Assessment history capacity reached.'; END IF;
 INSERT INTO talent_private.psych_capability_history(capability_hash,assignment_id) VALUES(p_capability_hash,p_assignment_id);
 UPDATE talent_private.psych_assignments SET capability_hash=p_capability_hash,status='pending',link_revision=link_revision+1
 WHERE id=p_assignment_id AND owner_id=actor AND client_id=p_client_id AND job_id=p_job_id;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) VALUES(p_assignment_id,'reopened',actor);
 RETURN talent_private.psych_assignment_json(p_assignment_id);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Capability conflict.';
END $$;

CREATE FUNCTION public.psych_revoke(p_client_id uuid,p_job_id uuid,p_assignment_id uuid,p_expected_revision bigint,p_expected_response_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; candidate_kind text; old_status text; current_revision bigint; v integer;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_response_version IS NULL OR p_expected_response_version<0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid revision.'; END IF;
 SELECT a.candidate_kind,a.status,a.link_revision,a.response_version INTO candidate_kind,old_status,current_revision,v FROM talent_private.psych_assignments a WHERE id=p_assignment_id AND owner_id=actor AND client_id=p_client_id AND job_id=p_job_id FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 PERFORM talent_private.require_psych_hunt(candidate_kind);
 IF current_revision<>p_expected_revision OR v<>p_expected_response_version THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment link changed.'; END IF;
 IF old_status='revoked' THEN RETURN talent_private.psych_assignment_json(p_assignment_id); END IF;
 IF (SELECT count(*) FROM talent_private.psych_events WHERE assignment_id=p_assignment_id)>=200 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Assessment history capacity reached.'; END IF;
 UPDATE talent_private.psych_assignments SET status='revoked',link_revision=link_revision+1 WHERE id=p_assignment_id AND owner_id=actor AND client_id=p_client_id AND job_id=p_job_id;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) VALUES(p_assignment_id,'revoked',actor);
 RETURN talent_private.psych_assignment_json(p_assignment_id);
END $$;

CREATE FUNCTION public.psych_get_assignment(p_client_id uuid,p_job_id uuid,p_assignment_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; candidate_kind text;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 SELECT a.candidate_kind INTO candidate_kind FROM talent_private.psych_assignments a WHERE id=p_assignment_id AND owner_id=actor AND client_id=p_client_id AND job_id=p_job_id;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 PERFORM talent_private.require_psych_hunt(candidate_kind);
 RETURN talent_private.psych_assignment_json(p_assignment_id);
END $$;

CREATE FUNCTION public.psych_get_history(p_client_id uuid,p_job_id uuid,p_assignment_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; versions jsonb; events jsonb; candidate_kind text;
BEGIN
 PERFORM talent_private.require_psych_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 SELECT a.candidate_kind INTO candidate_kind FROM talent_private.psych_assignments a WHERE id=p_assignment_id AND owner_id=actor AND client_id=p_client_id AND job_id=p_job_id;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 PERFORM talent_private.require_psych_hunt(candidate_kind);
 SELECT coalesce(jsonb_agg(jsonb_build_object('version',v.version,'responses',v.responses,'result',v.result,'submitted_at',v.submitted_at) ORDER BY v.version DESC),'[]'::jsonb) INTO versions FROM talent_private.psych_response_versions v WHERE v.assignment_id=p_assignment_id;
 SELECT coalesce(jsonb_agg(jsonb_build_object('action',e.action,'actor_id',e.actor_id,'created_at',e.created_at) ORDER BY e.id DESC),'[]'::jsonb) INTO events FROM talent_private.psych_events e WHERE e.assignment_id=p_assignment_id;
 RETURN jsonb_build_object('assignment',talent_private.psych_assignment_json(p_assignment_id),'versions',versions,'events',events);
END $$;

-- Candidate capability is passed as a hash only to service-role RPCs. The API
-- must never expose the private spec, score key, or result to the candidate.
CREATE FUNCTION public.psych_candidate_context(p_capability_hash text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.psych_assignments%ROWTYPE;
BEGIN
 PERFORM talent_private.require_psych_dev();
 IF p_capability_hash IS NULL OR p_capability_hash !~ '^[0-9a-f]{64}$' THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 SELECT * INTO a FROM talent_private.psych_assignments WHERE capability_hash=p_capability_hash AND status<>'revoked';
 IF NOT FOUND OR NOT EXISTS(SELECT 1 FROM public.talent_roles WHERE id=a.job_id AND client_id=a.client_id AND owner_id=a.owner_id AND status='Active')
 THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 PERFORM talent_private.require_psych_hunt(a.candidate_kind);
 IF a.candidate_kind='hunt' THEN
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=a.candidate_id AND job_id=a.job_id;
 ELSE
  PERFORM 1 FROM public.talent_applications WHERE id=a.candidate_id AND job_id=a.job_id;
 END IF;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 RETURN jsonb_build_object('id',a.id,'status',a.status,'response_version',a.response_version,'presentation',a.presentation,'spec',a.spec,'candidate_kind',a.candidate_kind);
END $$;

CREATE FUNCTION talent_private.psych_valid_responses(p_spec jsonb,p_responses jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE entry jsonb; q jsonb; v jsonb; n integer;
BEGIN
 IF jsonb_typeof(p_responses) IS DISTINCT FROM 'array' OR jsonb_array_length(p_responses)<>jsonb_array_length(p_spec->'items') OR octet_length(p_responses::text)>100000 THEN RETURN false; END IF;
 SELECT count(DISTINCT x->>'item_id') INTO n FROM jsonb_array_elements(p_responses) x;
 IF n<>jsonb_array_length(p_responses) THEN RETURN false; END IF;
 FOR entry IN SELECT value FROM jsonb_array_elements(p_responses) LOOP
  IF jsonb_typeof(entry) IS DISTINCT FROM 'object' OR entry - 'item_id' - 'value' <> '{}'::jsonb OR jsonb_typeof(entry->'item_id') IS DISTINCT FROM 'string' THEN RETURN false; END IF;
  SELECT value INTO q FROM jsonb_array_elements(p_spec->'items') WHERE value->>'id'=entry->>'item_id';
  IF NOT FOUND THEN RETURN false; END IF;
  v:=entry->'value';
  IF q->>'part'='A' THEN
   IF jsonb_typeof(v) IS DISTINCT FROM 'string' OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(q->'options') o WHERE o->>'id'=entry->>'value') THEN RETURN false; END IF;
  ELSIF q->>'part'='B' THEN
   IF jsonb_typeof(v) IS DISTINCT FROM 'number' OR v::text !~ '^[1-5]$' THEN RETURN false; END IF;
  ELSE
   IF jsonb_typeof(v) IS DISTINCT FROM 'string' OR char_length(btrim(entry->>'value')) NOT BETWEEN 1 AND 2000 THEN RETURN false; END IF;
  END IF;
 END LOOP;
 RETURN true;
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
REVOKE ALL ON FUNCTION talent_private.psych_valid_responses(jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.psych_submit(p_capability_hash text,p_request_id uuid,p_expected_version integer,p_responses jsonb,p_result jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE a talent_private.psych_assignments%ROWTYPE; prior talent_private.psych_response_versions%ROWTYPE; next_version integer;
BEGIN
 PERFORM talent_private.require_psych_dev();
 IF p_capability_hash IS NULL OR p_capability_hash !~ '^[0-9a-f]{64}$' OR p_request_id IS NULL OR p_expected_version IS NULL OR p_expected_version<0
 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid submission.'; END IF;
 SELECT * INTO a FROM talent_private.psych_assignments WHERE capability_hash=p_capability_hash FOR UPDATE;
 IF NOT FOUND OR a.status='revoked' THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 PERFORM talent_private.require_psych_hunt(a.candidate_kind);
 PERFORM 1 FROM public.talent_roles WHERE id=a.job_id AND client_id=a.client_id AND owner_id=a.owner_id AND status='Active' FOR SHARE NOWAIT;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 IF a.candidate_kind='hunt' THEN
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=a.candidate_id AND job_id=a.job_id FOR SHARE NOWAIT;
 ELSE
  PERFORM 1 FROM public.talent_applications WHERE id=a.candidate_id AND job_id=a.job_id FOR SHARE NOWAIT;
 END IF;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
 SELECT * INTO prior FROM talent_private.psych_response_versions WHERE request_id=p_request_id;
 IF FOUND THEN
  IF prior.assignment_id<>a.id OR prior.capability_hash<>p_capability_hash OR prior.base_version<>p_expected_version OR prior.responses IS DISTINCT FROM p_responses OR prior.result IS DISTINCT FROM p_result
  THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Submission request conflict.'; END IF;
  RETURN jsonb_build_object('id',a.id,'status','completed','response_version',prior.version);
 END IF;
 IF a.status<>'pending' OR a.response_version<>p_expected_version THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment already completed or changed.'; END IF;
 IF NOT talent_private.psych_valid_responses(a.spec,p_responses) OR jsonb_typeof(p_result) IS DISTINCT FROM 'object' OR octet_length(p_result::text)>100000
 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assessment responses.'; END IF;
 next_version:=a.response_version+1;
 INSERT INTO talent_private.psych_response_versions(assignment_id,version,request_id,capability_hash,base_version,responses,result)
 VALUES(a.id,next_version,p_request_id,p_capability_hash,p_expected_version,p_responses,p_result);
 UPDATE talent_private.psych_assignments SET status='completed',response_version=next_version WHERE id=a.id;
 INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) VALUES(a.id,'submitted',NULL);
 RETURN jsonb_build_object('id',a.id,'status','completed','response_version',next_version);
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Submission request conflict.';
 WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;

REVOKE ALL ON FUNCTION public.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid),public.psych_list_templates(uuid,uuid),public.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid),public.psych_list_assignments(uuid,uuid,text,uuid),public.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid),public.psych_revoke(uuid,uuid,uuid,bigint,integer),public.psych_get_history(uuid,uuid,uuid),public.psych_get_assignment(uuid,uuid,uuid),public.psych_candidate_context(text),public.psych_submit(text,uuid,integer,jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.psych_list_templates(uuid,uuid),public.psych_list_assignments(uuid,uuid,text,uuid),public.psych_revoke(uuid,uuid,uuid,bigint,integer),public.psych_get_history(uuid,uuid,uuid),public.psych_get_assignment(uuid,uuid,uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid),public.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid),public.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid),public.psych_candidate_context(text),public.psych_submit(text,uuid,integer,jsonb,jsonb) TO service_role;
