-- Independent HUNT evidence is a recruiter assertion, never a search result,
-- verified identity, or proof that the factual claims are true.
-- A second, database-enforced opt-in protects direct PostgREST RPC access.
-- The migration leaves this disabled; only a database administrator can enable
-- it after reviewing the isolated development environment and data policy.
CREATE TABLE talent_private.assessment_dev_gate (
  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
  enabled boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.assessment_dev_gate(singleton) VALUES(true);
REVOKE ALL ON talent_private.assessment_dev_gate FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION talent_private.require_assessment_dev_enabled() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton AND enabled FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Assessment development feature unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_assessment_dev_enabled() FROM PUBLIC,anon,authenticated,service_role;

CREATE TABLE talent_private.assessment_generation_quota (
  actor_id uuid NOT NULL,
  reserved_at timestamptz NOT NULL
);
REVOKE ALL ON talent_private.assessment_generation_quota FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE public.talent_hunt_assessment_requests (
  id uuid PRIMARY KEY,
  candidate_id uuid NOT NULL REFERENCES public.talent_hunt_candidates(id) ON DELETE RESTRICT,
  job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
  actor_id uuid NOT NULL,
  session_id uuid NOT NULL,
  competency_revision integer NOT NULL,
  competency_framework jsonb NOT NULL,
  evidence_text text NOT NULL,
  evidence_source text NOT NULL DEFAULT 'recruiter_submitted_unverified'
    CHECK (evidence_source = 'recruiter_submitted_unverified'),
  state text NOT NULL CHECK (state IN ('pending','complete','failed')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX hunt_assessment_requests_candidate_idx ON public.talent_hunt_assessment_requests(candidate_id,created_at DESC);

CREATE TABLE public.talent_hunt_assessments (
  id uuid PRIMARY KEY REFERENCES public.talent_hunt_assessment_requests(id) ON DELETE RESTRICT,
  candidate_id uuid NOT NULL REFERENCES public.talent_hunt_candidates(id) ON DELETE RESTRICT,
  job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
  version integer NOT NULL CHECK (version > 0),
  competency_revision integer NOT NULL,
  competency_framework jsonb NOT NULL,
  evidence_text text NOT NULL,
  evidence_source text NOT NULL CHECK (evidence_source = 'recruiter_submitted_unverified'),
  model_id text NOT NULL,
  rubric_version text NOT NULL,
  assessment_result jsonb NOT NULL,
  overall_score numeric(5,2),
  coverage numeric(5,2) NOT NULL,
  generated_by uuid NOT NULL,
  generated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE(candidate_id,version),
  CHECK ((coverage=100 AND overall_score BETWEEN 0 AND 100) OR (coverage<100 AND coverage>=0 AND overall_score IS NULL))
);
CREATE INDEX hunt_assessments_candidate_idx ON public.talent_hunt_assessments(candidate_id,version DESC);

CREATE TABLE public.talent_hunt_assessment_overrides (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  candidate_id uuid NOT NULL REFERENCES public.talent_hunt_candidates(id) ON DELETE RESTRICT,
  assessment_id uuid NOT NULL REFERENCES public.talent_hunt_assessments(id) ON DELETE RESTRICT,
  actor_id uuid NOT NULL,
  competency_name text NOT NULL,
  previous_value jsonb NOT NULL,
  updated_value jsonb NOT NULL,
  reason text NOT NULL CHECK (char_length(reason)<=1000 AND NOT talent_private.hunt_has_forbidden_controls(reason)
    AND reason ~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX hunt_assessment_override_idx ON public.talent_hunt_assessment_overrides(candidate_id,assessment_id,competency_name,id DESC);
ALTER TABLE public.talent_hunt_assessment_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.talent_hunt_assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.talent_hunt_assessment_overrides ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.talent_hunt_assessment_requests,public.talent_hunt_assessments,public.talent_hunt_assessment_overrides FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE public.talent_hunt_assessment_overrides_id_seq FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.reserve_hunt_assessment(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_request_id uuid,
  p_evidence_text text,p_evidence_attested boolean,p_not_search_snippet boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; sess uuid; req public.talent_hunt_assessment_requests%ROWTYPE; role_row public.talent_roles%ROWTYPE;
  now_at timestamptz; actor_count bigint; global_count bigint;
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  actor := talent_private.lock_hunt_job(p_client_id,p_job_id);
  sess := (auth.jwt()->>'session_id')::uuid;
  IF p_request_id IS NULL OR p_candidate_id IS NULL OR p_evidence_attested IS DISTINCT FROM true OR p_not_search_snippet IS DISTINCT FROM true
     OR p_evidence_text IS NULL OR p_evidence_text IS DISTINCT FROM btrim(p_evidence_text)
     OR char_length(p_evidence_text) NOT BETWEEN 1 AND 10000 OR octet_length(p_evidence_text)>40000
     OR talent_private.hunt_has_forbidden_controls(replace(p_evidence_text,E'\n',''))
     OR p_evidence_text !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'
  THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid independent evidence.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  SELECT * INTO req FROM public.talent_hunt_assessment_requests WHERE id=p_request_id;
  IF FOUND THEN
    IF req.candidate_id IS DISTINCT FROM p_candidate_id OR req.job_id IS DISTINCT FROM p_job_id OR req.actor_id IS DISTINCT FROM actor
       OR req.evidence_text IS DISTINCT FROM p_evidence_text THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request conflict.';
    END IF;
    IF req.state='complete' THEN RETURN jsonb_build_object('state','complete','assessment',
      (SELECT to_jsonb(a) FROM public.talent_hunt_assessments a WHERE a.id=req.id)); END IF;
    RETURN jsonb_build_object('state',req.state);
  END IF;
  IF EXISTS (SELECT 1 FROM public.talent_hunt_assessment_requests WHERE candidate_id=p_candidate_id AND state='pending')
    THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment already in progress.'; END IF;
  SELECT * INTO role_row FROM public.talent_roles WHERE id=p_job_id AND client_id=p_client_id AND owner_id=actor AND status='Active';
  IF NOT FOUND OR role_row.competency_approved_at IS NULL OR role_row.competency_approved_by IS DISTINCT FROM actor
     OR public.valid_competency_framework(role_row.competency_framework) IS DISTINCT FROM true THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Approved assessment criteria unavailable.';
  END IF;
  PERFORM pg_advisory_xact_lock(1786089476,1213546069);
  now_at := clock_timestamp();
  DELETE FROM talent_private.assessment_generation_quota WHERE reserved_at <= now_at-interval '60 seconds';
  SELECT count(*) FILTER (WHERE actor_id=actor),count(*) INTO actor_count,global_count FROM talent_private.assessment_generation_quota;
  IF actor_count>=3 OR global_count>=10 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Assessment limit reached.'; END IF;
  INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at) VALUES(actor,now_at);
  INSERT INTO public.talent_hunt_assessment_requests(id,candidate_id,job_id,actor_id,session_id,competency_revision,competency_framework,evidence_text,state,created_at)
  VALUES(p_request_id,p_candidate_id,p_job_id,actor,sess,role_row.competency_revision,role_row.competency_framework,p_evidence_text,'pending',now_at)
  ON CONFLICT(id) DO NOTHING RETURNING * INTO req;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request conflict.'; END IF;
  RETURN jsonb_build_object('state','created','request_id',p_request_id,'competency_revision',role_row.competency_revision,
    'competency_framework',role_row.competency_framework,'evidence_text',p_evidence_text,'evidence_source','recruiter_submitted_unverified');
END $$;

-- Only the backend service can finalize. It supplies the verified recruiter and
-- session, then the database independently locks and checks all ownership.
CREATE FUNCTION public.finalize_hunt_assessment(p_request_id uuid,p_recruiter_id uuid,p_session_id uuid,
  p_model_id text,p_rubric_version text,p_assessment_result jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE req public.talent_hunt_assessment_requests%ROWTYPE; saved public.talent_hunt_assessments%ROWTYPE;
  item jsonb; ev jsonb; missing jsonb; name text; weight integer; score numeric; seen text[]:=ARRAY[]::text[];
  seen_quotes text[]; coverage integer:=0; weighted numeric:=0; overall numeric; next_version integer;
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  IF p_request_id IS NULL OR p_recruiter_id IS NULL OR p_session_id IS NULL
     OR p_model_id IS NULL OR char_length(btrim(p_model_id)) NOT BETWEEN 1 AND 120
     OR p_rubric_version IS NULL OR char_length(btrim(p_rubric_version)) NOT BETWEEN 1 AND 64
  THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assessment details.'; END IF;
  PERFORM 1 FROM auth.sessions WHERE id=p_session_id AND user_id=p_recruiter_id
    AND (not_after IS NULL OR not_after>statement_timestamp()) FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session expired or invalid.'; END IF;
  SELECT * INTO req FROM public.talent_hunt_assessment_requests WHERE id=p_request_id;
  IF NOT FOUND OR req.actor_id IS DISTINCT FROM p_recruiter_id OR req.session_id IS DISTINCT FROM p_session_id
    THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment request unavailable.'; END IF;
  PERFORM 1 FROM public.talent_roles WHERE id=req.job_id AND owner_id=p_recruiter_id AND status='Active'
    AND competency_revision=req.competency_revision AND competency_framework=req.competency_framework FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment criteria changed.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=req.candidate_id AND job_id=req.job_id FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  SELECT * INTO req FROM public.talent_hunt_assessment_requests WHERE id=p_request_id FOR UPDATE;
  IF req.state='complete' THEN
    SELECT * INTO saved FROM public.talent_hunt_assessments WHERE id=p_request_id;
    IF NOT FOUND OR saved.model_id IS DISTINCT FROM btrim(p_model_id) OR saved.rubric_version IS DISTINCT FROM btrim(p_rubric_version)
       OR saved.assessment_result IS DISTINCT FROM p_assessment_result
      THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request conflict.'; END IF;
    RETURN to_jsonb(saved);
  END IF;
  IF req.state IS DISTINCT FROM 'pending'
    THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment request is not pending.'; END IF;
  IF jsonb_typeof(p_assessment_result) IS DISTINCT FROM 'object'
     OR jsonb_typeof(p_assessment_result->'competencies') IS DISTINCT FROM 'array'
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid assessment result.'; END IF;
  IF p_assessment_result-'competencies'<>'{}'::jsonb OR octet_length(p_assessment_result::text)>300000
     OR jsonb_array_length(p_assessment_result->'competencies')<>jsonb_array_length(req.competency_framework->'competencies')
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Assessment does not match the framework.'; END IF;
  FOR item IN SELECT value FROM jsonb_array_elements(p_assessment_result->'competencies') LOOP
    IF jsonb_typeof(item) IS DISTINCT FROM 'object' OR jsonb_typeof(item->'competency_name') IS DISTINCT FROM 'string'
       OR jsonb_typeof(item->'evidence') IS DISTINCT FROM 'array' OR jsonb_typeof(item->'missing_evidence') IS DISTINCT FROM 'array'
       OR jsonb_typeof(item->'rationale') IS DISTINCT FROM 'string' OR NOT (item?'score')
      THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid competency assessment.'; END IF;
    IF item-ARRAY['competency_name','score','evidence','missing_evidence','rationale']<>'{}'::jsonb
       OR jsonb_array_length(item->'evidence')>5 OR jsonb_array_length(item->'missing_evidence')>5
       OR char_length(btrim(item->>'rationale')) NOT BETWEEN 1 AND 1000
      THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid competency assessment.'; END IF;
    name:=item->>'competency_name';
    IF name=ANY(seen) THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Duplicate competency.'; END IF;
    seen:=array_append(seen,name);
    SELECT (x->>'weight')::integer INTO weight FROM jsonb_array_elements(req.competency_framework->'competencies') x WHERE x->>'name'=name;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Unknown competency.'; END IF;
    seen_quotes:=ARRAY[]::text[];
    FOR ev IN SELECT value FROM jsonb_array_elements(item->'evidence') LOOP
      IF jsonb_typeof(ev) IS DISTINCT FROM 'object' OR ev-ARRAY['source','question_id','quote']<>'{}'::jsonb
         OR ev->>'source' IS DISTINCT FROM 'recruiter_submitted_unverified' OR ev->'question_id' IS DISTINCT FROM 'null'::jsonb
         OR jsonb_typeof(ev->'quote') IS DISTINCT FROM 'string' OR char_length(btrim(ev->>'quote')) NOT BETWEEN 1 AND 500
         OR position((ev->>'quote') IN req.evidence_text)=0 OR (ev->>'quote')=ANY(seen_quotes)
        THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Unverifiable evidence reference.'; END IF;
      seen_quotes:=array_append(seen_quotes,ev->>'quote');
    END LOOP;
    FOR missing IN SELECT value FROM jsonb_array_elements(item->'missing_evidence') LOOP
      IF jsonb_typeof(missing) IS DISTINCT FROM 'string' OR char_length(btrim(missing#>>'{}')) NOT BETWEEN 1 AND 500
        THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid missing evidence.'; END IF;
    END LOOP;
    IF jsonb_typeof(item->'score')='null' THEN
      IF jsonb_array_length(item->'missing_evidence')=0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Missing score needs an explanation.'; END IF;
      CONTINUE;
    END IF;
    IF jsonb_typeof(item->'score') IS DISTINCT FROM 'number' THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid score.'; END IF;
    score:=(item->>'score')::numeric;
    IF score NOT BETWEEN 0 AND 100 OR score<>trunc(score) OR jsonb_array_length(item->'evidence')=0
      THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Score requires supporting evidence.'; END IF;
    coverage:=coverage+weight; weighted:=weighted+weight*score/100;
  END LOOP;
  IF coverage=100 THEN overall:=round(weighted,2); END IF;
  SELECT COALESCE(max(version),0)+1 INTO next_version FROM public.talent_hunt_assessments WHERE candidate_id=req.candidate_id;
  INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,version,competency_revision,competency_framework,evidence_text,evidence_source,
    model_id,rubric_version,assessment_result,overall_score,coverage,generated_by)
  VALUES(req.id,req.candidate_id,req.job_id,next_version,req.competency_revision,req.competency_framework,req.evidence_text,req.evidence_source,
    btrim(p_model_id),btrim(p_rubric_version),p_assessment_result,overall,coverage,p_recruiter_id) RETURNING * INTO saved;
  UPDATE public.talent_hunt_assessment_requests SET state='complete' WHERE id=req.id;
  RETURN to_jsonb(saved);
END $$;

CREATE FUNCTION public.fail_hunt_assessment(p_request_id uuid,p_recruiter_id uuid,p_session_id uuid)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE req public.talent_hunt_assessment_requests%ROWTYPE;
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  PERFORM 1 FROM auth.sessions WHERE id=p_session_id AND user_id=p_recruiter_id
    AND (not_after IS NULL OR not_after>statement_timestamp()) FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session expired or invalid.'; END IF;
  SELECT * INTO req FROM public.talent_hunt_assessment_requests WHERE id=p_request_id;
  IF NOT FOUND OR req.actor_id IS DISTINCT FROM p_recruiter_id OR req.session_id IS DISTINCT FROM p_session_id
    THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment request unavailable.'; END IF;
  PERFORM 1 FROM public.talent_roles WHERE id=req.job_id AND owner_id=p_recruiter_id AND status='Active' FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment request unavailable.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=req.candidate_id AND job_id=req.job_id FOR UPDATE;
  UPDATE public.talent_hunt_assessment_requests SET state='failed' WHERE id=p_request_id AND state='pending';
  RETURN FOUND;
END $$;

CREATE FUNCTION public.get_hunt_assessment(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_offset integer DEFAULT 0,p_assessment_id uuid DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; assessment public.talent_hunt_assessments%ROWTYPE; events jsonb; overrides jsonb; more boolean;
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  IF p_assessment_id IS NULL THEN
    SELECT * INTO assessment FROM public.talent_hunt_assessments WHERE candidate_id=p_candidate_id ORDER BY version DESC LIMIT 1;
  ELSE
    SELECT * INTO assessment FROM public.talent_hunt_assessments WHERE candidate_id=p_candidate_id AND id=p_assessment_id;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Assessment unavailable.'; END IF;
  END IF;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.id DESC),'[]'::jsonb) INTO events FROM
    (SELECT id,assessment_id,competency_name,previous_value,updated_value,reason,actor_id,created_at
     FROM public.talent_hunt_assessment_overrides WHERE candidate_id=p_candidate_id ORDER BY id DESC LIMIT 50 OFFSET p_offset) x;
  SELECT EXISTS(SELECT 1 FROM public.talent_hunt_assessment_overrides WHERE candidate_id=p_candidate_id ORDER BY id DESC OFFSET p_offset+50 LIMIT 1) INTO more;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.competency_name),'[]'::jsonb) INTO overrides FROM
    (SELECT DISTINCT ON (competency_name) competency_name,updated_value AS score,id AS event_id
     FROM public.talent_hunt_assessment_overrides WHERE candidate_id=p_candidate_id AND assessment_id=assessment.id ORDER BY competency_name,id DESC) x;
  RETURN jsonb_build_object('assessment',CASE WHEN assessment.id IS NULL THEN NULL ELSE to_jsonb(assessment) END,
    'overrides',overrides,'events',events,'has_more',more,
    'is_latest',assessment.id IS NOT NULL AND assessment.id=(SELECT id FROM public.talent_hunt_assessments WHERE candidate_id=p_candidate_id ORDER BY version DESC LIMIT 1));
END $$;

CREATE FUNCTION public.list_hunt_assessments(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; versions jsonb; more boolean;
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.version DESC),'[]'::jsonb) INTO versions FROM
    (SELECT id,version,model_id,rubric_version,overall_score,coverage,generated_by,generated_at
     FROM public.talent_hunt_assessments WHERE candidate_id=p_candidate_id ORDER BY version DESC LIMIT 25 OFFSET p_offset) x;
  SELECT EXISTS(SELECT 1 FROM public.talent_hunt_assessments WHERE candidate_id=p_candidate_id ORDER BY version DESC OFFSET p_offset+25 LIMIT 1) INTO more;
  RETURN jsonb_build_object('assessments',versions,'has_more',more);
END $$;

CREATE FUNCTION public.override_hunt_competency_score(p_client_id uuid,p_job_id uuid,p_candidate_id uuid,p_expected_assessment_id uuid,
  p_competency_name text,p_expected_score integer,p_expected_event_id bigint,p_new_score integer,p_reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; assessment public.talent_hunt_assessments%ROWTYPE; ai_score jsonb; previous integer; previous_event bigint; event_id bigint;
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_candidate_id IS NULL OR p_expected_assessment_id IS NULL OR p_competency_name IS NULL
     OR char_length(btrim(p_competency_name)) NOT BETWEEN 1 AND 120 OR p_new_score IS NULL OR p_new_score NOT BETWEEN 0 AND 100
     OR (p_expected_score IS NOT NULL AND p_expected_score NOT BETWEEN 0 AND 100)
     OR (p_expected_event_id IS NOT NULL AND p_expected_event_id<1) OR p_reason IS NULL OR char_length(p_reason)>1000
     OR talent_private.hunt_has_forbidden_controls(p_reason) OR p_reason !~ U&'[^[:space:]\00A0\1680\2000-\200F\2028\2029\202F\205F\2060\3000\FEFF]'
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid score override.'; END IF;
  PERFORM 1 FROM public.talent_hunt_candidates WHERE id=p_candidate_id AND job_id=p_job_id FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  SELECT * INTO assessment FROM public.talent_hunt_assessments WHERE candidate_id=p_candidate_id ORDER BY version DESC LIMIT 1;
  IF assessment.id IS DISTINCT FROM p_expected_assessment_id THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment changed; reload.'; END IF;
  SELECT item->'score' INTO ai_score FROM jsonb_array_elements(assessment.assessment_result->'competencies') item WHERE item->>'competency_name'=p_competency_name;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Unknown competency.'; END IF;
  SELECT (updated_value#>>'{}')::integer,id INTO previous,previous_event FROM public.talent_hunt_assessment_overrides
    WHERE candidate_id=p_candidate_id AND assessment_id=assessment.id AND competency_name=p_competency_name ORDER BY id DESC LIMIT 1;
  IF NOT FOUND THEN previous:=(ai_score#>>'{}')::integer; END IF;
  IF previous IS DISTINCT FROM p_expected_score OR previous_event IS DISTINCT FROM p_expected_event_id THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Score changed; reload.'; END IF;
  IF previous IS NOT DISTINCT FROM p_new_score THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Score unchanged.'; END IF;
  INSERT INTO public.talent_hunt_assessment_overrides(candidate_id,assessment_id,actor_id,competency_name,previous_value,updated_value,reason)
    VALUES(p_candidate_id,assessment.id,actor,p_competency_name,COALESCE(to_jsonb(previous),'null'::jsonb),to_jsonb(p_new_score),btrim(p_reason)) RETURNING id INTO event_id;
  RETURN jsonb_build_object('assessment_id',assessment.id,'competency_name',p_competency_name,'score',p_new_score,'event_id',event_id);
END $$;

REVOKE ALL ON FUNCTION public.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean),
 public.get_hunt_assessment(uuid,uuid,uuid,integer,uuid),public.list_hunt_assessments(uuid,uuid,uuid,integer),
 public.override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text),
 public.finalize_hunt_assessment(uuid,uuid,uuid,text,text,jsonb),public.fail_hunt_assessment(uuid,uuid,uuid)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean),
 public.get_hunt_assessment(uuid,uuid,uuid,integer,uuid),public.list_hunt_assessments(uuid,uuid,uuid,integer),
 public.override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.finalize_hunt_assessment(uuid,uuid,uuid,text,text,jsonb),
 public.fail_hunt_assessment(uuid,uuid,uuid) TO service_role;
