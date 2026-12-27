-- New releases capture override attribution from the same selected audit event.
-- Apply with release traffic quiesced; do not rewrite existing snapshots.
-- Authorization, locking, gates, idempotency and ACLs remain unchanged.
CREATE OR REPLACE FUNCTION talent_private.shortlist_assessment(p_kind text,p_source_id uuid) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE aid uuid; captured_model_id text; comp_revision integer; framework jsonb; result jsonb; overall numeric; coverage numeric;
  overrides jsonb; comp jsonb; original jsonb; override_value jsonb; adjusted numeric; weight numeric;
  adjusted_coverage numeric:=0; weighted numeric:=0;
BEGIN
  IF p_kind='apply' THEN
    SELECT a.id,a.model_id,c.competency_revision,c.competency_framework,a.assessment_result,a.overall_score,a.coverage
      INTO aid,captured_model_id,comp_revision,framework,result,overall,coverage
      FROM public.talent_application_assessments a JOIN public.talent_application_assessment_contexts c ON c.application_id=a.application_id
      WHERE a.application_id=p_source_id ORDER BY a.generated_at DESC,a.id DESC LIMIT 1;
    IF aid IS NULL THEN RETURN NULL; END IF;
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.competency_name),'[]'::jsonb) INTO overrides FROM
      (SELECT DISTINCT ON (competency_name) competency_name,updated_value AS score,id AS event_id,reason,actor_id,created_at
       FROM public.talent_candidate_review_events WHERE application_id=p_source_id AND assessment_id=aid AND action='score_override'
       ORDER BY competency_name,id DESC) x;
  ELSE
    PERFORM talent_private.require_assessment_dev_enabled();
    SELECT a.id,a.model_id,a.competency_revision,a.competency_framework,a.assessment_result,a.overall_score,a.coverage
      INTO aid,captured_model_id,comp_revision,framework,result,overall,coverage FROM public.talent_hunt_assessments a
      WHERE a.candidate_id=p_source_id ORDER BY a.version DESC LIMIT 1;
    IF aid IS NULL THEN RETURN NULL; END IF;
    SELECT COALESCE(jsonb_agg(to_jsonb(x) ORDER BY x.competency_name),'[]'::jsonb) INTO overrides FROM
      (SELECT DISTINCT ON (competency_name) competency_name,updated_value AS score,id AS event_id,reason,actor_id,created_at
       FROM public.talent_hunt_assessment_overrides WHERE candidate_id=p_source_id AND assessment_id=aid
       ORDER BY competency_name,id DESC) x;
  END IF;
  -- Some older APPLY events were created through a direct RPC whose reason
  -- checks predate shortlist control-character validation. Reject an unsafe
  -- attribution before the release commits; never strip or invent content.
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(overrides) AS entry(value)
             WHERE talent_private.valid_shortlist_note(entry.value->>'reason',1000) IS DISTINCT FROM true) THEN
    RAISE SQLSTATE 'PT409' USING MESSAGE='Score override provenance unavailable.';
  END IF;
  FOR comp IN SELECT value FROM jsonb_array_elements(framework->'competencies') LOOP
    weight:=(comp->>'weight')::numeric;
    SELECT value INTO original FROM jsonb_array_elements(result->'competencies') WHERE value->>'competency_name'=comp->>'name';
    IF NOT FOUND THEN RAISE SQLSTATE 'PT409' USING MESSAGE='Assessment framework changed.'; END IF;
    SELECT value INTO override_value FROM jsonb_array_elements(overrides) WHERE value->>'competency_name'=comp->>'name';
    IF FOUND THEN adjusted:=(override_value->>'score')::numeric; ELSE adjusted:=(original->>'score')::numeric; END IF;
    IF adjusted IS NOT NULL THEN adjusted_coverage:=adjusted_coverage+weight; weighted:=weighted+(weight*adjusted/100); END IF;
  END LOOP;
  RETURN jsonb_build_object('assessment_id',aid,'model_id',captured_model_id,'competency_revision',comp_revision,'framework',framework,
    'assessment_result',result,'overall_score',overall,'coverage',coverage,'overrides',overrides,
    'adjusted_overall_score',CASE WHEN adjusted_coverage=100 THEN round(weighted,2) ELSE NULL END,
    'adjusted_coverage',adjusted_coverage);
END $$;
REVOKE ALL ON FUNCTION talent_private.shortlist_assessment(text,uuid) FROM PUBLIC,anon,authenticated,service_role;
