-- Recruiter shortlist drafts and released snapshots. Application roles may
-- only use the owner/session-checked RPCs below; no client writes snapshots.
CREATE TABLE talent_private.shortlist_drafts (
  job_id uuid PRIMARY KEY REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
  client_id uuid NOT NULL,
  owner_id uuid NOT NULL,
  revision bigint NOT NULL DEFAULT 0 CHECK (revision BETWEEN 0 AND 2147483647),
  note text NOT NULL DEFAULT '',
  items jsonb NOT NULL DEFAULT '[]'::jsonb
);
CREATE TABLE talent_private.shortlist_releases (
  job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
  version integer NOT NULL CHECK (version > 0),
  request_id uuid NOT NULL UNIQUE,
  client_id uuid NOT NULL,
  actor_id uuid NOT NULL,
  draft_revision bigint NOT NULL,
  result_revision bigint NOT NULL,
  released_at timestamptz NOT NULL,
  has_hunt_assessment boolean NOT NULL,
  snapshot jsonb NOT NULL,
  PRIMARY KEY(job_id,version)
);
CREATE TABLE talent_private.shortlist_cancelled_requests (
  request_id uuid PRIMARY KEY,
  client_id uuid NOT NULL,
  job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
  actor_id uuid NOT NULL,
  draft_revision bigint NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE talent_private.shortlist_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
  actor_id uuid NOT NULL,
  action text NOT NULL CHECK (action IN ('draft_saved','released','release_cancelled')),
  revision bigint NOT NULL,
  version integer,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((action IN ('draft_saved','release_cancelled') AND version IS NULL) OR (action='released' AND version IS NOT NULL))
);
CREATE INDEX shortlist_events_job_idx ON talent_private.shortlist_events(job_id,id DESC);
REVOKE ALL ON talent_private.shortlist_drafts,talent_private.shortlist_releases,talent_private.shortlist_cancelled_requests,talent_private.shortlist_events FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON SEQUENCE talent_private.shortlist_events_id_seq FROM PUBLIC,anon,authenticated,service_role;

-- Line breaks and tabs are allowed in notes, while visual-spoofing control and
-- format characters are rejected at the directly callable database boundary.
CREATE FUNCTION talent_private.valid_shortlist_note(value text, max_length integer) RETURNS boolean
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS $$
  SELECT value IS NOT NULL AND char_length(value)<=max_length
    AND NOT talent_private.hunt_has_forbidden_controls(replace(replace(value,E'\n',''),E'\t',''))
