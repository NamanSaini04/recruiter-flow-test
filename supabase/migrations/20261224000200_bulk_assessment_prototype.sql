-- Disposable isolated development only. Database administrators must provision
-- individually reviewed fictional fixtures and explicitly enable both gates.
-- No application role can change fixture data, access queue tables, or enable it.
CREATE TABLE talent_private.bulk_assessment_dev_gate (
  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
  enabled boolean NOT NULL DEFAULT false,
  provenance_ready boolean NOT NULL DEFAULT false
);
INSERT INTO talent_private.bulk_assessment_dev_gate(singleton) VALUES (true);
REVOKE ALL ON talent_private.bulk_assessment_dev_gate FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.require_bulk_assessment_dev_enabled() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  PERFORM talent_private.require_assessment_dev_enabled();
  PERFORM 1 FROM talent_private.bulk_assessment_dev_gate WHERE singleton AND enabled AND provenance_ready FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Bulk assessment development feature unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_bulk_assessment_dev_enabled() FROM PUBLIC,anon,authenticated,service_role;

-- source_snapshot is the complete to_jsonb(candidate row); context_snapshot is
-- the complete to_jsonb(APPLY assessment context), or the role row for HUNT. For APPLY,
-- cv_sha256 is a lowercase SHA-256 of the fictional PDF bytes. The worker must
-- verify it before using the CV. HUNT evidence and every draft are explicitly
-- fictional administrator-provisioned fixtures; they are never browser input.
CREATE TABLE talent_private.bulk_assessment_fixtures (
  kind text NOT NULL CHECK(kind IN ('hunt','apply')),
  candidate_id uuid NOT NULL,
  job_id uuid NOT NULL,
  source_snapshot jsonb NOT NULL CHECK(jsonb_typeof(source_snapshot)='object'),
  context_snapshot jsonb,
  cv_sha256 text,
  evidence_text text,
  mock_draft jsonb NOT NULL CHECK(jsonb_typeof(mock_draft)='object' AND octet_length(mock_draft::text)<=100000),
  expected_result jsonb NOT NULL CHECK(jsonb_typeof(expected_result)='object' AND octet_length(expected_result::text)<=100000),
  PRIMARY KEY(kind,candidate_id),
  CHECK((kind='hunt' AND context_snapshot IS NOT NULL AND jsonb_typeof(context_snapshot)='object' AND cv_sha256 IS NULL
         AND evidence_text IS NOT NULL AND evidence_text=btrim(evidence_text)
         AND char_length(evidence_text) BETWEEN 1 AND 10000 AND octet_length(evidence_text)<=40000
         AND NOT talent_private.hunt_has_forbidden_controls(replace(evidence_text,E'\n','')))
     OR (kind='apply' AND context_snapshot IS NOT NULL AND jsonb_typeof(context_snapshot)='object' AND cv_sha256 IS NOT NULL AND cv_sha256 ~ '^[0-9a-f]{64}$' AND evidence_text IS NULL))
);
REVOKE ALL ON talent_private.bulk_assessment_fixtures FROM PUBLIC,anon,authenticated,service_role;

