-- Reviewed, version-bound shortlist evidence capture.
-- Snapshot data is built only from locked, owner-scoped database records.

CREATE TABLE talent_private.shortlist_capture_attestations (
 request_id uuid PRIMARY KEY,
 client_id uuid NOT NULL,
 job_id uuid NOT NULL REFERENCES public.talent_roles(id) ON DELETE RESTRICT,
 actor_id uuid NOT NULL,
 session_id uuid NOT NULL,
 draft_revision bigint NOT NULL CHECK(draft_revision BETWEEN 0 AND 2147483646),
 fingerprint jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK (jsonb_typeof(fingerprint)='object' AND octet_length(fingerprint::text)<=100000)
);
REVOKE ALL ON talent_private.shortlist_capture_attestations FROM PUBLIC,anon,authenticated,service_role;

-- Resolve provenance only from the exact existing score-override event. The
-- assessment projection is rebuilt without changing the original AI result.
CREATE FUNCTION talent_private.shortlist_capture_assessment(p_kind text,p_source_id uuid,p_job_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; entry jsonb; provenance jsonb; captured jsonb:='[]'::jsonb;
BEGIN
 result:=talent_private.shortlist_assessment(p_kind,p_source_id);
 IF result IS NULL THEN RETURN NULL; END IF;
 FOR entry IN SELECT value FROM jsonb_array_elements(result->'overrides') LOOP
  IF p_kind='apply' THEN
   SELECT jsonb_build_object('reason',e.reason,'actor_id',e.actor_id,'created_at',e.created_at) INTO provenance
   FROM public.talent_candidate_review_events e
   JOIN public.talent_applications source ON source.id=e.application_id
   JOIN public.talent_application_assessments assessment ON assessment.id=e.assessment_id AND assessment.application_id=source.id
   WHERE source.id=p_source_id AND source.job_id=p_job_id AND e.action='score_override'
     AND e.id=(entry->>'event_id')::bigint AND e.assessment_id=(result->>'assessment_id')::uuid
     AND e.competency_name=entry->>'competency_name' AND e.updated_value=entry->'score';
  ELSIF p_kind='hunt' THEN
   SELECT jsonb_build_object('reason',e.reason,'actor_id',e.actor_id,'created_at',e.created_at) INTO provenance
   FROM public.talent_hunt_assessment_overrides e
   JOIN public.talent_hunt_candidates source ON source.id=e.candidate_id
   JOIN public.talent_hunt_assessments assessment ON assessment.id=e.assessment_id AND assessment.candidate_id=source.id AND assessment.job_id=source.job_id
   WHERE source.id=p_source_id AND source.job_id=p_job_id
     AND e.id=(entry->>'event_id')::bigint AND e.assessment_id=(result->>'assessment_id')::uuid
     AND e.competency_name=entry->>'competency_name' AND e.updated_value=entry->'score';
  ELSE RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid candidate source.';
  END IF;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Score override provenance unavailable.'; END IF;
  captured:=captured||jsonb_build_array(entry||provenance);
 END LOOP;
 RETURN jsonb_set(result,'{overrides}',captured,false);
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_capture_assessment(text,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Every entry here is obtained from persisted draft/source data. Caller input
-- never supplies assessments, interview content, answers, keys or results.
CREATE FUNCTION talent_private.shortlist_capture_data(p_client_id uuid,p_job_id uuid,p_owner_id uuid,p_items jsonb,p_private boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET timezone='UTC' AS $$
DECLARE item jsonb; source uuid; a record; iv jsonb; psych jsonb; public_psych jsonb; fp_iv jsonb; fp_psych jsonb;
 result_items jsonb:='[]'::jsonb; fingerprint_items jsonb:='[]'::jsonb; n integer; rr record; rowdata jsonb; watermark jsonb;
 interview_enabled boolean; interview_hunt boolean; psych_enabled boolean; psych_hunt boolean; capture_iv boolean; capture_psych boolean; candidate_label text; source_kind text; public_row jsonb; assessment jsonb; content_digest text;
BEGIN
 SELECT enabled,hunt_enabled INTO interview_enabled,interview_hunt FROM talent_private.interview_dev_gate WHERE singleton;
 SELECT enabled,hunt_enabled INTO psych_enabled,psych_hunt FROM talent_private.psych_dev_gate WHERE singleton;
 IF interview_enabled IS NULL OR psych_enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Shortlist capture unavailable.'; END IF;
 IF jsonb_typeof(p_items) IS DISTINCT FROM 'array' OR jsonb_array_length(p_items)>25 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Shortlist capture is too large.'; END IF;
 -- Source writers use SHARE NOWAIT. Grab all candidates before reading any
 -- assessments, interview or psych data. No source wait may create a cycle.
 FOR item IN SELECT value FROM jsonb_array_elements(p_items) ORDER BY value->>'kind',(value->>'id')::uuid LOOP
  IF item->>'kind'='hunt' THEN
   PERFORM talent_private.require_assessment_dev_enabled();
   PERFORM 1 FROM public.talent_hunt_candidates WHERE id=(item->>'id')::uuid AND job_id=p_job_id FOR UPDATE NOWAIT;
  ELSE
   PERFORM 1 FROM public.talent_applications WHERE id=(item->>'id')::uuid AND job_id=p_job_id FOR UPDATE NOWAIT;
  END IF;
  IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Candidate unavailable.'; END IF;
 END LOOP;
 FOR item IN SELECT value FROM jsonb_array_elements(p_items) LOOP
  source:=(item->>'id')::uuid;
  capture_iv:=interview_enabled AND (item->>'kind'<>'hunt' OR interview_hunt);
  capture_psych:=psych_enabled AND (item->>'kind'<>'hunt' OR psych_hunt);
  IF item->>'kind'='apply' THEN
   SELECT candidate_name INTO candidate_label FROM public.talent_applications WHERE id=source AND job_id=p_job_id;
  ELSE
   SELECT source_title INTO candidate_label FROM public.talent_hunt_candidates WHERE id=source AND job_id=p_job_id;
  END IF;
  watermark:=talent_private.shortlist_watermark(item->>'kind',source);
  IF jsonb_build_object('assessment_id',item->'assessment_id','override_watermark',item->'override_watermark') IS DISTINCT FROM watermark THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate assessment changed; review and save draft again.'; END IF;
  iv:='[]'::jsonb; fp_iv:='[]'::jsonb;
  -- A disabled gate means this domain is not queried at all. The outcome is
  -- identical whether or not protected records exist behind that gate.
  IF capture_iv THEN
   PERFORM talent_private.require_interview_dev(); PERFORM talent_private.require_interview_hunt(item->>'kind');
   SELECT count(*) INTO n FROM talent_private.interviews i WHERE i.client_id=p_client_id AND i.job_id=p_job_id AND i.owner_id=p_owner_id
    AND i.candidate_kind=item->>'kind' AND i.candidate_id=source;
   IF n>10 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Too many interview records to capture.'; END IF;
   SELECT COALESCE(jsonb_agg(talent_private.interview_record(i.id) ORDER BY i.id),'[]'::jsonb),
          COALESCE(jsonb_agg(jsonb_build_object('id',i.id,'revision',i.revision) ORDER BY i.id),'[]'::jsonb)
    INTO iv,fp_iv FROM talent_private.interviews i WHERE i.client_id=p_client_id AND i.job_id=p_job_id AND i.owner_id=p_owner_id
     AND i.candidate_kind=item->>'kind' AND i.candidate_id=source;
  END IF;
  psych:='[]'::jsonb; public_psych:='[]'::jsonb; fp_psych:='[]'::jsonb;
  IF capture_psych THEN
   PERFORM talent_private.require_psych_dev(); PERFORM talent_private.require_psych_hunt(item->>'kind');
   SELECT count(*) INTO n FROM talent_private.psych_assignments pa WHERE pa.client_id=p_client_id AND pa.job_id=p_job_id AND pa.owner_id=p_owner_id
    AND pa.candidate_kind=item->>'kind' AND pa.candidate_id=source;
   IF n>10 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Too many assessment assignments to capture.'; END IF;
   -- Reopen/revoke can modify assignment rows without taking the candidate
   -- lock. NOWAIT avoids waiting while holding source locks in reverse order.
   FOR a IN SELECT * FROM talent_private.psych_assignments pa WHERE pa.client_id=p_client_id AND pa.job_id=p_job_id
      AND pa.owner_id=p_owner_id AND pa.candidate_kind=item->>'kind' AND pa.candidate_id=source ORDER BY pa.id FOR SHARE NOWAIT LOOP
    SELECT t.kind INTO STRICT rr FROM talent_private.psych_templates t WHERE t.id=a.template_id AND t.client_id=p_client_id AND t.job_id=p_job_id AND t.owner_id=p_owner_id;
    rowdata:=jsonb_build_object('client_id',p_client_id,'job_id',p_job_id,'owner_id',p_owner_id,'candidate_kind',a.candidate_kind,'candidate_id',a.candidate_id,
      'assignment_id',a.id,'template_id',a.template_id,'template_version',a.template_version,'template_kind',rr.kind,
      'layer',a.spec->>'layer','source_version',a.spec->>'source_version','status',a.status,
      'response_version',a.response_version,'link_revision',a.link_revision);
    fp_psych:=fp_psych||jsonb_build_array(rowdata);
    IF a.status='completed' THEN
     SELECT * INTO rr FROM talent_private.psych_response_versions r WHERE r.assignment_id=a.id AND r.version=a.response_version;
     IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment result unavailable.'; END IF;
     rowdata:=rowdata||jsonb_build_object('submitted_at',rr.submitted_at,'result',rr.result);
     source_kind:=CASE a.spec->>'source_version' WHEN 'fictional-demo-v1' THEN 'fictional_demo'
       WHEN 'ai-by-ai-2026-12-v1' THEN 'authorized_private' ELSE NULL END;
     IF source_kind IS NULL THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment source unavailable.'; END IF;
     public_row:=(rowdata-'client_id'-'job_id'-'owner_id')||jsonb_build_object('source_kind',source_kind,'validation_version',1);
     public_psych:=public_psych||jsonb_build_array(public_row);
     IF p_private THEN rowdata:=rowdata||jsonb_build_object('responses',rr.responses,'spec',a.spec);
     ELSE rowdata:=public_row; END IF;
     psych:=psych||jsonb_build_array(rowdata);
    END IF;
   END LOOP;
  END IF;
  assessment:=talent_private.shortlist_capture_assessment(item->>'kind',source,p_job_id);
  -- Digest only the public projection; private source and answers never enter it.
  content_digest:=encode(sha256(convert_to((jsonb_build_object('kind',item->'kind','id',item->'id','label',candidate_label,
    'note',item->'note','assessment',assessment,'interviews',CASE WHEN capture_iv THEN iv ELSE NULL END,
    'psychometric',CASE WHEN capture_psych THEN public_psych ELSE NULL END,'interview_captured',capture_iv,
    'psychometric_captured',capture_psych,'interview_enabled',interview_enabled,'psychometric_enabled',psych_enabled))::text,'UTF8')),'hex');
  result_items:=result_items||jsonb_build_array(jsonb_build_object('kind',item->'kind','id',item->'id',
     'label',candidate_label,'note',item->'note','assessment',assessment,'interviews',CASE WHEN capture_iv THEN iv ELSE NULL END,
     'psychometric',CASE WHEN capture_psych THEN psych ELSE NULL END));
  fingerprint_items:=fingerprint_items||jsonb_build_array(jsonb_build_object('kind',item->'kind','id',item->'id',
     'assessment_watermark',watermark,'interview_captured',capture_iv,'psychometric_captured',capture_psych,
     'interviews',fp_iv,'psychometric',fp_psych,'content_sha256',content_digest));
 END LOOP;
 IF octet_length(result_items::text)>2000000 OR octet_length(fingerprint_items::text)>100000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Shortlist capture is too large.'; END IF;
 RETURN jsonb_build_object('items',result_items,'fingerprint',fingerprint_items);
EXCEPTION WHEN lock_not_available THEN RAISE SQLSTATE 'PT409' USING MESSAGE='A candidate record is being changed; retry.';
 WHEN no_data_found THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment source unavailable.';
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_capture_data(uuid,uuid,uuid,jsonb,boolean) FROM PUBLIC,anon,authenticated,service_role;

-- Shared gates precede role/source locks in every new path and remain locked
-- until transaction end. Disabled gates are only required when evidence exists.
CREATE FUNCTION talent_private.lock_shortlist_capture_gates() RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM 1 FROM talent_private.assessment_dev_gate WHERE singleton FOR SHARE;
 PERFORM 1 FROM talent_private.interview_dev_gate WHERE singleton FOR SHARE;
 PERFORM 1 FROM talent_private.psych_dev_gate WHERE singleton FOR SHARE;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_shortlist_capture_gates() FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION talent_private.shortlist_service_actor(p_client_id uuid,p_job_id uuid,p_actor_id uuid,p_session_id uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF p_actor_id IS NULL OR p_session_id IS NULL THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session unavailable.'; END IF;
 PERFORM 1 FROM auth.sessions s WHERE s.id=p_session_id AND s.user_id=p_actor_id AND (s.not_after IS NULL OR s.not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401' USING MESSAGE='Recruiter session unavailable.'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=p_actor_id AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Requisition unavailable.'; END IF;
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_service_actor(uuid,uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.shortlist_capture_preflight(p_client_id uuid,p_job_id uuid,p_actor_id uuid,p_session_id uuid,p_expected_revision bigint)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE draft talent_private.shortlist_drafts%ROWTYPE; captured jsonb;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 PERFORM talent_private.shortlist_service_actor(p_client_id,p_job_id,p_actor_id,p_session_id);
 SELECT * INTO draft FROM talent_private.shortlist_drafts WHERE job_id=p_job_id AND client_id=p_client_id AND owner_id=p_actor_id FOR SHARE;
 IF NOT FOUND OR draft.revision IS DISTINCT FROM p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist changed; review and save draft again.'; END IF;
 IF jsonb_array_length(draft.items)=0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Select at least one candidate.'; END IF;
 captured:=talent_private.shortlist_capture_data(p_client_id,p_job_id,p_actor_id,draft.items,true);
 RETURN captured||jsonb_build_object('revision',draft.revision);
END $$;
REVOKE ALL ON FUNCTION public.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.shortlist_attest_capture(p_client_id uuid,p_job_id uuid,p_actor_id uuid,p_session_id uuid,p_request_id uuid,p_expected_revision bigint,p_fingerprint jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE draft talent_private.shortlist_drafts%ROWTYPE; captured jsonb; prior talent_private.shortlist_capture_attestations%ROWTYPE;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 PERFORM talent_private.shortlist_service_actor(p_client_id,p_job_id,p_actor_id,p_session_id);
 IF p_request_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=2147483647
    OR jsonb_typeof(p_fingerprint) IS DISTINCT FROM 'array' OR octet_length(p_fingerprint::text)>100000 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist review.'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,84194502));
 IF EXISTS(SELECT 1 FROM talent_private.shortlist_cancelled_requests WHERE request_id=p_request_id)
    OR EXISTS(SELECT 1 FROM talent_private.shortlist_releases WHERE request_id=p_request_id) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Release request unavailable.'; END IF;
 SELECT * INTO prior FROM talent_private.shortlist_capture_attestations WHERE request_id=p_request_id;
 IF FOUND THEN
  IF prior.client_id<>p_client_id OR prior.job_id<>p_job_id OR prior.actor_id<>p_actor_id OR prior.session_id<>p_session_id
    OR prior.draft_revision<>p_expected_revision OR prior.fingerprint->'items' IS DISTINCT FROM p_fingerprint THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Review request conflict.'; END IF;
  RETURN jsonb_build_object('request_id',p_request_id,'revision',p_expected_revision);
 END IF;
 SELECT * INTO draft FROM talent_private.shortlist_drafts WHERE job_id=p_job_id AND client_id=p_client_id AND owner_id=p_actor_id FOR UPDATE;
 IF NOT FOUND OR draft.revision IS DISTINCT FROM p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist changed; review and save draft again.'; END IF;
 IF (SELECT count(*) FROM talent_private.shortlist_capture_attestations WHERE job_id=p_job_id)>=1000 THEN
  RAISE SQLSTATE 'PT429' USING MESSAGE='Shortlist review capacity unavailable.'; END IF;
 captured:=talent_private.shortlist_capture_data(p_client_id,p_job_id,p_actor_id,draft.items,false);
 IF captured->'fingerprint' IS DISTINCT FROM p_fingerprint THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate records changed; review again.'; END IF;
 INSERT INTO talent_private.shortlist_capture_attestations(request_id,client_id,job_id,actor_id,session_id,draft_revision,fingerprint)
 VALUES(p_request_id,p_client_id,p_job_id,p_actor_id,p_session_id,p_expected_revision,jsonb_build_object('items',p_fingerprint));
 RETURN jsonb_build_object('request_id',p_request_id,'revision',p_expected_revision);
END $$;
REVOKE ALL ON FUNCTION public.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb) FROM PUBLIC,anon,authenticated,service_role;


-- This exposes only feature configuration, never candidate existence or data.
CREATE FUNCTION public.shortlist_capture_capabilities(p_client_id uuid,p_job_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; interview_enabled boolean; psych_enabled boolean;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 SELECT enabled INTO interview_enabled FROM talent_private.interview_dev_gate WHERE singleton;
 SELECT enabled INTO psych_enabled FROM talent_private.psych_dev_gate WHERE singleton;
 IF interview_enabled IS NULL OR psych_enabled IS NULL THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Shortlist capture unavailable.'; END IF;
 RETURN jsonb_build_object('interview_enabled',interview_enabled,'psychometric_enabled',psych_enabled);
END $$;
REVOKE ALL ON FUNCTION public.shortlist_capture_capabilities(uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Existing historic snapshots keep their old JSON shape. A saved capture can
-- only be replayed/read while the original protected feature gates are open.
CREATE FUNCTION talent_private.require_shortlist_capture_snapshot(p_snapshot jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item jsonb;
BEGIN
 FOR item IN SELECT value FROM jsonb_array_elements(p_snapshot->'items') LOOP
  IF item ? 'interviews' THEN
   PERFORM talent_private.require_interview_dev(); PERFORM talent_private.require_interview_hunt(item->>'kind');
  END IF;
  IF item ? 'psychometric' THEN
   PERFORM talent_private.require_psych_dev(); PERFORM talent_private.require_psych_hunt(item->>'kind');
  END IF;
 END LOOP;
END $$;
REVOKE ALL ON FUNCTION talent_private.require_shortlist_capture_snapshot(jsonb) FROM PUBLIC,anon,authenticated,service_role;

-- The owner can call these renamed implementations only through the gated
-- wrappers below. No authenticated or service-role user can bypass a review.
ALTER FUNCTION public.release_shortlist(uuid,uuid,bigint,uuid) RENAME TO shortlist_release_legacy_internal;
REVOKE ALL ON FUNCTION public.shortlist_release_legacy_internal(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
ALTER FUNCTION public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) RENAME TO shortlist_reconcile_legacy_internal;
REVOKE ALL ON FUNCTION public.shortlist_reconcile_legacy_internal(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;
ALTER FUNCTION public.get_shortlist_release(uuid,uuid,integer) RENAME TO shortlist_get_legacy_internal;
REVOKE ALL ON FUNCTION public.shortlist_get_legacy_internal(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.release_shortlist(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; session_id uuid; draft talent_private.shortlist_drafts%ROWTYPE; prior talent_private.shortlist_releases%ROWTYPE;
 att talent_private.shortlist_capture_attestations%ROWTYPE; capture jsonb; receipt jsonb; snap jsonb; updated_items jsonb;
 needs_review boolean; interview_enabled boolean; psych_enabled boolean;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_request_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=2147483647 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist release.'; END IF;
 session_id:=(auth.jwt()->>'session_id')::uuid;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,84194502));
 SELECT * INTO prior FROM talent_private.shortlist_releases WHERE request_id=p_request_id;
 IF FOUND THEN
  receipt:=public.shortlist_release_legacy_internal(p_client_id,p_job_id,p_expected_revision,p_request_id);
  PERFORM talent_private.require_shortlist_capture_snapshot(receipt->'release');
  RETURN receipt;
 END IF;
 SELECT * INTO draft FROM talent_private.shortlist_drafts WHERE job_id=p_job_id AND client_id=p_client_id AND owner_id=actor FOR UPDATE;
 IF NOT FOUND OR draft.revision IS DISTINCT FROM p_expected_revision THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Shortlist changed; review and save draft again.'; END IF;
 IF jsonb_array_length(draft.items)=0 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Select at least one candidate.'; END IF;
 capture:=talent_private.shortlist_capture_data(p_client_id,p_job_id,actor,draft.items,false);
 SELECT enabled INTO interview_enabled FROM talent_private.interview_dev_gate WHERE singleton;
 SELECT enabled INTO psych_enabled FROM talent_private.psych_dev_gate WHERE singleton;
 needs_review:=interview_enabled OR psych_enabled;
 SELECT * INTO att FROM talent_private.shortlist_capture_attestations WHERE request_id=p_request_id;
 IF FOUND THEN
  IF att.client_id<>p_client_id OR att.job_id<>p_job_id OR att.actor_id<>actor OR att.session_id<>session_id
   OR att.draft_revision<>p_expected_revision OR att.fingerprint->'items' IS DISTINCT FROM capture->'fingerprint' THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate records require a current reviewed release.'; END IF;
 ELSIF needs_review THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate records require a current reviewed release.';
 END IF;
 receipt:=public.shortlist_release_legacy_internal(p_client_id,p_job_id,p_expected_revision,p_request_id);
 IF NOT needs_review THEN RETURN receipt; END IF;
 SELECT jsonb_agg(r.value || jsonb_build_object('assessment',c.value->'assessment') ||
    CASE WHEN jsonb_typeof(c.value->'interviews')='array' THEN jsonb_build_object('interviews',c.value->'interviews') ELSE '{}'::jsonb END ||
    CASE WHEN jsonb_typeof(c.value->'psychometric')='array' THEN jsonb_build_object('psychometric',c.value->'psychometric') ELSE '{}'::jsonb END
    ORDER BY r.ordinality) INTO updated_items
 FROM jsonb_array_elements(receipt->'release'->'items') WITH ORDINALITY r(value,ordinality)
 JOIN jsonb_array_elements(capture->'items') WITH ORDINALITY c(value,ordinality) USING (ordinality)
 WHERE r.value->'kind'=c.value->'kind' AND r.value->'id'=c.value->'id';
 IF jsonb_array_length(updated_items) IS DISTINCT FROM jsonb_array_length(draft.items) THEN
  RAISE SQLSTATE 'PT409' USING MESSAGE='Candidate records changed; review again.'; END IF;
 snap:=jsonb_set(receipt->'release','{items}',updated_items,false);
 IF octet_length(snap::text)>2000000 THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Released shortlist is too large.'; END IF;
 UPDATE talent_private.shortlist_releases SET snapshot=snap WHERE request_id=p_request_id AND job_id=p_job_id AND client_id=p_client_id AND actor_id=actor;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Release request conflict.'; END IF;
 RETURN jsonb_build_object('revision',receipt->'revision','release',snap);
END $$;
REVOKE ALL ON FUNCTION public.release_shortlist(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.get_shortlist_release(p_client_id uuid,p_job_id uuid,p_version integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE saved jsonb;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 saved:=public.shortlist_get_legacy_internal(p_client_id,p_job_id,p_version);
 PERFORM talent_private.require_shortlist_capture_snapshot(saved);
 RETURN saved;
END $$;
REVOKE ALL ON FUNCTION public.get_shortlist_release(uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;

CREATE FUNCTION public.reconcile_shortlist_release(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE receipt jsonb;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 receipt:=public.shortlist_reconcile_legacy_internal(p_client_id,p_job_id,p_expected_revision,p_request_id);
 IF receipt->>'state'='completed' THEN
  PERFORM talent_private.require_shortlist_capture_snapshot(receipt->'release');
 END IF;
 RETURN receipt;
END $$;
REVOKE ALL ON FUNCTION public.reconcile_shortlist_release(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Read-only idempotency lookup: unlike reconciliation, absence does not fence
-- a request. Same UUID lock prevents returning not_found while a release is
-- already committing. Do not reveal another actor/job's request existence.
CREATE FUNCTION public.get_shortlist_request_result(p_client_id uuid,p_job_id uuid,p_expected_revision bigint,p_request_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; session_id uuid; saved talent_private.shortlist_releases%ROWTYPE; att talent_private.shortlist_capture_attestations%ROWTYPE;
BEGIN
 PERFORM talent_private.lock_shortlist_capture_gates();
 actor:=talent_private.lock_hunt_job(p_client_id,p_job_id);
 IF p_request_id IS NULL OR p_expected_revision IS NULL OR p_expected_revision<0 OR p_expected_revision>=2147483647 THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid shortlist request.'; END IF;
 session_id:=(auth.jwt()->>'session_id')::uuid;
 PERFORM pg_advisory_xact_lock(hashtextextended(p_request_id::text,84194502));
 SELECT * INTO saved FROM talent_private.shortlist_releases WHERE request_id=p_request_id AND job_id=p_job_id AND client_id=p_client_id
  AND actor_id=actor AND draft_revision=p_expected_revision;
 IF NOT FOUND THEN RETURN jsonb_build_object('state','not_found'); END IF;
 IF saved.has_hunt_assessment THEN PERFORM talent_private.require_assessment_dev_enabled(); END IF;
 PERFORM talent_private.require_shortlist_capture_snapshot(saved.snapshot);
 SELECT * INTO att FROM talent_private.shortlist_capture_attestations WHERE request_id=p_request_id;
 IF FOUND THEN
  IF att.client_id<>p_client_id OR att.job_id<>p_job_id OR att.actor_id<>actor OR att.draft_revision<>p_expected_revision THEN
   RAISE SQLSTATE 'PT409' USING MESSAGE='Review request unavailable.'; END IF;
  RETURN jsonb_build_object('state','completed','revision',saved.result_revision,'release',saved.snapshot,'fingerprint',att.fingerprint->'items');
 END IF;
 RETURN jsonb_build_object('state','completed','revision',saved.result_revision,'release',saved.snapshot,'fingerprint',NULL);
END $$;
REVOKE ALL ON FUNCTION public.get_shortlist_request_result(uuid,uuid,bigint,uuid) FROM PUBLIC,anon,authenticated,service_role;

-- Only the trusted backend can inspect raw inputs or issue review attestations.
GRANT EXECUTE ON FUNCTION public.shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint),
 public.shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb) TO service_role;
-- Recruiters can read feature status and release only through gated wrappers.
GRANT EXECUTE ON FUNCTION public.shortlist_capture_capabilities(uuid,uuid),
 public.release_shortlist(uuid,uuid,bigint,uuid),public.get_shortlist_release(uuid,uuid,integer),
 public.reconcile_shortlist_release(uuid,uuid,bigint,uuid),public.get_shortlist_request_result(uuid,uuid,bigint,uuid) TO authenticated;
