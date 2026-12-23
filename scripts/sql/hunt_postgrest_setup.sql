-- Synthetic auth claims ONLY for disposable candidate_review_test/PostgREST checks.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'candidate_review_test' THEN RAISE EXCEPTION 'Disposable test database required'; END IF; END $$;
CREATE ROLE authenticator NOINHERIT LOGIN;
GRANT anon, authenticated TO authenticator;
CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT COALESCE(NULLIF(current_setting('request.jwt.claims', true), ''), '{}')::jsonb $$;
CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT NULLIF(auth.jwt()->>'sub','')::uuid $$;
GRANT USAGE ON SCHEMA public TO anon, authenticated;
