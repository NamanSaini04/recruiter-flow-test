-- Recruiter-recorded interviews: isolated development is explicitly gated.
-- The actor is the authenticated recruiter, never a claimed interviewer.
-- No calendar, video, transcript, candidate stage or AI-score mutation occurs.
CREATE TABLE talent_private.interview_dev_gate (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 enabled boolean NOT NULL DEFAULT false,
 hunt_enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.interview_dev_gate(singleton) VALUES (true);
REVOKE ALL ON talent_private.interview_dev_gate FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.require_interview_dev() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM 1 FROM talent_private.interview_dev_gate WHERE singleton AND enabled FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Interview functionality unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_interview_dev() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.require_interview_hunt(p_kind text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_kind='hunt' THEN
  PERFORM talent_private.require_assessment_dev_enabled();
  PERFORM 1 FROM talent_private.interview_dev_gate WHERE singleton AND enabled AND hunt_enabled FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='HUNT interview unavailable.'; END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_interview_hunt(text) FROM PUBLIC,anon,authenticated,service_role;

CREATE TABLE talent_private.interviews (
 id uuid PRIMARY KEY,
 client_id uuid NOT NULL,
 job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
 owner_id uuid NOT NULL,
 candidate_kind text NOT NULL CHECK(candidate_kind IN ('apply','hunt')),
 candidate_id uuid NOT NULL,
 status text NOT NULL CHECK(status IN ('scheduled','completed','cancelled')),
 revision integer NOT NULL CHECK(revision BETWEEN 1 AND 2147483647),
 scheduled_at timestamptz NOT NULL,
 duration_minutes integer NOT NULL CHECK(duration_minutes BETWEEN 1 AND 480),
 interviewer_name text NOT NULL,
 notes text NOT NULL DEFAULT '',
 questions jsonb NOT NULL,
 answers jsonb NOT NULL DEFAULT '[]'::jsonb,
 evaluations jsonb NOT NULL DEFAULT '[]'::jsonb,
 framework_revision integer NOT NULL CHECK(framework_revision>=0),
 framework jsonb NOT NULL,
 framework_approved_at timestamptz NOT NULL,
 framework_approved_by uuid NOT NULL,
 create_request jsonb NOT NULL,
 created_by uuid NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_by uuid NOT NULL,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX interviews_candidate ON talent_private.interviews(job_id,candidate_kind,candidate_id,created_at DESC,id DESC);
CREATE TABLE talent_private.interview_versions (
 interview_id uuid NOT NULL REFERENCES talent_private.interviews(id) ON DELETE RESTRICT,
 revision integer NOT NULL CHECK(revision BETWEEN 1 AND 2147483647),
 request_id uuid NOT NULL UNIQUE,
 request jsonb NOT NULL,
 action text NOT NULL CHECK(action IN ('created','updated')),
 actor_id uuid NOT NULL,
 created_at timestamptz NOT NULL,
 record jsonb NOT NULL,
 PRIMARY KEY(interview_id,revision)
);
REVOKE ALL ON talent_private.interviews,talent_private.interview_versions FROM PUBLIC,anon,authenticated,service_role;

-- Line breaks and tabs are permitted, but controls/format characters cannot
-- spoof identities or hide empty reason/evidence fields.
CREATE FUNCTION talent_private.valid_interview_text(p_value text,p_max integer,p_required boolean) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
 SELECT p_value IS NOT NULL AND char_length(p_value)<=p_max
  AND NOT talent_private.hunt_has_forbidden_controls(replace(replace(p_value,E'\n',''),E'\t',''))
  AND (NOT p_required OR p_value ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]')
$$;
REVOKE ALL ON FUNCTION talent_private.valid_interview_text(text,integer,boolean) FROM PUBLIC,anon,authenticated,service_role;

-- PostgREST callers can reach RPCs directly. Accept only a bounded RFC 3339
-- timestamp with an explicit UTC offset; never interpret a naive local time
-- using the database session's timezone.
CREATE FUNCTION talent_private.parse_interview_time(p_value text) RETURNS timestamptz
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE result timestamptz;
BEGIN
 IF p_value IS NULL OR right(p_value,6)='-00:00'
    OR p_value !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?(Z|[+-](0[0-9]|1[0-3]):[0-5][0-9]|[+-]14:00)$' THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Interview time requires an explicit timezone.';
 END IF;
 BEGIN
  result:=p_value::timestamptz;
 EXCEPTION WHEN invalid_datetime_format OR datetime_field_overflow OR invalid_time_zone_displacement_value THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview time.';
 END;
 IF NOT isfinite(result) THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview time.'; END IF;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION talent_private.parse_interview_time(text) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.interview_source(p_job_id uuid,p_kind text,p_candidate_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_kind='apply' THEN
  PERFORM 1 FROM public.talent_applications WHERE id=p_candidate_id AND job_id=p_job_id FOR SHARE NOWAIT;
 ELSIF p_kind='hunt' THEN
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR SHARE NOWAIT;
 ELSE
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview source.';
 END IF;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate is being changed; retry.';
END $$;
REVOKE ALL ON FUNCTION talent_private.interview_source(uuid,text,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.valid_interview_guide(p_framework jsonb,p_questions jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE q jsonb; n integer; competency jsonb;
BEGIN
 IF public.valid_competency_framework(p_framework) IS DISTINCT FROM true OR jsonb_typeof(p_questions) IS DISTINCT FROM 'array'
    OR jsonb_array_length(p_questions) NOT BETWEEN 1 AND 30 OR octet_length(p_questions::text)>100000 THEN RETURN false; END IF;
 SELECT count(DISTINCT (x->>'id')::uuid) INTO n FROM jsonb_array_elements(p_questions) x;
 IF n<>jsonb_array_length(p_questions) THEN RETURN false; END IF;
 FOR q IN SELECT value FROM jsonb_array_elements(p_questions) LOOP
  IF jsonb_typeof(q) IS DISTINCT FROM 'object' OR q - 'id' - 'competency_name' - 'question' <> '{}'::jsonb
     OR jsonb_typeof(q->'id') IS DISTINCT FROM 'string'
     OR (q->>'id') !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
     OR jsonb_typeof(q->'competency_name') IS DISTINCT FROM 'string'
     OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(p_framework->'competencies') c WHERE c->>'name'=q->>'competency_name')
     OR jsonb_typeof(q->'question') IS DISTINCT FROM 'string'
     OR NOT talent_private.valid_interview_text(q->>'question',1000,true) THEN RETURN false; END IF;
 END LOOP;
 FOR competency IN SELECT value FROM jsonb_array_elements(p_framework->'competencies') LOOP
  IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(p_questions) x WHERE x->>'competency_name'=competency->>'name') THEN RETURN false; END IF;
 END LOOP;
 RETURN true;
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
REVOKE ALL ON FUNCTION talent_private.valid_interview_guide(jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.valid_interview_evidence(p_framework jsonb,p_questions jsonb,p_answers jsonb,p_evaluations jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
DECLARE row jsonb; n integer;
BEGIN
 IF jsonb_typeof(p_answers) IS DISTINCT FROM 'array' OR jsonb_array_length(p_answers)>30
    OR jsonb_typeof(p_evaluations) IS DISTINCT FROM 'array' OR jsonb_array_length(p_evaluations)>10
    OR octet_length(p_answers::text)+octet_length(p_evaluations::text)>100000 THEN RETURN false; END IF;
 SELECT count(DISTINCT (x->>'question_id')::uuid) INTO n FROM jsonb_array_elements(p_answers) x;
 IF n<>jsonb_array_length(p_answers) THEN RETURN false; END IF;
 FOR row IN SELECT value FROM jsonb_array_elements(p_answers) LOOP
  IF jsonb_typeof(row) IS DISTINCT FROM 'object' OR row - 'question_id' - 'answer' <> '{}'::jsonb
     OR jsonb_typeof(row->'question_id') IS DISTINCT FROM 'string'
     OR (row->>'question_id') !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
     OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(p_questions) q WHERE (q->>'id')::uuid=(row->>'question_id')::uuid)
     OR jsonb_typeof(row->'answer') IS DISTINCT FROM 'string'
     OR NOT talent_private.valid_interview_text(row->>'answer',2000,true) THEN RETURN false; END IF;
 END LOOP;
 SELECT count(DISTINCT x->>'competency_name') INTO n FROM jsonb_array_elements(p_evaluations) x;
 IF n<>jsonb_array_length(p_evaluations) THEN RETURN false; END IF;
 FOR row IN SELECT value FROM jsonb_array_elements(p_evaluations) LOOP
  IF jsonb_typeof(row) IS DISTINCT FROM 'object' OR row - 'competency_name' - 'rating' - 'evidence' - 'note' <> '{}'::jsonb
     OR NOT (row ?& ARRAY['competency_name','rating','evidence','note'])
     OR jsonb_typeof(row->'competency_name') IS DISTINCT FROM 'string'
     OR NOT EXISTS(SELECT 1 FROM jsonb_array_elements(p_framework->'competencies') c WHERE c->>'name'=row->>'competency_name')
     OR jsonb_typeof(row->'rating') NOT IN ('null','number')
     OR (jsonb_typeof(row->'rating')='number' AND (row->>'rating') !~ '^(0|[1-9][0-9]?|100)$')
     OR jsonb_typeof(row->'evidence') IS DISTINCT FROM 'string' OR jsonb_typeof(row->'note') IS DISTINCT FROM 'string'
     OR NOT talent_private.valid_interview_text(row->>'evidence',2000,jsonb_typeof(row->'rating')='number')
     OR NOT talent_private.valid_interview_text(row->>'note',2000,false) THEN RETURN false; END IF;
 END LOOP;
 RETURN true;
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
REVOKE ALL ON FUNCTION talent_private.valid_interview_evidence(jsonb,jsonb,jsonb,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.interview_record(p_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT jsonb_build_object('id',i.id,'candidate_kind',i.candidate_kind,'candidate_id',i.candidate_id,
  'status',i.status,'revision',i.revision,'scheduled_at',i.scheduled_at,'duration_minutes',i.duration_minutes,
  'interviewer_name',i.interviewer_name,'notes',i.notes,'questions',i.questions,'answers',i.answers,'evaluations',i.evaluations,
  'framework_revision',i.framework_revision,'framework',i.framework,'framework_approved_at',i.framework_approved_at,
  'framework_approved_by',i.framework_approved_by,'created_by',i.created_by,'created_at',i.created_at,
  'updated_by',i.updated_by,'updated_at',i.updated_at)
 FROM talent_private.interviews i WHERE i.id=p_id
$$;
REVOKE ALL ON FUNCTION talent_private.interview_record(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.create_interview(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_candidate_kind text,p_candidate_id uuid,
 p_expected_competency_revision integer,p_scheduled_at text,p_duration_minutes integer,p_interviewer_name text,p_questions jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; role_row public.talent_roles%ROWTYPE; old talent_private.interviews%ROWTYPE; request jsonb; snapshot jsonb; ts timestamptz; scheduled timestamptz;
BEGIN
 -- Existing HUNT code acquires this gate before role/candidate locks.
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_interview_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_interview_id IS NULL OR p_candidate_kind IS NULL OR p_candidate_kind NOT IN ('apply','hunt') OR p_candidate_id IS NULL
    OR p_expected_competency_revision IS NULL OR p_expected_competency_revision<0
    OR p_duration_minutes IS NULL OR p_duration_minutes NOT BETWEEN 1 AND 480
    OR p_interviewer_name IS NULL OR p_interviewer_name<>btrim(p_interviewer_name)
    OR NOT talent_private.valid_interview_text(p_interviewer_name,150,true) OR jsonb_typeof(p_questions) IS DISTINCT FROM 'array' THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview.'; END IF;
 scheduled:=talent_private.parse_interview_time(p_scheduled_at);
 PERFORM talent_private.require_interview_hunt(p_candidate_kind);
 request:=jsonb_build_object('candidate_kind',p_candidate_kind,'candidate_id',p_candidate_id,'expected_competency_revision',p_expected_competency_revision,
  'scheduled_epoch',extract(epoch FROM scheduled),'duration_minutes',p_duration_minutes,'interviewer_name',p_interviewer_name,'questions',p_questions);
 PERFORM pg_advisory_xact_lock(hashtextextended(p_interview_id::text,678231));
 SELECT * INTO old FROM talent_private.interviews WHERE id=p_interview_id FOR UPDATE;
 IF FOUND THEN
  IF old.owner_id IS DISTINCT FROM actor OR old.client_id IS DISTINCT FROM p_client_id OR old.job_id IS DISTINCT FROM p_job_id
     OR old.create_request IS DISTINCT FROM request THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview request conflict.'; END IF;
  PERFORM talent_private.interview_source(p_job_id,old.candidate_kind,old.candidate_id);
  RETURN talent_private.interview_record(old.id);
 END IF;
 IF EXISTS(SELECT 1 FROM talent_private.interview_versions WHERE request_id=p_interview_id) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Interview request conflict.'; END IF;
 SELECT * INTO role_row FROM public.talent_roles WHERE id=p_job_id AND client_id=p_client_id AND owner_id=actor AND status='Active' FOR SHARE;
 IF NOT FOUND OR role_row.competency_revision IS DISTINCT FROM p_expected_competency_revision
    OR role_row.competency_approved_at IS NULL OR role_row.competency_approved_by IS DISTINCT FROM actor
    OR public.valid_competency_framework(role_row.competency_framework) IS DISTINCT FROM true THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Approved competency framework unavailable or changed.'; END IF;
 IF NOT talent_private.valid_interview_guide(role_row.competency_framework,p_questions) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview guide.'; END IF;
 PERFORM talent_private.interview_source(p_job_id,p_candidate_kind,p_candidate_id);
 ts:=clock_timestamp();
 INSERT INTO talent_private.interviews(id,client_id,job_id,owner_id,candidate_kind,candidate_id,status,revision,scheduled_at,duration_minutes,
  interviewer_name,questions,framework_revision,framework,framework_approved_at,framework_approved_by,create_request,created_by,created_at,updated_by,updated_at)
 VALUES(p_interview_id,p_client_id,p_job_id,actor,p_candidate_kind,p_candidate_id,'scheduled',1,scheduled,p_duration_minutes,
  p_interviewer_name,p_questions,p_expected_competency_revision,role_row.competency_framework,role_row.competency_approved_at,role_row.competency_approved_by,request,actor,ts,actor,ts);
 snapshot:=talent_private.interview_record(p_interview_id);
 INSERT INTO talent_private.interview_versions(interview_id,revision,request_id,request,action,actor_id,created_at,record)
 VALUES(p_interview_id,1,p_interview_id,request,'created',actor,ts,snapshot);
 RETURN snapshot;
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview request conflict.';
 WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview is being changed; retry.';
END $$;

CREATE FUNCTION public.update_interview(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_expected_revision integer,p_request_id uuid,
 p_status text,p_scheduled_at text,p_duration_minutes integer,p_interviewer_name text,p_notes text,p_answers jsonb,p_evaluations jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; item talent_private.interviews%ROWTYPE; prior talent_private.interview_versions%ROWTYPE; request jsonb; snapshot jsonb; ts timestamptz; scheduled timestamptz;
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_interview_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_interview_id IS NULL OR p_request_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<1 OR p_expected_revision>=2147483647
    OR p_status IS NULL OR p_status NOT IN ('scheduled','completed','cancelled')
    OR p_duration_minutes IS NULL OR p_duration_minutes NOT BETWEEN 1 AND 480 OR p_interviewer_name IS NULL
    OR p_interviewer_name<>btrim(p_interviewer_name) OR NOT talent_private.valid_interview_text(p_interviewer_name,150,true)
    OR NOT talent_private.valid_interview_text(p_notes,4000,false) THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview update.'; END IF;
 scheduled:=talent_private.parse_interview_time(p_scheduled_at);
 request:=jsonb_build_object('expected_revision',p_expected_revision,'status',p_status,'scheduled_epoch',extract(epoch FROM scheduled),
  'duration_minutes',p_duration_minutes,'interviewer_name',p_interviewer_name,'notes',p_notes,'answers',p_answers,'evaluations',p_evaluations);
 PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,678231));
 SELECT * INTO item FROM talent_private.interviews WHERE id=p_interview_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor FOR UPDATE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 PERFORM talent_private.require_interview_hunt(item.candidate_kind);
 PERFORM talent_private.interview_source(p_job_id,item.candidate_kind,item.candidate_id);
 SELECT * INTO prior FROM talent_private.interview_versions WHERE request_id=p_request_id;
 IF FOUND THEN
  IF prior.interview_id IS DISTINCT FROM p_interview_id OR prior.actor_id IS DISTINCT FROM actor OR prior.action<>'updated' OR prior.request IS DISTINCT FROM request
   THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview request conflict.'; END IF;
  RETURN prior.record;
 END IF;
 IF item.revision<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview changed; reload.'; END IF;
 IF item.status='cancelled' OR (item.status='completed' AND p_status<>'completed') THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Invalid interview status change.'; END IF;
 IF NOT talent_private.valid_interview_evidence(item.framework,item.questions,p_answers,p_evaluations) THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid interview answers or evaluations.'; END IF;
 ts:=clock_timestamp();
 UPDATE talent_private.interviews SET revision=revision+1,status=p_status,scheduled_at=scheduled,duration_minutes=p_duration_minutes,
  interviewer_name=p_interviewer_name,notes=p_notes,answers=p_answers,evaluations=p_evaluations,updated_by=actor,updated_at=ts WHERE id=p_interview_id;
 snapshot:=talent_private.interview_record(p_interview_id);
 INSERT INTO talent_private.interview_versions(interview_id,revision,request_id,request,action,actor_id,created_at,record)
 VALUES(p_interview_id,p_expected_revision+1,p_request_id,request,'updated',actor,ts,snapshot);
 RETURN snapshot;
EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview request conflict.';
 WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Interview is being changed; retry.';
END $$;

CREATE FUNCTION public.list_interviews(p_client_id uuid,p_job_id uuid,p_candidate_kind text,p_candidate_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean;
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_interview_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_candidate_kind IS NULL OR p_candidate_kind NOT IN ('apply','hunt') OR p_candidate_id IS NULL OR p_offset IS NULL OR p_offset<0 OR p_offset>1000000
  THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid candidate or offset.'; END IF;
 PERFORM talent_private.require_interview_hunt(p_candidate_kind); PERFORM talent_private.interview_source(p_job_id,p_candidate_kind,p_candidate_id);
 SELECT coalesce(jsonb_agg(talent_private.interview_record(x.id) ORDER BY x.created_at DESC,x.id DESC),'[]'::jsonb) INTO items
 FROM (SELECT id,created_at FROM talent_private.interviews WHERE client_id=p_client_id AND job_id=p_job_id AND owner_id=actor
       AND candidate_kind=p_candidate_kind AND candidate_id=p_candidate_id ORDER BY created_at DESC,id DESC LIMIT 25 OFFSET p_offset) x;
 SELECT EXISTS(SELECT 1 FROM talent_private.interviews WHERE client_id=p_client_id AND job_id=p_job_id AND owner_id=actor
       AND candidate_kind=p_candidate_kind AND candidate_id=p_candidate_id ORDER BY created_at DESC,id DESC LIMIT 1 OFFSET p_offset+25) INTO more;
 RETURN jsonb_build_object('interviews',items,'has_more',more);
END $$;

CREATE FUNCTION public.get_interview(p_client_id uuid,p_job_id uuid,p_interview_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; item talent_private.interviews%ROWTYPE;
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_interview_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 SELECT * INTO item FROM talent_private.interviews WHERE id=p_interview_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 PERFORM talent_private.require_interview_hunt(item.candidate_kind); PERFORM talent_private.interview_source(p_job_id,item.candidate_kind,item.candidate_id);
 RETURN talent_private.interview_record(p_interview_id);
END $$;

CREATE FUNCTION public.get_interview_history(p_client_id uuid,p_job_id uuid,p_interview_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; item talent_private.interviews%ROWTYPE; entries jsonb; more boolean;
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM talent_private.require_interview_dev(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
 SELECT * INTO item FROM talent_private.interviews WHERE id=p_interview_id AND client_id=p_client_id AND job_id=p_job_id AND owner_id=actor FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Interview unavailable.'; END IF;
 PERFORM talent_private.require_interview_hunt(item.candidate_kind); PERFORM talent_private.interview_source(p_job_id,item.candidate_kind,item.candidate_id);
 SELECT coalesce(jsonb_agg(jsonb_build_object('revision',x.revision,'action',x.action,'actor_id',x.actor_id,'created_at',x.created_at,'record',x.record) ORDER BY x.revision DESC),'[]'::jsonb) INTO entries
 FROM (SELECT revision,action,actor_id,created_at,record FROM talent_private.interview_versions WHERE interview_id=p_interview_id ORDER BY revision DESC LIMIT 25 OFFSET p_offset) x;
 SELECT EXISTS(SELECT 1 FROM talent_private.interview_versions WHERE interview_id=p_interview_id ORDER BY revision DESC LIMIT 1 OFFSET p_offset+25) INTO more;
 RETURN jsonb_build_object('interview',talent_private.interview_record(p_interview_id),'versions',entries,'has_more',more);
END $$;

REVOKE ALL ON FUNCTION public.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb),
 public.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb),
 public.list_interviews(uuid,uuid,text,uuid,integer),public.get_interview(uuid,uuid,uuid),public.get_interview_history(uuid,uuid,uuid,integer)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb),
 public.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb),
 public.list_interviews(uuid,uuid,text,uuid,integer),public.get_interview(uuid,uuid,uuid),public.get_interview_history(uuid,uuid,uuid,integer)
 TO authenticated;
