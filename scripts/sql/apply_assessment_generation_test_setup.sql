-- Synthetic prerequisites ONLY for an empty disposable database.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'assessment_generation_test' THEN RAISE EXCEPTION 'Disposable database required'; END IF; END $$;
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA auth;
CREATE SCHEMA talent_private;
CREATE TABLE auth.sessions(id uuid PRIMARY KEY,user_id uuid NOT NULL,not_after timestamptz);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('test.actor',true),'')::uuid $$;
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT jsonb_build_object('session_id',current_setting('test.session',true)) $$;
CREATE FUNCTION talent_private.active_recruiter_session() RETURNS boolean LANGUAGE sql SECURITY DEFINER AS $$
 SELECT EXISTS(SELECT 1 FROM auth.sessions s WHERE s.id=(auth.jwt()->>'session_id')::uuid AND s.user_id=auth.uid()
   AND (s.not_after IS NULL OR s.not_after>statement_timestamp())) $$;
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL,owner_id uuid NOT NULL,status text NOT NULL);
CREATE TABLE public.talent_applications(id uuid PRIMARY KEY,job_id uuid NOT NULL REFERENCES public.talent_roles(id),
 screening_revision integer NOT NULL,status text NOT NULL DEFAULT 'Applied' CHECK(status='Applied'));
CREATE TABLE public.talent_application_assessment_contexts(application_id uuid PRIMARY KEY REFERENCES public.talent_applications(id),
 competency_revision integer NOT NULL,screening_revision integer NOT NULL,competency_framework jsonb NOT NULL,
 screening_questionnaire jsonb NOT NULL,captured_at timestamptz NOT NULL DEFAULT now());
INSERT INTO auth.sessions(id,user_id) VALUES
 ('00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002'),
 ('00000000-0000-4000-8000-000000000007','00000000-0000-4000-8000-000000000008');
INSERT INTO public.talent_roles VALUES ('00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','Active');
INSERT INTO public.talent_applications(id,job_id,screening_revision) VALUES
 ('00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000003',1);
INSERT INTO public.talent_application_assessment_contexts(application_id,competency_revision,screening_revision,competency_framework,screening_questionnaire)
 VALUES ('00000000-0000-4000-8000-000000000005',1,1,'{"competencies":[{"name":"Python","weight":100}]}','{"questions":[]}');
CREATE TABLE talent_private.assessment_generation_quota(actor_id uuid NOT NULL,reserved_at timestamptz NOT NULL);
REVOKE ALL ON talent_private.assessment_generation_quota FROM PUBLIC,anon,authenticated,service_role;
