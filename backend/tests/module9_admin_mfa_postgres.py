"""Fictional MFA checks; a standalone test, not the verification runner.

Uses cached postgres:16 in a network-disabled disposable container. Synthetic
claims and tables do not prove real Auth, JWT, or PostgREST behavior.
"""
from pathlib import Path
import os
import select
import subprocess
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-m9-mfa-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres',
                 '-d', 'candidate_review_test', '-v', 'ON_ERROR_STOP=1']
admin = '30000000-0000-4000-8000-000000000001'
session = '30000000-0000-4000-8000-000000000002'
factor_a = '30000000-0000-4000-8000-000000000005'
factor_b = '30000000-0000-4000-8000-000000000006'
foreign_factor = '30000000-0000-4000-8000-000000000007'
owner = '00000000-0000-4000-8000-000000000002'
client = '00000000-0000-4000-8000-000000000004'
job = '00000000-0000-4000-8000-000000000003'
application = '00000000-0000-4000-8000-000000000005'


def sql(statement, *, check=True):
    return subprocess.run(psql, input='\\set VERBOSITY verbose\n' + statement, text=True, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check, timeout=35)


def actor(uid, sid, statement, aal='aal2'):
    return (f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; "
            f"SET ROLE authenticated; {statement}")


def admin_call():
    return actor(admin, session, f"SELECT public.m9_access_list('{client}','{job}',0);")


def denied(statement, code):
    result = sql(statement, check=False)
    if result.returncode == 0 or code not in result.stderr:
        raise AssertionError(f'Expected {code} denial.')


def held(statement):
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + '\n'); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill(); raise AssertionError('Could not observe locked transaction.')
    return proc


def serialized(held_statement, statement):
    first = held(held_statement)
    second = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second.stdin.write(statement + '\n'); second.stdin.close(); time.sleep(.2)
    if second.poll() is not None: raise AssertionError('Security change did not wait.')
    first.wait(timeout=20); second.wait(timeout=20)
    if first.returncode or second.returncode: raise AssertionError('Serialized operation failed.')


def open_held(statement):
    """Keep stdin open after the transaction proves its row lock is held."""
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + "\nSELECT 'locked';\n")
    proc.stdin.flush()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill(); raise AssertionError('Could not synchronize test transaction.')
    return proc


