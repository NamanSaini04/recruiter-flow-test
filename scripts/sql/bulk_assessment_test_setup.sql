-- Synthetic prerequisites ONLY. Run in an empty network-isolated disposable DB.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database()<>'bulk_assessment_test' THEN RAISE EXCEPTION 'Disposable DB required'; END IF; END $$;
DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
END $$;
CREATE SCHEMA auth;
CREATE SCHEMA talent_private;
CREATE TABLE auth.sessions(id uuid PRIMARY KEY,user_id uuid NOT NULL,not_after timestamptz);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('test.actor',true),'')::uuid $$;
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT jsonb_build_object('session_id',current_setting('test.session',true)) $$;
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL,owner_id uuid NOT NULL,status text NOT NULL,
 competency_revision integer NOT NULL,competency_framework jsonb NOT NULL,competency_approved_at timestamptz,competency_approved_by uuid);
CREATE TABLE public.talent_hunt_candidates(id uuid PRIMARY KEY,job_id uuid NOT NULL,source_title text);
CREATE TABLE public.talent_applications(id uuid PRIMARY KEY,job_id uuid NOT NULL,screening_revision integer NOT NULL,answers jsonb NOT NULL);
CREATE TABLE public.talent_application_assessment_contexts(application_id uuid PRIMARY KEY,competency_revision integer NOT NULL,
 screening_revision integer NOT NULL,competency_framework jsonb NOT NULL,screening_questionnaire jsonb NOT NULL);
CREATE TABLE public.talent_hunt_assessment_requests(id uuid PRIMARY KEY,candidate_id uuid NOT NULL,job_id uuid NOT NULL,actor_id uuid NOT NULL,
 session_id uuid NOT NULL,competency_revision integer NOT NULL,competency_framework jsonb NOT NULL,evidence_text text NOT NULL,state text NOT NULL);
CREATE TABLE talent_private.apply_assessment_requests(request_id uuid PRIMARY KEY,client_id uuid NOT NULL,job_id uuid NOT NULL,application_id uuid NOT NULL,
 actor_id uuid NOT NULL,session_id uuid NOT NULL,competency_revision integer NOT NULL,screening_revision integer NOT NULL,state text NOT NULL);
CREATE TABLE public.talent_hunt_assessments(id uuid PRIMARY KEY,candidate_id uuid NOT NULL,job_id uuid NOT NULL,version integer NOT NULL DEFAULT 1,
 competency_revision integer NOT NULL,competency_framework jsonb NOT NULL,model_id text NOT NULL,assessment_result jsonb NOT NULL,
 overall_score numeric,coverage numeric NOT NULL,generated_by uuid NOT NULL,generated_at timestamptz DEFAULT now());
CREATE TABLE public.talent_application_assessments(id uuid PRIMARY KEY,application_id uuid NOT NULL,model_id text NOT NULL,assessment_result jsonb NOT NULL,
 overall_score numeric,coverage numeric NOT NULL,generated_by uuid NOT NULL,generated_at timestamptz DEFAULT now());
CREATE TABLE public.talent_candidate_review_events(id bigint PRIMARY KEY,application_id uuid,assessment_id uuid,action text,competency_name text,updated_value jsonb);
CREATE TABLE public.talent_hunt_assessment_overrides(id bigint PRIMARY KEY,candidate_id uuid,assessment_id uuid,competency_name text,updated_value jsonb);
CREATE TABLE talent_private.assessment_generation_quota(actor_id uuid NOT NULL,reserved_at timestamptz NOT NULL);
CREATE TABLE talent_private.assessment_dev_gate(singleton boolean PRIMARY KEY,enabled boolean NOT NULL);
INSERT INTO talent_private.assessment_dev_gate VALUES(true,false);
CREATE FUNCTION talent_private.require_assessment_dev_enabled() RETURNS void LANGUAGE plpgsql AS $$
BEGIN IF NOT EXISTS(SELECT 1 FROM talent_private.assessment_dev_gate WHERE singleton AND enabled) THEN RAISE SQLSTATE 'PT503'; END IF; END $$;
CREATE FUNCTION talent_private.hunt_has_forbidden_controls(text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT false $$;
CREATE FUNCTION public.valid_competency_framework(jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$ SELECT true $$;
CREATE FUNCTION talent_private.lock_hunt_job(p_client_id uuid,p_job_id uuid) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE actor uuid:=auth.uid();
BEGIN
 PERFORM 1 FROM auth.sessions s WHERE s.user_id=actor AND s.id=(auth.jwt()->>'session_id')::uuid AND (s.not_after IS NULL OR s.not_after>now()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401'; END IF;
 PERFORM 1 FROM public.talent_roles r WHERE r.id=p_job_id AND r.client_id=p_client_id AND r.owner_id=actor AND r.status='Active' FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT404'; END IF;
 RETURN actor;
END $$;
INSERT INTO auth.sessions VALUES
 ('00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002',NULL),
 ('00000000-0000-4000-8000-000000000007','00000000-0000-4000-8000-000000000008',NULL);
INSERT INTO public.talent_roles VALUES ('00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000004',
 '00000000-0000-4000-8000-000000000002','Active',1,'{"competencies":[{"name":"SQL","weight":100}]}',now(),'00000000-0000-4000-8000-000000000002');