CREATE TABLE talent_private.bulk_assessment_jobs (
  id uuid PRIMARY KEY,
  client_id uuid NOT NULL,
  job_id uuid NOT NULL,
  actor_id uuid NOT NULL,
  session_id uuid NOT NULL,
  items jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  cancelled_at timestamptz
);
CREATE TABLE talent_private.bulk_assessment_cancelled_requests (
  id uuid PRIMARY KEY, client_id uuid NOT NULL, job_id uuid NOT NULL, actor_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX bulk_assessment_cancelled_owner ON talent_private.bulk_assessment_cancelled_requests(actor_id,job_id);
REVOKE ALL ON talent_private.bulk_assessment_cancelled_requests FROM PUBLIC,anon,authenticated,service_role;
CREATE INDEX bulk_assessment_jobs_owner ON talent_private.bulk_assessment_jobs(actor_id,job_id,created_at DESC,id DESC);
CREATE TABLE talent_private.bulk_assessment_items (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  batch_id uuid NOT NULL REFERENCES talent_private.bulk_assessment_jobs(id) ON DELETE RESTRICT,
  position integer NOT NULL CHECK(position BETWEEN 1 AND 100),
  kind text NOT NULL CHECK(kind IN ('hunt','apply')),
  candidate_id uuid NOT NULL,
  fixture jsonb NOT NULL,
  state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','processing','completed','failed','cancelled')),
  worker_id uuid,
  claim_token uuid,
  lease_until timestamptz,
  dispatched_at timestamptz,
  assessment_id uuid,
  finished_at timestamptz,
  UNIQUE(batch_id,position), UNIQUE(batch_id,kind,candidate_id),
  CHECK((state='completed')=(assessment_id IS NOT NULL)),
  CHECK(dispatched_at IS NULL OR state IN ('processing','completed','failed'))
);
CREATE INDEX bulk_assessment_work ON talent_private.bulk_assessment_items(state,batch_id,position);
CREATE INDEX bulk_assessment_expired_claims ON talent_private.bulk_assessment_items(lease_until,id)
  WHERE state='processing' AND dispatched_at IS NULL;
CREATE INDEX bulk_assessment_unresolved ON talent_private.bulk_assessment_items(batch_id,position)
  WHERE state='processing' AND dispatched_at IS NOT NULL;
CREATE UNIQUE INDEX bulk_assessment_one_active_candidate ON talent_private.bulk_assessment_items(kind,candidate_id)
  WHERE state IN ('pending','processing');
REVOKE ALL ON talent_private.bulk_assessment_jobs,talent_private.bulk_assessment_items FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.bulk_fixture_current(p_kind text,p_candidate_id uuid,p_job_id uuid,p_fixture jsonb)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE f talent_private.bulk_assessment_fixtures%ROWTYPE; source_row jsonb; context_row jsonb;
BEGIN
  SELECT * INTO f FROM talent_private.bulk_assessment_fixtures WHERE kind=p_kind AND candidate_id=p_candidate_id AND job_id=p_job_id FOR SHARE NOWAIT;
  IF NOT FOUND OR to_jsonb(f) IS DISTINCT FROM p_fixture THEN RETURN false; END IF;
  IF p_kind='hunt' THEN
    SELECT to_jsonb(c) INTO source_row FROM public.talent_hunt_candidates c WHERE c.id=p_candidate_id AND c.job_id=p_job_id FOR SHARE NOWAIT;
    SELECT to_jsonb(r) INTO context_row FROM public.talent_roles r WHERE r.id=p_job_id FOR SHARE NOWAIT;
  ELSE
    SELECT to_jsonb(a) INTO source_row FROM public.talent_applications a WHERE a.id=p_candidate_id AND a.job_id=p_job_id FOR SHARE NOWAIT;
    SELECT to_jsonb(c) INTO context_row FROM public.talent_application_assessment_contexts c WHERE c.application_id=p_candidate_id FOR SHARE NOWAIT;
  END IF;
  RETURN source_row IS NOT NULL AND source_row=f.source_snapshot
     AND context_row IS NOT NULL AND context_row=f.context_snapshot;
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;
REVOKE ALL ON FUNCTION talent_private.bulk_fixture_current(text,uuid,uuid,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.bulk_job_state(p_batch_id uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT CASE WHEN bool_or(state='processing') THEN 'processing'
             WHEN bool_or(state='pending') THEN 'pending'
             WHEN bool_or(state='failed') THEN 'failed'
             WHEN bool_or(state='cancelled') THEN 'cancelled'
             ELSE 'completed' END
 FROM talent_private.bulk_assessment_items WHERE batch_id=p_batch_id
$$;
REVOKE ALL ON FUNCTION talent_private.bulk_job_state(uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.create_bulk_assessment(p_client_id uuid,p_job_id uuid,p_batch_id uuid,p_items jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; sid uuid; old talent_private.bulk_assessment_jobs%ROWTYPE; entry jsonb;
 f talent_private.bulk_assessment_fixtures%ROWTYPE; candidate uuid; v_kind text; n integer:=0; clean jsonb:='[]'::jsonb;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id); sid:=(auth.jwt()->>'session_id')::uuid;
  IF p_batch_id IS NULL OR jsonb_typeof(p_items) IS DISTINCT FROM 'array' OR jsonb_array_length(p_items) NOT BETWEEN 1 AND 100
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid bulk assessment selection.'; END IF;
  FOR entry IN SELECT value FROM jsonb_array_elements(p_items) LOOP
    IF jsonb_typeof(entry) IS DISTINCT FROM 'object' OR entry - 'kind' - 'candidate_id' <> '{}'::jsonb
       OR entry->>'kind' IS NULL OR entry->>'kind' NOT IN ('hunt','apply') OR jsonb_typeof(entry->'candidate_id') IS DISTINCT FROM 'string'
       OR (entry->>'candidate_id') !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
      THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid bulk assessment selection.'; END IF;
    v_kind:=entry->>'kind'; candidate:=(entry->>'candidate_id')::uuid;
    clean:=clean || jsonb_build_array(jsonb_build_object('kind',v_kind,'candidate_id',candidate));
  END LOOP;
  IF (SELECT count(*) FROM jsonb_array_elements(clean))<>(SELECT count(DISTINCT value) FROM jsonb_array_elements(clean))
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Duplicate candidate.'; END IF;
  -- Serialize same request IDs across different candidate sets.
  PERFORM pg_advisory_xact_lock(hashtextextended(p_batch_id::text,761239));
  SELECT * INTO old FROM talent_private.bulk_assessment_jobs WHERE id=p_batch_id FOR UPDATE;
  IF FOUND THEN
    IF old.actor_id IS DISTINCT FROM actor OR old.client_id IS DISTINCT FROM p_client_id OR old.job_id IS DISTINCT FROM p_job_id
       OR old.items IS DISTINCT FROM clean THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk request identifier conflict.'; END IF;
    RETURN public.get_bulk_assessment(p_client_id,p_job_id,old.id);
  END IF;
  IF EXISTS(SELECT 1 FROM talent_private.bulk_assessment_cancelled_requests WHERE id=p_batch_id) THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk request identifier unavailable.'; END IF;
  -- Serialize overlapping selections in a stable order, without waiting. This
  -- avoids reversed-order deadlocks on the active-candidate unique index.
  FOR entry IN SELECT value FROM jsonb_array_elements(clean) ORDER BY value->>'kind',value->>'candidate_id' LOOP
    IF NOT pg_try_advisory_xact_lock(hashtextextended((entry->>'kind') || ':' || (entry->>'candidate_id'),761241)) THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate assessment already queued.'; END IF;
  END LOOP;
  INSERT INTO talent_private.bulk_assessment_jobs(id,client_id,job_id,actor_id,session_id,items)
    VALUES(p_batch_id,p_client_id,p_job_id,actor,sid,clean);
  FOR entry IN SELECT value FROM jsonb_array_elements(clean) LOOP
    n:=n+1; v_kind:=entry->>'kind'; candidate:=(entry->>'candidate_id')::uuid;
    SELECT * INTO f FROM talent_private.bulk_assessment_fixtures WHERE bulk_assessment_fixtures.kind=v_kind
      AND candidate_id=candidate AND job_id=p_job_id FOR SHARE NOWAIT;
    IF NOT FOUND OR NOT talent_private.bulk_fixture_current(v_kind,candidate,p_job_id,to_jsonb(f)) THEN
      RAISE SQLSTATE 'PT404' USING MESSAGE='Fictional fixture unavailable or changed.'; END IF;
    BEGIN
      INSERT INTO talent_private.bulk_assessment_items(batch_id,position,kind,candidate_id,fixture)
      VALUES(p_batch_id,n,v_kind,candidate,to_jsonb(f));
    EXCEPTION WHEN unique_violation THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate assessment already queued.'; END;
  END LOOP;
  RETURN public.get_bulk_assessment(p_client_id,p_job_id,p_batch_id);
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;

CREATE FUNCTION public.get_bulk_assessment(p_client_id uuid,p_job_id uuid,p_batch_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; data jsonb;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  PERFORM 1 FROM talent_private.bulk_assessment_jobs WHERE id=p_batch_id AND client_id=p_client_id AND job_id=p_job_id AND actor_id=actor;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Bulk assessment unavailable.'; END IF;
  SELECT jsonb_build_object('id',p_batch_id,'state',talent_private.bulk_job_state(p_batch_id),'items',
    jsonb_agg(jsonb_build_object('id',id,'kind',kind,'candidate_id',candidate_id,'state',state,'assessment_id',assessment_id,'started',dispatched_at IS NOT NULL) ORDER BY position))
    INTO data FROM talent_private.bulk_assessment_items WHERE batch_id=p_batch_id;
  RETURN data;
END $$;
CREATE FUNCTION public.list_bulk_assessments(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; entries jsonb; more boolean;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  SELECT COALESCE(jsonb_agg(jsonb_build_object('id',j.id,'state',talent_private.bulk_job_state(j.id),'created_at',j.created_at)
    ORDER BY j.created_at DESC,j.id DESC),'[]'::jsonb) INTO entries FROM
    (SELECT * FROM talent_private.bulk_assessment_jobs WHERE actor_id=actor AND client_id=p_client_id AND job_id=p_job_id
     ORDER BY created_at DESC,id DESC LIMIT 25 OFFSET p_offset) j;
  SELECT EXISTS(SELECT 1 FROM talent_private.bulk_assessment_jobs WHERE actor_id=actor AND client_id=p_client_id AND job_id=p_job_id
    ORDER BY created_at DESC,id DESC LIMIT 1 OFFSET p_offset+25) INTO more;
  RETURN jsonb_build_object('jobs',entries,'has_more',more);
END $$;
-- A 404 after an unconfirmed create is not evidence that the create cannot
-- still commit. Reconciliation serializes with create and permanently fences
-- absent IDs. The bound is a prototype storage limit, not a provider budget.
CREATE FUNCTION public.reconcile_bulk_assessment(p_client_id uuid,p_job_id uuid,p_batch_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; old talent_private.bulk_assessment_jobs%ROWTYPE; tomb talent_private.bulk_assessment_cancelled_requests%ROWTYPE;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_batch_id IS NULL THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid bulk request identifier.'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(p_batch_id::text,761239));
  SELECT * INTO old FROM talent_private.bulk_assessment_jobs WHERE id=p_batch_id;
  IF FOUND THEN
    IF old.actor_id IS DISTINCT FROM actor OR old.client_id IS DISTINCT FROM p_client_id OR old.job_id IS DISTINCT FROM p_job_id THEN
      RAISE SQLSTATE 'PT404' USING MESSAGE='Bulk assessment unavailable.'; END IF;
    RETURN public.get_bulk_assessment(p_client_id,p_job_id,p_batch_id);
  END IF;
  SELECT * INTO tomb FROM talent_private.bulk_assessment_cancelled_requests WHERE id=p_batch_id;
  IF FOUND THEN
    IF tomb.actor_id IS DISTINCT FROM actor OR tomb.client_id IS DISTINCT FROM p_client_id OR tomb.job_id IS DISTINCT FROM p_job_id THEN
      RAISE SQLSTATE 'PT404' USING MESSAGE='Bulk assessment unavailable.'; END IF;
  ELSE
    -- Serialize the owner/job storage bound across different request IDs.
    PERFORM pg_advisory_xact_lock(hashtextextended(actor::text || p_job_id::text,761240));
    IF (SELECT count(*) FROM talent_private.bulk_assessment_cancelled_requests WHERE actor_id=actor AND job_id=p_job_id)>=1000 THEN
      RAISE SQLSTATE 'PT429' USING MESSAGE='Bulk reconciliation capacity unavailable.'; END IF;
    INSERT INTO talent_private.bulk_assessment_cancelled_requests(id,client_id,job_id,actor_id) VALUES(p_batch_id,p_client_id,p_job_id,actor);
  END IF;
  RETURN jsonb_build_object('id',p_batch_id,'state','cancelled','items','[]'::jsonb);
END $$;
CREATE FUNCTION public.cancel_bulk_assessment(p_client_id uuid,p_job_id uuid,p_batch_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled(); actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  PERFORM 1 FROM talent_private.bulk_assessment_jobs WHERE id=p_batch_id AND client_id=p_client_id AND job_id=p_job_id AND actor_id=actor FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Bulk assessment unavailable.'; END IF;
  UPDATE talent_private.bulk_assessment_jobs SET cancelled_at=COALESCE(cancelled_at,clock_timestamp()) WHERE id=p_batch_id;
  UPDATE talent_private.bulk_assessment_items SET state='cancelled',finished_at=clock_timestamp(),claim_token=NULL,lease_until=NULL
    WHERE batch_id=p_batch_id AND state IN ('pending','processing') AND dispatched_at IS NULL;
  RETURN public.get_bulk_assessment(p_client_id,p_job_id,p_batch_id);
END $$;

-- The fixed cap is a development worker-safety bound, not a provider or spend
-- policy. Expiry reclaims only work which has not crossed the dispatch fence.
-- Dispatched rows consume capacity indefinitely until a saved result is safely
-- reconciled. They cannot be silently retried or cancelled.
CREATE FUNCTION public.claim_bulk_assessment(p_worker_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.bulk_assessment_items%ROWTYPE; job talent_private.bulk_assessment_jobs%ROWTYPE; token uuid;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  IF p_worker_id IS NULL THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid worker.'; END IF;
  PERFORM pg_advisory_xact_lock(1786089476,1213546070);
  WITH expired AS (SELECT id FROM talent_private.bulk_assessment_items
    WHERE state='processing' AND dispatched_at IS NULL AND lease_until<=clock_timestamp()
    ORDER BY lease_until,id LIMIT 100 FOR UPDATE SKIP LOCKED)
  UPDATE talent_private.bulk_assessment_items i SET state='pending',worker_id=NULL,claim_token=NULL,lease_until=NULL
    FROM expired WHERE i.id=expired.id;
  IF (SELECT count(*) FROM talent_private.bulk_assessment_items WHERE state='processing')>=2 THEN RETURN NULL; END IF;
  SELECT i.* INTO item FROM talent_private.bulk_assessment_items i JOIN talent_private.bulk_assessment_jobs j ON j.id=i.batch_id
    WHERE i.state='pending' AND j.cancelled_at IS NULL ORDER BY j.created_at,j.id,i.position
    FOR UPDATE OF i SKIP LOCKED LIMIT 1;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT * INTO job FROM talent_private.bulk_assessment_jobs WHERE id=item.batch_id;
  -- Do not expose fixture contents for a revoked session, changed owner, or
  -- altered fixture. Leave the claimed item for the worker to mark failed.
  IF NOT EXISTS(SELECT 1 FROM auth.sessions s WHERE s.id=job.session_id AND s.user_id=job.actor_id
      AND (s.not_after IS NULL OR s.not_after>statement_timestamp()))
    OR NOT EXISTS(SELECT 1 FROM public.talent_roles r WHERE r.id=job.job_id AND r.client_id=job.client_id
      AND r.owner_id=job.actor_id AND r.status='Active')
    OR NOT talent_private.bulk_fixture_current(item.kind,item.candidate_id,job.job_id,item.fixture) THEN
      UPDATE talent_private.bulk_assessment_items SET state='failed',finished_at=clock_timestamp() WHERE id=item.id;
      RETURN NULL;
  END IF;
  token:=gen_random_uuid();
  UPDATE talent_private.bulk_assessment_items SET state='processing',worker_id=p_worker_id,claim_token=token,
    lease_until=clock_timestamp()+interval '2 minutes' WHERE id=item.id;
  RETURN jsonb_build_object('item_id',item.id,'claim_token',token,'kind',item.kind,'candidate_id',item.candidate_id,
    'client_id',job.client_id,'job_id',job.job_id,'actor_id',job.actor_id,'session_id',job.session_id,'fixture',item.fixture);
END $$;

CREATE FUNCTION public.release_bulk_assessment_claim(p_item_id uuid,p_claim_token uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  UPDATE talent_private.bulk_assessment_items SET state='pending',worker_id=NULL,claim_token=NULL,lease_until=NULL
    WHERE id=p_item_id AND claim_token=p_claim_token AND state='processing' AND dispatched_at IS NULL;
  RETURN FOUND;
END $$;

CREATE FUNCTION public.dispatch_bulk_assessment(p_item_id uuid,p_claim_token uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.bulk_assessment_items%ROWTYPE; job talent_private.bulk_assessment_jobs%ROWTYPE;
 role_row public.talent_roles%ROWTYPE; ctx public.talent_application_assessment_contexts%ROWTYPE;
 actor_count bigint; global_count bigint; now_at timestamptz;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  SELECT * INTO item FROM talent_private.bulk_assessment_items WHERE id=p_item_id FOR UPDATE;
  IF NOT FOUND OR item.state<>'processing' OR item.claim_token IS DISTINCT FROM p_claim_token
    OR item.dispatched_at IS NOT NULL OR item.lease_until<=clock_timestamp()
    THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk claim unavailable.'; END IF;
  SELECT * INTO job FROM talent_private.bulk_assessment_jobs WHERE id=item.batch_id;
  PERFORM 1 FROM auth.sessions s WHERE s.id=job.session_id AND s.user_id=job.actor_id
    AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session expired or invalid.'; END IF;
  SELECT * INTO role_row FROM public.talent_roles WHERE id=job.job_id AND client_id=job.client_id
    AND owner_id=job.actor_id AND status='Active' FOR SHARE;
  IF NOT FOUND OR job.cancelled_at IS NOT NULL THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
  IF NOT talent_private.bulk_fixture_current(item.kind,item.candidate_id,job.job_id,item.fixture) THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Fictional fixture unavailable or changed.'; END IF;
  IF item.kind='hunt' THEN
    IF role_row.competency_approved_at IS NULL OR role_row.competency_approved_by IS DISTINCT FROM job.actor_id
      OR public.valid_competency_framework(role_row.competency_framework) IS DISTINCT FROM true THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Approved assessment criteria unavailable.'; END IF;
    PERFORM 1 FROM public.talent_hunt_candidates WHERE id=item.candidate_id AND job_id=job.job_id FOR UPDATE NOWAIT;
    IF EXISTS(SELECT 1 FROM public.talent_hunt_assessment_requests WHERE candidate_id=item.candidate_id AND state='pending') THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment already in progress.'; END IF;
  ELSE
    PERFORM 1 FROM public.talent_applications WHERE id=item.candidate_id AND job_id=job.job_id FOR UPDATE NOWAIT;
    SELECT * INTO ctx FROM public.talent_application_assessment_contexts WHERE application_id=item.candidate_id FOR SHARE;
    IF NOT FOUND OR ctx.screening_revision IS DISTINCT FROM (item.fixture->'source_snapshot'->>'screening_revision')::integer THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment context unavailable or changed.'; END IF;
    IF EXISTS(SELECT 1 FROM talent_private.apply_assessment_requests WHERE application_id=item.candidate_id AND state='pending') THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment already in progress.'; END IF;
  END IF;
  -- Shared with existing HUNT/APPLY single-candidate dispatches.
  PERFORM pg_advisory_xact_lock(1786089476,1213546069);
  now_at:=clock_timestamp();
  DELETE FROM talent_private.assessment_generation_quota WHERE reserved_at<=now_at-interval '60 seconds';
  SELECT count(*) FILTER(WHERE actor_id=job.actor_id),count(*) INTO actor_count,global_count FROM talent_private.assessment_generation_quota;
  IF actor_count>=3 OR global_count>=10 THEN RAISE SQLSTATE 'PT429' USING MESSAGE='Assessment capacity temporarily unavailable.'; END IF;
  INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at) VALUES(job.actor_id,now_at);
  IF item.kind='hunt' THEN
    INSERT INTO public.talent_hunt_assessment_requests(id,candidate_id,job_id,actor_id,session_id,competency_revision,competency_framework,evidence_text,state)
    VALUES(item.id,item.candidate_id,job.job_id,job.actor_id,job.session_id,role_row.competency_revision,role_row.competency_framework,item.fixture->>'evidence_text','pending');
  ELSE
    INSERT INTO talent_private.apply_assessment_requests(request_id,client_id,job_id,application_id,actor_id,session_id,competency_revision,screening_revision,state)
    VALUES(item.id,job.client_id,job.job_id,item.candidate_id,job.actor_id,job.session_id,ctx.competency_revision,ctx.screening_revision,'pending');
  END IF;
  UPDATE talent_private.bulk_assessment_items SET dispatched_at=clock_timestamp(),lease_until=NULL WHERE id=item.id;
  RETURN jsonb_build_object('item_id',item.id,'kind',item.kind,'candidate_id',item.candidate_id,'client_id',job.client_id,
    'job_id',job.job_id,'actor_id',job.actor_id,'session_id',job.session_id,
    'competency_revision',CASE WHEN item.kind='hunt' THEN role_row.competency_revision ELSE ctx.competency_revision END,
    'screening_revision',CASE WHEN item.kind='apply' THEN ctx.screening_revision ELSE NULL END,
    'competency_framework',CASE WHEN item.kind='hunt' THEN role_row.competency_framework ELSE ctx.competency_framework END,
    'evidence_text',item.fixture->'evidence_text','mock_draft',item.fixture->'mock_draft','cv_sha256',item.fixture->'cv_sha256',
    'source_snapshot',item.fixture->'source_snapshot','context_snapshot',item.fixture->'context_snapshot');
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate busy; retry.';
END $$;

CREATE FUNCTION public.finish_bulk_assessment(p_item_id uuid,p_claim_token uuid,p_outcome text,p_assessment_id uuid DEFAULT NULL)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.bulk_assessment_items%ROWTYPE; job talent_private.bulk_assessment_jobs%ROWTYPE; saved boolean;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  SELECT * INTO item FROM talent_private.bulk_assessment_items WHERE id=p_item_id FOR UPDATE;
  IF NOT FOUND OR item.state<>'processing' OR item.claim_token IS DISTINCT FROM p_claim_token THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk claim unavailable.'; END IF;
  SELECT * INTO job FROM talent_private.bulk_assessment_jobs WHERE id=item.batch_id;
  IF p_outcome='failed' AND p_assessment_id IS NULL AND item.dispatched_at IS NULL THEN
    UPDATE talent_private.bulk_assessment_items SET state='failed',finished_at=clock_timestamp() WHERE id=item.id;
    RETURN true;
  ELSIF p_outcome='completed' AND item.dispatched_at IS NOT NULL AND p_assessment_id=item.id THEN
    IF item.kind='hunt' THEN
      SELECT EXISTS(SELECT 1 FROM public.talent_hunt_assessments a WHERE a.id=item.id AND a.candidate_id=item.candidate_id
        AND a.job_id=job.job_id AND a.generated_by=job.actor_id AND a.model_id='fictional-mock-only') INTO saved;
    ELSE
      SELECT EXISTS(SELECT 1 FROM public.talent_application_assessments a WHERE a.id=item.id AND a.application_id=item.candidate_id
        AND a.generated_by=job.actor_id AND a.model_id='fictional-mock-only') INTO saved;
    END IF;
    IF NOT saved THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Saved fictional assessment unavailable.'; END IF;
    UPDATE talent_private.bulk_assessment_items SET state='completed',assessment_id=item.id,finished_at=clock_timestamp() WHERE id=item.id;
    RETURN true;
  END IF;
  RAISE SQLSTATE 'PT409' USING MESSAGE='Ambiguous dispatch requires investigation.';
END $$;

REVOKE ALL ON FUNCTION public.create_bulk_assessment(uuid,uuid,uuid,jsonb),public.get_bulk_assessment(uuid,uuid,uuid),
 public.list_bulk_assessments(uuid,uuid,integer),public.cancel_bulk_assessment(uuid,uuid,uuid),public.reconcile_bulk_assessment(uuid,uuid,uuid),
 public.claim_bulk_assessment(uuid),public.release_bulk_assessment_claim(uuid,uuid),
 public.dispatch_bulk_assessment(uuid,uuid),public.finish_bulk_assessment(uuid,uuid,text,uuid)
 FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.create_bulk_assessment(uuid,uuid,uuid,jsonb),public.get_bulk_assessment(uuid,uuid,uuid),
 public.list_bulk_assessments(uuid,uuid,integer),public.cancel_bulk_assessment(uuid,uuid,uuid),public.reconcile_bulk_assessment(uuid,uuid,uuid) TO authenticated;
GRANT EXECUTE ON FUNCTION public.claim_bulk_assessment(uuid),public.release_bulk_assessment_claim(uuid,uuid),
 public.dispatch_bulk_assessment(uuid,uuid),public.finish_bulk_assessment(uuid,uuid,text,uuid) TO service_role;

-- Guard existing finalizers as well as the worker route: a registered source or
-- fixture changed during computation must never be attached to a new result.
-- Non-bulk assessments preserve their existing behavior.
CREATE FUNCTION talent_private.guard_bulk_assessment_insert() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.bulk_assessment_items%ROWTYPE; job talent_private.bulk_assessment_jobs%ROWTYPE;
BEGIN
  SELECT * INTO item FROM talent_private.bulk_assessment_items WHERE id=NEW.id FOR UPDATE;
  IF NOT FOUND THEN
    IF NEW.model_id='fictional-mock-only' THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk reservation unavailable.'; END IF;
    RETURN NEW;
  END IF;
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  SELECT * INTO job FROM talent_private.bulk_assessment_jobs WHERE id=item.batch_id;
  IF item.state<>'processing' OR item.dispatched_at IS NULL OR NEW.model_id IS DISTINCT FROM 'fictional-mock-only'
    OR NEW.generated_by IS DISTINCT FROM job.actor_id
    OR NEW.assessment_result IS DISTINCT FROM item.fixture->'expected_result'
    OR NOT talent_private.bulk_fixture_current(item.kind,item.candidate_id,job.job_id,item.fixture) THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk fictional source changed or unavailable.';
  END IF;
  IF TG_TABLE_NAME='talent_hunt_assessments' THEN
    IF item.kind<>'hunt' OR NEW.candidate_id IS DISTINCT FROM item.candidate_id THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk candidate mismatch.'; END IF;
  ELSE
    IF item.kind<>'apply' OR NEW.application_id IS DISTINCT FROM item.candidate_id THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Bulk candidate mismatch.'; END IF;
  END IF;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION talent_private.guard_bulk_assessment_insert() FROM PUBLIC,anon,authenticated,service_role;
CREATE TRIGGER guard_bulk_hunt_insert BEFORE INSERT ON public.talent_hunt_assessments
  FOR EACH ROW EXECUTE FUNCTION talent_private.guard_bulk_assessment_insert();
CREATE TRIGGER guard_bulk_apply_insert BEFORE INSERT ON public.talent_application_assessments
  FOR EACH ROW EXECUTE FUNCTION talent_private.guard_bulk_assessment_insert();

-- Reconcile only results that already exist. This operation cannot redispatch.
CREATE FUNCTION public.reconcile_bulk_assessments() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item talent_private.bulk_assessment_items%ROWTYPE; job talent_private.bulk_assessment_jobs%ROWTYPE; saved boolean; n integer:=0;
BEGIN
  PERFORM talent_private.require_bulk_assessment_dev_enabled();
  FOR item IN SELECT i.* FROM talent_private.bulk_assessment_items i JOIN talent_private.bulk_assessment_jobs j ON j.id=i.batch_id
    WHERE i.state='processing' AND i.dispatched_at IS NOT NULL AND (
      (i.kind='hunt' AND EXISTS(SELECT 1 FROM public.talent_hunt_assessments a WHERE a.id=i.id
        AND a.candidate_id=i.candidate_id AND a.job_id=j.job_id AND a.generated_by=j.actor_id AND a.model_id='fictional-mock-only')) OR
      (i.kind='apply' AND EXISTS(SELECT 1 FROM public.talent_application_assessments a WHERE a.id=i.id
        AND a.application_id=i.candidate_id AND a.generated_by=j.actor_id AND a.model_id='fictional-mock-only')))
    ORDER BY i.batch_id,i.position LIMIT 100 FOR UPDATE OF i SKIP LOCKED LOOP
    SELECT * INTO job FROM talent_private.bulk_assessment_jobs WHERE id=item.batch_id;
    IF item.kind='hunt' THEN
      SELECT EXISTS(SELECT 1 FROM public.talent_hunt_assessments a WHERE a.id=item.id AND a.candidate_id=item.candidate_id
        AND a.job_id=job.job_id AND a.generated_by=job.actor_id AND a.model_id='fictional-mock-only') INTO saved;
    ELSE
      SELECT EXISTS(SELECT 1 FROM public.talent_application_assessments a WHERE a.id=item.id AND a.application_id=item.candidate_id
        AND a.generated_by=job.actor_id AND a.model_id='fictional-mock-only') INTO saved;
    END IF;
    IF saved THEN
      UPDATE talent_private.bulk_assessment_items SET state='completed',assessment_id=item.id,finished_at=clock_timestamp() WHERE id=item.id;
      n:=n+1;
    END IF;
  END LOOP;
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION public.reconcile_bulk_assessments() FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.reconcile_bulk_assessments() TO service_role;