started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name,
                            '--network', 'none', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
                            'postgres:16'], env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    network = subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name], env=env, text=True).strip()
    if network != 'none': raise RuntimeError('Test container must have networking disabled.')
    for _ in range(60):
        if subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            if subprocess.run(docker + ['exec', name, 'createdb', '-U', 'postgres', 'candidate_review_test'],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0: break
        time.sleep(.5)
    else: raise RuntimeError('Disposable PostgreSQL did not start.')
    sql((ROOT / 'scripts/sql/candidate_review_test_setup.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261223000100_candidate_review.sql').read_text())
    sql(f"""
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
    CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status text NOT NULL);
    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$
     SELECT jsonb_build_object('role','authenticated','sub',current_setting('test.actor',true),
       'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{admin}',now());
    INSERT INTO auth.sessions(id,user_id) VALUES ('{session}','{admin}');
    INSERT INTO auth.mfa_factors VALUES ('{factor_a}','{admin}','verified');
    CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
    """)
    for prefix in ('20261224000800_', '20261224001100_', '20261224001200_', '20261224001300_'):
        paths = list((ROOT / 'supabase/migrations').glob(prefix + '*.sql'))
        if len(paths) != 1: raise RuntimeError('Expected migration missing or ambiguous.')
        sql(paths[0].read_text())

    # The development gate remains disabled regardless of Auth schema.
    denied(admin_call(), 'PT503')
    # Incompatible Auth schema does not block migrations and fails the gate.
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); UPDATE talent_private.m9_access_gate SET enabled=true;")
    denied(admin_call(), 'PT503')
    sql("""
    CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2','aal3');
    CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
    ALTER TABLE auth.sessions ADD COLUMN factor_id uuid, ADD COLUMN aal auth.aal_level;
    """)
    # A wrong status column type also fails closed, not merely missing columns.
    denied(admin_call(), 'PT503')
    sql(f"""
    ALTER TABLE auth.mfa_factors ALTER COLUMN status TYPE auth.factor_status USING status::auth.factor_status;
    UPDATE auth.sessions SET factor_id='{factor_a}',aal='aal2' WHERE id='{session}';
    INSERT INTO auth.mfa_factors VALUES ('{factor_b}','{admin}','verified'),('{foreign_factor}','{owner}','verified');
    """)
    sql(admin_call())
    denied(actor(admin, session, f"SELECT public.m9_access_list('{client}','{job}',0);", 'aal1'), 'PT403')
    sql(f"UPDATE auth.sessions SET aal='aal1' WHERE id='{session}';"); denied(admin_call(), 'PT403')
    sql(f"UPDATE auth.sessions SET aal='aal2',factor_id=NULL WHERE id='{session}';"); denied(admin_call(), 'PT403')
    sql(f"UPDATE auth.sessions SET factor_id='{foreign_factor}' WHERE id='{session}';"); denied(admin_call(), 'PT403')
    sql(f"UPDATE auth.sessions SET factor_id='{factor_a}' WHERE id='{session}'; UPDATE auth.mfa_factors SET status='unverified' WHERE id='{factor_a}';"); denied(admin_call(), 'PT403')
    sql(f"DELETE FROM auth.mfa_factors WHERE id='{factor_a}';"); denied(admin_call(), 'PT403')
    # Residual: synthetic old AAL2 claims regain access after same-session
    # re-elevation with B. This documents a limitation, not a guarantee.
    sql(f"UPDATE auth.sessions SET factor_id='{factor_b}' WHERE id='{session}';"); sql(admin_call())
    print('PASS: old synthetic AAL2 claims accepted after session re-elevation (known limitation)')

    grant, request = '30000000-0000-4000-8000-000000000010', '30000000-0000-4000-8000-000000000011'
    sql(actor(admin, session, f"SELECT public.m9_access_grant('{grant}','{request}','{owner}','{client}','{job}','recruiter',NULL);"))
    sql('UPDATE talent_private.m9_apply_review_gate SET enabled=true;')
    sql(actor(owner, '00000000-0000-4000-8000-000000000001', f"SELECT public.get_candidate_review('{client}','{job}','{application}',0);", 'aal1'))
    locked = actor(admin, session, f"BEGIN; DO $$ BEGIN PERFORM public.m9_access_list('{client}','{job}',0); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    serialized(locked, f"DELETE FROM auth.mfa_factors WHERE id='{factor_b}';"); denied(admin_call(), 'PT403')
    sql(f"INSERT INTO auth.mfa_factors VALUES ('{factor_b}','{admin}','verified');")
    serialized(locked, f"UPDATE auth.sessions SET aal='aal1',factor_id=NULL WHERE id='{session}';"); denied(admin_call(), 'PT403')
    sql(f"UPDATE auth.sessions SET aal='aal2',factor_id='{factor_b}' WHERE id='{session}';")

    # Opposite lock order: one participant must abort; neither can commit a
    # mixed state. Actual GoTrue factor-removal lock order still needs testing.
    remover = open_held(f"BEGIN; UPDATE auth.mfa_factors SET status='unverified' WHERE id='{factor_b}';")
    reader = open_held(f"BEGIN; DO $$ BEGIN PERFORM 1 FROM auth.sessions WHERE id='{session}' FOR SHARE; END $$;")
    reader.stdin.write(admin_call() + '\nCOMMIT;\n'); reader.stdin.close()
    remover.stdin.write(f"UPDATE auth.sessions SET aal='aal1',factor_id=NULL WHERE id='{session}'; COMMIT;\n"); remover.stdin.close()
    remover.wait(timeout=20); reader.wait(timeout=20)
    if (remover.returncode == 0) == (reader.returncode == 0): raise AssertionError('Expected one deadlock victim.')
    if remover.returncode == 0: denied(admin_call(), 'PT403')
    else: sql(admin_call())
    if sql("SELECT has_function_privilege('authenticated','talent_private.m9_lock_admin()','EXECUTE') OR has_function_privilege('service_role','talent_private.m9_lock_admin()','EXECUTE');").stdout.strip() != 'f':
        raise AssertionError('Private guard unexpectedly executable.')
    print('PASS: combined migrations, isolated session/factor guard, schema and concurrency')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
