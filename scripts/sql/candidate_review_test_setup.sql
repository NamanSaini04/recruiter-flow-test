-- Fixture ONLY for an empty disposable database named candidate_review_test.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'candidate_review_test' THEN RAISE EXCEPTION 'Disposable test database required'; END IF; END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
END $$;
CREATE SCHEMA auth;
CREATE SCHEMA talent_private;
CREATE TABLE auth.sessions(id uuid PRIMARY KEY, user_id uuid NOT NULL, not_after timestamptz);
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT NULLIF(current_setting('test.actor', true),'')::uuid $$;
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT jsonb_build_object('session_id', current_setting('test.session', true)) $$;
CREATE FUNCTION talent_private.active_recruiter_session() RETURNS boolean LANGUAGE sql SECURITY DEFINER AS $$
 SELECT EXISTS(SELECT 1 FROM auth.sessions s WHERE s.id=(auth.jwt()->>'session_id')::uuid AND s.user_id=auth.uid()
 AND (s.not_after IS NULL OR s.not_after > statement_timestamp()))
$$;
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY, client_id uuid NOT NULL, owner_id uuid NOT NULL, status text NOT NULL);
CREATE TABLE public.talent_applications(id uuid PRIMARY KEY, job_id uuid NOT NULL REFERENCES public.talent_roles(id),
 status text NOT NULL DEFAULT 'Applied' CHECK(status = 'Applied'));
CREATE TABLE public.talent_application_assessments(id uuid PRIMARY KEY, application_id uuid NOT NULL REFERENCES public.talent_applications(id),
 assessment_result jsonb NOT NULL, generated_at timestamptz NOT NULL DEFAULT now());
INSERT INTO auth.sessions(id,user_id) VALUES ('00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002');
INSERT INTO auth.sessions(id,user_id) VALUES ('00000000-0000-4000-8000-000000000007','00000000-0000-4000-8000-000000000008');
INSERT INTO public.talent_roles VALUES ('00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','Active');
INSERT INTO public.talent_applications(id,job_id) VALUES ('00000000-0000-4000-8000-000000000005','00000000-0000-4000-8000-000000000003');
INSERT INTO public.talent_applications(id,job_id) VALUES
 ('00000000-0000-4000-8000-000000000010','00000000-0000-4000-8000-000000000003'),
 ('00000000-0000-4000-8000-000000000011','00000000-0000-4000-8000-000000000003');
INSERT INTO public.talent_application_assessments(id,application_id,assessment_result) VALUES
 ('00000000-0000-4000-8000-000000000006','00000000-0000-4000-8000-000000000005',
 '{"competencies":[{"competency_name":"Python","score":80,"evidence":[{"quote":"fictional evidence"}]},{"competency_name":"SQL","score":null,"missing_evidence":["example"]}]}');
