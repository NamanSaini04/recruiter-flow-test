"""Fictional session/RLS checks in a network-disabled PostgreSQL container.

Uses the real legacy helpers and the new migration, but a synthetic Auth schema;
it does not establish real Supabase Auth, PostgREST, or full migration behavior.
No live project, provider or local verification runner is used.
"""
from pathlib import Path
import os
import select
import subprocess
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
env = {key: value for key, value in os.environ.items() if key not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-recruiter-status-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1']

setup = r"""
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA auth; CREATE SCHEMA talent_private;
GRANT USAGE ON SCHEMA public,auth,talent_private TO authenticated;
CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
CREATE TABLE auth.sessions(id uuid PRIMARY KEY,user_id uuid NOT NULL,not_after timestamptz);
REVOKE ALL ON auth.users,auth.sessions FROM PUBLIC,anon,authenticated,service_role;
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT coalesce(nullif(current_setting('test.claims',true),''),'{}')::jsonb $$;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT (auth.jwt()->>'sub')::uuid $$;
CREATE TABLE public.talent_clients(id uuid PRIMARY KEY,owner_id uuid NOT NULL);
ALTER TABLE public.talent_clients ENABLE ROW LEVEL SECURITY;
GRANT SELECT,INSERT ON public.talent_clients TO authenticated;
CREATE POLICY client_read ON public.talent_clients FOR SELECT TO authenticated USING(owner_id=(SELECT auth.uid()));
CREATE POLICY client_create ON public.talent_clients FOR INSERT TO authenticated WITH CHECK(owner_id=(SELECT auth.uid()));
"""

legacy = (ROOT / 'supabase/migrations/20261221000100_require_active_recruiter_session.sql').read_text()
legacy_guard = legacy[legacy.index('CREATE FUNCTION talent_private.active_recruiter_session()'):legacy.index('CREATE POLICY require_active_recruiter_session')]
review = (ROOT / 'supabase/migrations/20261223000100_candidate_review.sql').read_text()
review_guard = review[review.index('CREATE FUNCTION talent_private.lock_candidate_review_actor()'):review.index('CREATE FUNCTION public.get_candidate_review')]

fixtures = r"""
CREATE POLICY require_active_recruiter_session ON public.talent_clients AS RESTRICTIVE FOR ALL TO authenticated
 USING((SELECT talent_private.active_recruiter_session())) WITH CHECK((SELECT talent_private.active_recruiter_session()));
CREATE FUNCTION public.test_legacy_actor() RETURNS uuid LANGUAGE sql SECURITY DEFINER
 SET search_path=pg_catalog,pg_temp AS $$ SELECT talent_private.lock_candidate_review_actor() $$;
CREATE FUNCTION public.assert_visible_clients(expected integer) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF (SELECT count(*) FROM public.talent_clients)<>expected THEN RAISE EXCEPTION 'Unexpected RLS result.'; END IF;
END $$;
CREATE FUNCTION public.assert_denied() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF talent_private.active_recruiter_session() IS DISTINCT FROM false THEN RAISE EXCEPTION 'Invalid session accepted.'; END IF;
 PERFORM public.assert_visible_clients(0);
 BEGIN
  INSERT INTO public.talent_clients(id,owner_id) VALUES
   ('30000000-0000-4000-8000-000000000009','10000000-0000-4000-8000-000000000001');
  RAISE EXCEPTION 'Invalid session inserted through RLS.';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN
  PERFORM public.test_legacy_actor();
  RAISE EXCEPTION 'Invalid legacy actor accepted.';
 EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
END $$;
"""

claims = '{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000001"}'


def sql(text, *, check=True):
    return subprocess.run(psql, input=text, text=True, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=check, timeout=30)


started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name, '--network', 'none',
                            '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16'], env=env,
                   stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name], env=env, text=True).strip() != 'none':
        raise RuntimeError('Synthetic PostgreSQL must have no network.')
    for _ in range(60):
        if subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not become ready.')
    sql(setup + legacy_guard + review_guard + fixtures)
    sql((ROOT / 'supabase/migrations/20261224001200_recruiter_account_status_guard.sql').read_text())
    sql((ROOT / 'backend/tests/recruiter_account_guard_checks.sql').read_text())

    # An existing repeatable-read transaction retains its earlier snapshot: the
    # guard does not lock auth.users or promise atomic revocation. Once the ban
    # commits, a new READ COMMITTED statement must fail closed.
    held = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    held.stdin.write(f"SET test.claims='{claims}'; SET ROLE authenticated; BEGIN ISOLATION LEVEL REPEATABLE READ; "
                     "SELECT talent_private.active_recruiter_session(); SELECT 'ready'; "
                     "SELECT pg_sleep(2); SELECT talent_private.active_recruiter_session(); COMMIT;\n")
    held.stdin.close()
    ready, _, _ = select.select([held.stdout], [], [], 15)
    if not ready or held.stdout.readline().strip() != 't' or held.stdout.readline().strip() != 'ready':
        held.kill(); raise AssertionError('Could not establish earlier transaction snapshot.')
    sql("UPDATE auth.users SET banned_until=now()+interval '1 hour' WHERE id='10000000-0000-4000-8000-000000000001';")
    held.wait(timeout=15)
    remaining = held.stdout.read().strip().splitlines()
    if held.returncode or not remaining or remaining[-1] != 't':
        raise AssertionError('Repeatable-read snapshot behavior changed.')
    actual = sql(f"SET test.claims='{claims}'; SET ROLE authenticated; SELECT talent_private.active_recruiter_session();").stdout.strip()
    if actual != 'f':
        raise AssertionError('A new statement accepted a committed account ban.')
    print('PASS: synthetic legacy RLS/session guard, Auth ACL, read-only and account-state snapshot checks')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
