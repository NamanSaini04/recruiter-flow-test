-- Isolated development only. Fully drain application and worker DB sessions
-- before the transactional migration: old invoked bodies may outlive DDL.
-- Reuse 018's unknown/legacy/enforced APPLY cutover; no new gate is created.
-- Only the five named signed-user RPCs are covered. Service-only finalizers,
-- candidate submission, direct-table RLS, Storage and bulk worker operations
-- retain their existing authorization and recovery behavior. No provider is
-- enabled and no pending assessment is cleared or retried.
-- Context/latest never required the assessment gate; retain that behavior.
-- Under the enforced 018 cutover, pin the currently owned job and matching
-- application through read completion. Verified legacy mode retains the old
-- unlocked read semantics. Never call this before application's FOR UPDATE.
CREATE FUNCTION talent_private.m9_lock_apply_assessment_scope(p_client uuid,p_job uuid,p_application uuid)
RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; phase text;
BEGIN
 SELECT g.cutover INTO phase FROM talent_private.m9_apply_review_gate g WHERE singleton FOR SHARE;
 IF phase='legacy' THEN RETURN; END IF;
 IF phase IS DISTINCT FROM 'enforced' THEN RAISE SQLSTATE 'PT503' USING MESSAGE='Assessment unavailable.'; END IF;
 actor:=talent_private.lock_candidate_review_actor();
 IF p_client IS NULL OR p_job IS NULL OR p_application IS NULL THEN
  RAISE SQLSTATE 'PT422' USING MESSAGE='Invalid application identifiers.'; END IF;
 -- Historical context reads have never required an active job; preserve it.
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job AND r.client_id=p_client AND r.owner_id=actor FOR SHARE NOWAIT;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Application unavailable.'; END IF;
 PERFORM 1 FROM public.talent_applications a WHERE a.id=p_application AND a.job_id=p_job FOR SHARE NOWAIT;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404' USING MESSAGE='Application unavailable.'; END IF;
EXCEPTION WHEN lock_not_available THEN
 RAISE SQLSTATE 'PT409' USING MESSAGE='Application busy; retry.';
END $$;
REVOKE ALL ON FUNCTION talent_private.m9_lock_apply_assessment_scope(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;

ALTER FUNCTION public.get_application_assessment_context(uuid,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_application_assessment_context(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_application_assessment_context(p_client_id uuid,p_job_id uuid,p_application_id uuid)
RETURNS TABLE(application_id uuid,job_id uuid,competency_revision integer,screening_revision integer,
 competency_framework jsonb,screening_questionnaire jsonb,captured_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 PERFORM talent_private.m9_lock_apply_assessment_scope(p_client_id,p_job_id,p_application_id);
 RETURN QUERY SELECT c.* FROM talent_private.get_application_assessment_context(p_client_id,p_job_id,p_application_id) c;
END $$;
REVOKE ALL ON FUNCTION public.get_application_assessment_context(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_application_assessment_context(uuid,uuid,uuid) TO authenticated;

-- The original latest-assessment body calls public context by name. Mark it
-- VOLATILE so the nested scoped guard can hold authorization locks; preserve
-- its output, owner/session checks and historical snapshot semantics.
ALTER FUNCTION public.get_latest_application_assessment(uuid,uuid,uuid) SET SCHEMA talent_private;
ALTER FUNCTION talent_private.get_latest_application_assessment(uuid,uuid,uuid) VOLATILE;
REVOKE ALL ON FUNCTION talent_private.get_latest_application_assessment(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_latest_application_assessment(p_client_id uuid,p_job_id uuid,p_application_id uuid)
RETURNS TABLE(assessment_id uuid,application_id uuid,job_id uuid,competency_revision integer,screening_revision integer,
 model_id text,rubric_version text,assessment_result jsonb,overall_score numeric,coverage numeric,cv_text_available boolean,
 generated_by uuid,generated_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 PERFORM talent_private.m9_lock_apply_assessment_scope(p_client_id,p_job_id,p_application_id);
 RETURN QUERY SELECT a.* FROM talent_private.get_latest_application_assessment(p_client_id,p_job_id,p_application_id) a;
END $$;
REVOKE ALL ON FUNCTION public.get_latest_application_assessment(uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_latest_application_assessment(uuid,uuid,uuid) TO authenticated;

-- These operations already require the assessment gate: lock it first,
-- followed by the APPLY gate, same-job advisory lock, and original checks.
ALTER FUNCTION public.list_recruiter_application_assessments(uuid,uuid,uuid,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.list_recruiter_application_assessments(uuid,uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.list_recruiter_application_assessments(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_offset integer DEFAULT 0)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 PERFORM talent_private.m9_lock_apply_assessment_scope(p_client_id,p_job_id,p_application_id);
 RETURN talent_private.list_recruiter_application_assessments(p_client_id,p_job_id,p_application_id,p_offset);
END $$;
REVOKE ALL ON FUNCTION public.list_recruiter_application_assessments(uuid,uuid,uuid,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.list_recruiter_application_assessments(uuid,uuid,uuid,integer) TO authenticated;

ALTER FUNCTION public.get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.get_recruiter_application_assessment_version(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_assessment_id uuid)
RETURNS TABLE(assessment_id uuid,application_id uuid,job_id uuid,competency_revision integer,screening_revision integer,
 model_id text,rubric_version text,assessment_result jsonb,overall_score numeric,coverage numeric,cv_text_available boolean,
 generated_by uuid,generated_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 PERFORM talent_private.m9_lock_apply_assessment_scope(p_client_id,p_job_id,p_application_id);
 RETURN QUERY SELECT a.* FROM talent_private.get_recruiter_application_assessment_version(p_client_id,p_job_id,p_application_id,p_assessment_id) a;
END $$;
REVOKE ALL ON FUNCTION public.get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid) TO authenticated;

ALTER FUNCTION public.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer) SET SCHEMA talent_private;
REVOKE ALL ON FUNCTION talent_private.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION public.reserve_recruiter_application_assessment(p_client_id uuid,p_job_id uuid,p_application_id uuid,p_request_id uuid,
 p_expected_competency_revision integer,p_expected_screening_revision integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM talent_private.require_assessment_dev_enabled();
 PERFORM talent_private.m9_guard_apply_review(p_client_id,p_job_id);
 RETURN talent_private.reserve_recruiter_application_assessment(p_client_id,p_job_id,p_application_id,p_request_id,
  p_expected_competency_revision,p_expected_screening_revision);
END $$;
REVOKE ALL ON FUNCTION public.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer) TO authenticated;
