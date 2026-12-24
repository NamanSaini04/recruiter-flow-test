-- Synthetic test only. Existing saved releases are never rewritten.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'bulk_assessment_test' THEN RAISE EXCEPTION 'Disposable DB required'; END IF; END $$;
CREATE TEMP TABLE old_released_snapshot(snapshot jsonb NOT NULL);
INSERT INTO old_released_snapshot VALUES('{"assessment":{"assessment_result":{"competencies":[]}}}');
DO $$
DECLARE result jsonb; historical jsonb;
BEGIN
 SELECT snapshot INTO historical FROM old_released_snapshot;
 result:=talent_private.shortlist_assessment('apply','00000000-0000-4000-8000-000000000301');
 IF result->>'model_id'<>'fictional-mock-only' OR result->'assessment_result'->'competencies'->0->>'score'<>'50' THEN
  RAISE EXCEPTION 'new shortlist provenance or original score missing'; END IF;
 IF (SELECT snapshot FROM old_released_snapshot) IS DISTINCT FROM historical OR historical->'assessment' ? 'model_id' THEN
  RAISE EXCEPTION 'historical snapshot changed'; END IF;
 INSERT INTO public.talent_candidate_review_events VALUES(99,'00000000-0000-4000-8000-000000000301',
   (result->>'assessment_id')::uuid,'score_override','SQL','70');
 result:=talent_private.shortlist_assessment('apply','00000000-0000-4000-8000-000000000301');
 IF result->'assessment_result'->'competencies'->0->>'score'<>'50' OR result->'overrides'->0->>'score'<>'70'
    OR result->>'model_id'<>'fictional-mock-only' THEN RAISE EXCEPTION 'override replaced original or provenance'; END IF;
END $$;
SELECT 'PASS: new shortlist snapshots carry mock provenance, preserve original scores and leave old snapshots unchanged';