$$;
REVOKE ALL ON FUNCTION talent_private.valid_shortlist_note(text,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.shortlist_draft_result(p_job_id uuid,p_revision bigint,p_note text,p_items jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item jsonb; label text; result_items jsonb:='[]'::jsonb;
BEGIN
  FOR item IN SELECT value FROM jsonb_array_elements(p_items) LOOP
    IF item->>'kind'='apply' THEN
      SELECT candidate_name INTO label FROM public.talent_applications WHERE id=(item->>'id')::uuid AND job_id=p_job_id;
    ELSE
      SELECT source_title INTO label FROM public.talent_hunt_candidates WHERE id=(item->>'id')::uuid AND job_id=p_job_id;
    END IF;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='A selected candidate is unavailable.'; END IF;
    result_items:=result_items || jsonb_build_array(jsonb_build_object('kind',item->'kind','id',item->'id','note',item->'note','label',label));
  END LOOP;
  RETURN jsonb_build_object('revision',p_revision,'note',p_note,'items',result_items);
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_draft_result(uuid,bigint,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;

-- This binding is internal to the saved draft. It cannot be supplied by a
-- client and lets release detect a new assessment or a score changed away and
-- back after the recruiter last reviewed and saved the candidate selection.
CREATE FUNCTION talent_private.shortlist_watermark(p_kind text,p_source_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE aid uuid; event_id bigint;
BEGIN
  IF p_kind='apply' THEN
    SELECT id INTO aid FROM public.talent_application_assessments WHERE application_id=p_source_id ORDER BY generated_at DESC,id DESC LIMIT 1;
    SELECT max(id) INTO event_id FROM public.talent_candidate_review_events WHERE application_id=p_source_id AND assessment_id=aid AND action='score_override';
  ELSE
    -- Do not reveal whether an assessment exists while the gate is off.
    PERFORM talent_private.require_assessment_dev_enabled();
    SELECT id INTO aid FROM public.talent_hunt_assessments WHERE candidate_id=p_source_id ORDER BY version DESC LIMIT 1;
    SELECT max(id) INTO event_id FROM public.talent_hunt_assessment_overrides WHERE candidate_id=p_source_id AND assessment_id=aid;
  END IF;
  RETURN jsonb_build_object('assessment_id',aid,'override_watermark',COALESCE(event_id,0));
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_watermark(text,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.get_shortlist_draft(p_client_id uuid,p_job_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; draft talent_private.shortlist_drafts%ROWTYPE;
BEGIN
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  SELECT * INTO draft FROM talent_private.shortlist_drafts WHERE job_id=p_job_id AND client_id=p_client_id AND owner_id=actor;
  IF NOT FOUND THEN RETURN jsonb_build_object('revision',0,'note','','items','[]'::jsonb); END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(draft.items) e(value) WHERE e.value->>'kind'='hunt') THEN
    PERFORM talent_private.require_assessment_dev_enabled(); END IF;
  RETURN talent_private.shortlist_draft_result(p_job_id,draft.revision,draft.note,draft.items);
END $$;

CREATE FUNCTION public.save_shortlist_draft(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_note text,p_items jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; draft talent_private.shortlist_drafts%ROWTYPE; item jsonb; identity_key text; seen text[]:=ARRAY[]::text[]; source_id uuid;
  saved_items jsonb:='[]'::jsonb; added jsonb; removed jsonb; item_notes_changed jsonb; audit_details jsonb;
BEGIN
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=2147483647
     OR NOT talent_private.valid_shortlist_note(p_note,2000) OR jsonb_typeof(p_items) IS DISTINCT FROM 'array'
     THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist draft.'; END IF;
  IF jsonb_array_length(p_items)>25 OR octet_length(p_items::text)>40000 THEN
    RAISE SQLSTATE 'PT422' USING MESSAGE='Shortlist draft is too large.'; END IF;
  FOR item IN SELECT value FROM jsonb_array_elements(p_items) LOOP
    IF jsonb_typeof(item) IS DISTINCT FROM 'object' OR (item - 'kind' - 'id' - 'note')<>'{}'::jsonb
       OR jsonb_typeof(item->'kind') IS DISTINCT FROM 'string' OR item->>'kind' NOT IN ('apply','hunt')
       OR jsonb_typeof(item->'id') IS DISTINCT FROM 'string'
       OR (item->>'id') !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
       OR jsonb_typeof(item->'note') IS DISTINCT FROM 'string'
       OR NOT talent_private.valid_shortlist_note(item->>'note',1000) THEN
       RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist item.'; END IF;
    source_id:=(item->>'id')::uuid;
    identity_key:=(item->>'kind')||':'||source_id::text;
    IF identity_key=ANY(seen) THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Duplicate shortlist candidate.'; END IF;
    seen:=array_append(seen,identity_key);
  END LOOP;
  INSERT INTO talent_private.shortlist_drafts(job_id,client_id,owner_id) VALUES(p_job_id,p_client_id,actor) ON CONFLICT DO NOTHING;
  SELECT * INTO draft FROM talent_private.shortlist_drafts WHERE job_id=p_job_id FOR UPDATE;
  IF draft.client_id<>p_client_id OR draft.owner_id<>actor THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Shortlist unavailable.'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(draft.items) e(value) WHERE e.value->>'kind'='hunt') THEN
    PERFORM talent_private.require_assessment_dev_enabled(); END IF;
  IF draft.revision<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist changed; reload.'; END IF;
  -- The same order as release prevents a draft save and release from taking
  -- candidate locks in opposite orders. Lock all sources before any binding.
  FOR item IN SELECT value FROM jsonb_array_elements(p_items) ORDER BY value->>'kind',(value->>'id')::uuid LOOP
    BEGIN
      IF item->>'kind'='apply' THEN
        PERFORM 1 FROM public.talent_applications WHERE id=(item->>'id')::uuid AND job_id=p_job_id FOR UPDATE NOWAIT;
      ELSE
        PERFORM 1 FROM public.talent_hunt_candidates WHERE id=(item->>'id')::uuid AND job_id=p_job_id FOR UPDATE NOWAIT;
      END IF;
    EXCEPTION WHEN lock_not_available THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='A candidate is being changed; reload and retry.';
    END;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
  END LOOP;
  FOR item IN SELECT value FROM jsonb_array_elements(p_items) LOOP
    saved_items:=saved_items || jsonb_build_array(item || talent_private.shortlist_watermark(item->>'kind',(item->>'id')::uuid));
  END LOOP;
  SELECT COALESCE(jsonb_agg(jsonb_build_object('kind',n->>'kind','id',n->>'id')),'[]'::jsonb) INTO added
    FROM jsonb_array_elements(p_items) n WHERE NOT EXISTS
      (SELECT 1 FROM jsonb_array_elements(draft.items) o WHERE o->>'kind'=n->>'kind' AND (o->>'id')::uuid=(n->>'id')::uuid);
  SELECT COALESCE(jsonb_agg(jsonb_build_object('kind',o->>'kind','id',o->>'id')),'[]'::jsonb) INTO removed
    FROM jsonb_array_elements(draft.items) o WHERE NOT EXISTS
      (SELECT 1 FROM jsonb_array_elements(p_items) n WHERE n->>'kind'=o->>'kind' AND (n->>'id')::uuid=(o->>'id')::uuid);
  SELECT COALESCE(jsonb_agg(jsonb_build_object('kind',n->>'kind','id',n->>'id')),'[]'::jsonb) INTO item_notes_changed
    FROM jsonb_array_elements(p_items) n JOIN jsonb_array_elements(draft.items) o
      ON o->>'kind'=n->>'kind' AND (o->>'id')::uuid=(n->>'id')::uuid WHERE o->>'note' IS DISTINCT FROM n->>'note';
  audit_details:=jsonb_build_object('added',added,'removed',removed,'item_notes_changed',item_notes_changed,
    'shortlist_note_changed',draft.note IS DISTINCT FROM p_note);
  UPDATE talent_private.shortlist_drafts SET revision=revision+1,note=p_note,items=saved_items WHERE job_id=p_job_id RETURNING * INTO draft;
  INSERT INTO talent_private.shortlist_events(job_id,actor_id,action,revision,details) VALUES(p_job_id,actor,'draft_saved',draft.revision,audit_details);
  RETURN talent_private.shortlist_draft_result(p_job_id,draft.revision,draft.note,draft.items);
END $$;

-- Called only after all selected candidate rows have been locked. Existing
-- finalization and override paths also lock their source row, so these reads
-- represent one transactionally consistent set of assessments and overrides.
CREATE FUNCTION talent_private.shortlist_assessment(p_kind text,p_source_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE aid uuid; comp_revision integer; framework jsonb; result jsonb; overall numeric; coverage numeric;
  overrides jsonb; comp jsonb; original jsonb; override_value jsonb; adjusted numeric; weight numeric;
  adjusted_coverage numeric:=0; weighted numeric:=0;
BEGIN
  IF p_kind='apply' THEN
    SELECT a.id,c.competency_revision,c.competency_framework,a.assessment_result,a.overall_score,a.coverage
      INTO aid,comp_revision,framework,result,overall,coverage
      FROM public.talent_application_assessments a JOIN public.talent_application_assessment_contexts c ON c.application_id=a.application_id
      WHERE a.application_id=p_source_id ORDER BY a.generated_at DESC,a.id DESC LIMIT 1;
    IF aid IS NULL THEN RETURN NULL; END IF;
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.competency_name),'[]'::jsonb) INTO overrides FROM
      (SELECT DISTINCT ON (competency_name) competency_name,updated_value AS score,id AS event_id
       FROM public.talent_candidate_review_events WHERE application_id=p_source_id AND assessment_id=aid AND action='score_override'
       ORDER BY competency_name,id DESC) x;
  ELSE
    PERFORM talent_private.require_assessment_dev_enabled();
    SELECT a.id,a.competency_revision,a.competency_framework,a.assessment_result,a.overall_score,a.coverage
      INTO aid,comp_revision,framework,result,overall,coverage FROM public.talent_hunt_assessments a
      WHERE a.candidate_id=p_source_id ORDER BY a.version DESC LIMIT 1;
    IF aid IS NULL THEN RETURN NULL; END IF;
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.competency_name),'[]'::jsonb) INTO overrides FROM
      (SELECT DISTINCT ON (competency_name) competency_name,updated_value AS score,id AS event_id
       FROM public.talent_hunt_assessment_overrides WHERE candidate_id=p_source_id AND assessment_id=aid
       ORDER BY competency_name,id DESC) x;
  END IF;
  FOR comp IN SELECT value FROM jsonb_array_elements(framework->'competencies') LOOP
    weight:=(comp->>'weight')::numeric;
    SELECT value INTO original FROM jsonb_array_elements(result->'competencies') WHERE value->>'competency_name'=comp->>'name';
    IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment framework changed.'; END IF;
    SELECT value INTO override_value FROM jsonb_array_elements(overrides) WHERE value->>'competency_name'=comp->>'name';
    IF FOUND THEN adjusted:=(override_value->>'score')::numeric; ELSE adjusted:=(original->>'score')::numeric; END IF;
    IF adjusted IS NOT NULL THEN adjusted_coverage:=adjusted_coverage+weight; weighted:=weighted+(weight*adjusted/100); END IF;
  END LOOP;
  RETURN jsonb_build_object('assessment_id',aid,'competency_revision',comp_revision,'framework',framework,
    'assessment_result',result,'overall_score',overall,'coverage',coverage,'overrides',overrides,
    'adjusted_overall_score',CASE WHEN adjusted_coverage=100 THEN round(weighted,2) ELSE NULL END,
    'adjusted_coverage',adjusted_coverage);
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_assessment(text,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.release_shortlist(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; draft talent_private.shortlist_drafts%ROWTYPE; existing talent_private.shortlist_releases%ROWTYPE;
  cancelled talent_private.shortlist_cancelled_requests%ROWTYPE;
  item jsonb; label text; assessment jsonb; items jsonb:='[]'::jsonb; next_version integer; released_at timestamptz;
  snap jsonb; has_hunt boolean:=false;
BEGIN
  -- Acquire the gate lock before job/candidate locks, matching HUNT finalizers.
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=2147483647 OR p_request_id IS NULL
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist release.'; END IF;
  -- Both release and reconciliation serialize by UUID, including across jobs.
  PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,84194502));
  SELECT * INTO cancelled FROM talent_private.shortlist_cancelled_requests WHERE request_id=p_request_id;
  IF FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request unavailable.'; END IF;
  SELECT * INTO existing FROM talent_private.shortlist_releases WHERE request_id=p_request_id;
  IF FOUND THEN
    IF existing.job_id<>p_job_id OR existing.client_id<>p_client_id OR existing.actor_id<>actor OR existing.draft_revision<>p_expected_revision
      THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request conflict.'; END IF;
    IF existing.has_hunt_assessment THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
    RETURN jsonb_build_object('revision',existing.result_revision,'release',existing.snapshot);
  END IF;
  SELECT * INTO draft FROM talent_private.shortlist_drafts WHERE job_id=p_job_id FOR UPDATE;
  IF NOT FOUND OR draft.client_id<>p_client_id OR draft.owner_id<>actor THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist draft unavailable.'; END IF;
  -- Recheck after locking: another same-ID request may have just committed.
  SELECT * INTO existing FROM talent_private.shortlist_releases WHERE request_id=p_request_id;
  IF FOUND THEN
    IF existing.job_id<>p_job_id OR existing.client_id<>p_client_id OR existing.actor_id<>actor OR existing.draft_revision<>p_expected_revision
      THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request conflict.'; END IF;
    IF existing.has_hunt_assessment THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
    RETURN jsonb_build_object('revision',existing.result_revision,'release',existing.snapshot);
  END IF;
  IF draft.revision<>p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist changed; reload.'; END IF;
  IF jsonb_array_length(draft.items)=0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Select at least one candidate.'; END IF;
  -- Acquire ALL candidate locks first in a stable order, before reading any
  -- assessment or override. This serializes concurrent releases and reviews.
  FOR item IN SELECT value FROM jsonb_array_elements(draft.items) ORDER BY value->>'kind',(value->>'id')::uuid LOOP
    BEGIN
      IF item->>'kind'='apply' THEN
        PERFORM 1 FROM public.talent_applications WHERE id=(item->>'id')::uuid AND job_id=p_job_id FOR UPDATE NOWAIT;
      ELSE
        PERFORM 1 FROM public.talent_hunt_candidates WHERE id=(item->>'id')::uuid AND job_id=p_job_id FOR UPDATE NOWAIT;
      END IF;
    EXCEPTION WHEN lock_not_available THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='A candidate is being changed; reload and retry.';
    END;
    IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='A selected candidate is unavailable.'; END IF;
  END LOOP;
  FOR item IN SELECT value FROM jsonb_array_elements(draft.items) LOOP
    IF jsonb_build_object('assessment_id',item->'assessment_id','override_watermark',item->'override_watermark')
       IS DISTINCT FROM talent_private.shortlist_watermark(item->>'kind',(item->>'id')::uuid) THEN
      RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate assessment or score changed; review and save draft again.';
    END IF;
    IF item->>'kind'='apply' THEN
      SELECT candidate_name INTO label FROM public.talent_applications WHERE id=(item->>'id')::uuid AND job_id=p_job_id;
    ELSE
      SELECT source_title INTO label FROM public.talent_hunt_candidates WHERE id=(item->>'id')::uuid AND job_id=p_job_id;
    END IF;
    assessment:=talent_private.shortlist_assessment(item->>'kind',(item->>'id')::uuid);
    IF item->>'kind'='hunt' THEN has_hunt:=true; END IF;
    items:=items || jsonb_build_array((item - 'assessment_id' - 'override_watermark') || jsonb_build_object('label',label,'assessment',assessment));
  END LOOP;
  SELECT COALESCE(max(version),0)+1 INTO next_version FROM talent_private.shortlist_releases WHERE job_id=p_job_id;
  released_at:=clock_timestamp();
  snap:=jsonb_build_object('client_id',p_client_id,'job_id',p_job_id,'version',next_version,'release_id',p_request_id,
    'released_at',released_at,'released_by',actor,'draft_revision',draft.revision,'note',draft.note,'items',items);
  IF octet_length(snap::text)>2000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Released shortlist is too large.'; END IF;
  INSERT INTO talent_private.shortlist_releases(job_id,version,request_id,client_id,actor_id,draft_revision,result_revision,released_at,has_hunt_assessment,snapshot)
    VALUES(p_job_id,next_version,p_request_id,p_client_id,actor,draft.revision,draft.revision+1,released_at,has_hunt,snap)
    ON CONFLICT(request_id) DO NOTHING RETURNING * INTO existing;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request conflict.'; END IF;
  UPDATE talent_private.shortlist_drafts SET revision=revision+1 WHERE job_id=p_job_id;
  INSERT INTO talent_private.shortlist_events(job_id,actor_id,action,revision,version)
    VALUES(p_job_id,actor,'released',draft.revision+1,next_version);
  RETURN jsonb_build_object('revision',draft.revision+1,'release',snap);
END $$;

-- Resolve uncertain delivery without risking a late duplicate release. A
-- cancelled request is permanently fenced; a completed one returns its exact
-- immutable release and is still subject to the HUNT assessment gate.
CREATE FUNCTION public.reconcile_shortlist_release(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; existing talent_private.shortlist_releases%ROWTYPE; cancelled talent_private.shortlist_cancelled_requests%ROWTYPE; current_revision bigint; current_items jsonb;
BEGIN
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=2147483647 OR p_request_id IS NULL
    THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist release.'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,84194502));
  SELECT * INTO existing FROM talent_private.shortlist_releases WHERE request_id=p_request_id;
  IF FOUND THEN
    IF existing.job_id<>p_job_id OR existing.client_id<>p_client_id OR existing.actor_id<>actor OR existing.draft_revision<>p_expected_revision
      THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request conflict.'; END IF;
    IF existing.has_hunt_assessment THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
    RETURN jsonb_build_object('state','completed','revision',existing.result_revision,'release',existing.snapshot);
  END IF;
  SELECT * INTO cancelled FROM talent_private.shortlist_cancelled_requests WHERE request_id=p_request_id;
  IF FOUND THEN
    IF cancelled.job_id<>p_job_id OR cancelled.client_id<>p_client_id OR cancelled.actor_id<>actor OR cancelled.draft_revision<>p_expected_revision
      THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request conflict.'; END IF;
    RETURN jsonb_build_object('state','cancelled');
  END IF;
  -- Require an existing owned draft and bound permanent tombstone growth per
  -- job. The draft lock serializes this count across distinct request IDs.
  SELECT revision,items INTO current_revision,current_items FROM talent_private.shortlist_drafts WHERE job_id=p_job_id AND client_id=p_client_id AND owner_id=actor FOR UPDATE;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist draft unavailable.'; END IF;
  IF EXISTS(SELECT 1 FROM jsonb_array_elements(current_items) e(value) WHERE e.value->>'kind'='hunt') THEN
    PERFORM talent_private.require_assessment_dev_enabled(); END IF;
  IF (SELECT count(*) FROM talent_private.shortlist_cancelled_requests WHERE job_id=p_job_id)>=1000 THEN
    RAISE SQLSTATE 'PT429' USING MESSAGE='Release reconciliation capacity unavailable.';
  END IF;
  INSERT INTO talent_private.shortlist_cancelled_requests(request_id,client_id,job_id,actor_id,draft_revision)
    VALUES(p_request_id,p_client_id,p_job_id,actor,p_expected_revision);
  INSERT INTO talent_private.shortlist_events(job_id,actor_id,action,revision,details)
    VALUES(p_job_id,actor,'release_cancelled',current_revision,jsonb_build_object('request_id',p_request_id,'expected_revision',p_expected_revision));
  RETURN jsonb_build_object('state','cancelled');
END $$;

CREATE FUNCTION public.list_shortlist_releases(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean;
BEGIN
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.version DESC),'[]'::jsonb) INTO items FROM
    (SELECT version,request_id AS release_id,released_at,actor_id AS released_by,draft_revision
     FROM talent_private.shortlist_releases WHERE job_id=p_job_id AND client_id=p_client_id AND actor_id=actor
     ORDER BY version DESC LIMIT 25 OFFSET p_offset) x;
  SELECT EXISTS(SELECT 1 FROM talent_private.shortlist_releases WHERE job_id=p_job_id AND client_id=p_client_id AND actor_id=actor
    ORDER BY version DESC OFFSET p_offset+25 LIMIT 1) INTO more;
  RETURN jsonb_build_object('releases',items,'has_more',more);
END $$;

CREATE FUNCTION public.get_shortlist_release(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; saved talent_private.shortlist_releases%ROWTYPE;
BEGIN
  -- Lock the gate before job to match release/finalization lock order.
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_version IS NULL OR p_version<1 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid release version.'; END IF;
  SELECT * INTO saved FROM talent_private.shortlist_releases WHERE job_id=p_job_id AND client_id=p_client_id AND actor_id=actor AND version=p_version;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Released shortlist unavailable.'; END IF;
  IF saved.has_hunt_assessment THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
  RETURN saved.snapshot;
END $$;

CREATE FUNCTION public.get_shortlist_history(p_client_id uuid,p_job_id uuid,p_offset integer DEFAULT 0) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; items jsonb; more boolean;
BEGIN
  -- History can contain HUNT identifiers, so enforce the same gate on
  -- directly callable RPCs as on the application API.
  PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
  actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
  IF p_offset IS NULL OR p_offset<0 OR p_offset>1000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid offset.'; END IF;
  SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.id DESC),'[]'::jsonb) INTO items FROM
    (SELECT id,action,actor_id,created_at,revision,version,details FROM talent_private.shortlist_events WHERE job_id=p_job_id
     ORDER BY id DESC LIMIT 50 OFFSET p_offset) x;
  SELECT EXISTS(SELECT 1 FROM talent_private.shortlist_events WHERE job_id=p_job_id ORDER BY id DESC OFFSET p_offset+50 LIMIT 1) INTO more;
  IF EXISTS (
    SELECT 1 FROM jsonb_array_elements(items) event
    CROSS JOIN LATERAL jsonb_array_elements(
      COALESCE(event->'details'->'added','[]'::jsonb) ||
      COALESCE(event->'details'->'removed','[]'::jsonb) ||
      COALESCE(event->'details'->'item_notes_changed','[]'::jsonb)) candidate
    WHERE candidate->>'kind'='hunt'
  ) THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
  RETURN jsonb_build_object('events',items,'has_more',more);
END $$;

REVOKE ALL ON FUNCTION public.get_shortlist_draft(uuid,uuid),public.save_shortlist_draft(uuid,uuid,bigint,text,jsonb),
 public.release_shortlist(uuid,uuid,bigint,uuid),public.list_shortlist_releases(uuid,uuid,integer),
 public.get_shortlist_release(uuid,uuid,integer),public.get_shortlist_history(uuid,uuid,integer),
 public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_shortlist_draft(uuid,uuid),public.save_shortlist_draft(uuid,uuid,bigint,text,jsonb),
 public.release_shortlist(uuid,uuid,bigint,uuid),public.list_shortlist_releases(uuid,uuid,integer),
 public.get_shortlist_release(uuid,uuid,integer),public.get_shortlist_history(uuid,uuid,integer),
 public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) TO authenticated;
