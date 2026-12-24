"""Synthetic Module 9 authorization tests; not the local verification runner.

Uses a cached postgres:16 image in a new network-disabled disposable container.
This is not the full Supabase migration chain, Auth, MFA or PostgREST.
"""
from pathlib import Path
import os
import select
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
env = {k: v for k, v in os.environ.items() if k not in
       ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-m9-access-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1']

setup = r"""
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA auth; CREATE SCHEMA talent_private;
GRANT USAGE ON SCHEMA public,auth,talent_private TO authenticated;
CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
CREATE TABLE auth.sessions(id uuid PRIMARY KEY,user_id uuid NOT NULL,not_after timestamptz);
CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status text NOT NULL);
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT coalesce(nullif(current_setting('test.claims',true),''),'{}')::jsonb $$;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT (auth.jwt()->>'sub')::uuid $$;
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL);
CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,snapshot jsonb,PRIMARY KEY(job_id,version));
CREATE FUNCTION talent_private.lock_candidate_review_actor() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; sid uuid;
BEGIN
 IF auth.jwt()->>'role' IS DISTINCT FROM 'authenticated' THEN RAISE SQLSTATE 'PT401'; END IF;
 actor:=auth.uid(); sid:=(auth.jwt()->>'session_id')::uuid;
 PERFORM 1 FROM auth.sessions WHERE id=sid AND user_id=actor AND (not_after IS NULL OR not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_candidate_review_actor() FROM PUBLIC,anon,authenticated,service_role;
"""

admin_claim = '{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000001","aal":"aal2"}'
subject_claim = '{"sub":"10000000-0000-4000-8000-000000000003","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000003","aal":"aal1"}'
client = '50000000-0000-4000-8000-000000000001'
job = '40000000-0000-4000-8000-000000000001'
subject = '10000000-0000-4000-8000-000000000003'


def sql(text, *, check=True):
    return subprocess.run(psql, input=text, text=True, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=check, timeout=30)


def actor(claims, statement):
    return f"SET test.claims='{claims}'; SET ROLE authenticated; {statement}"


def grant(gid, rid, role='recruiter'):
    return (f"SELECT public.m9_access_grant('{gid}','{rid}','{subject}','{client}',"
            f"'{job}','{role}',NULL);")


def held(statement):
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + '\n'); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill(); raise AssertionError('Could not observe held transaction.')
    return proc


started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name, '--network', 'none',
                            '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16'], env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    network = subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name], env=env, text=True).strip()
    if network != 'none': raise RuntimeError('Test container must be network disabled.')
    for _ in range(60):
        if subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0: break
        time.sleep(.5)
    else: raise RuntimeError('Disposable PostgreSQL did not become ready.')
    sql(setup)
    sql((ROOT / 'supabase/migrations/20261224000800_module9_access_foundation.sql').read_text())
    sql((ROOT / 'backend/tests/module9_access_checks.sql').read_text())

    # Concurrent exact replay commits once; two different request IDs for the
    # same active scope cannot create duplicate effective grants.
    gid = '61000000-0000-4000-8000-000000000001'; rid = '71000000-0000-4000-8000-000000000001'
    processes = [subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    for proc in processes:
        proc.stdin.write(actor(admin_claim, grant(gid, rid))); proc.stdin.close()
    for proc in processes:
        proc.wait(timeout=30)
        if proc.returncode: raise AssertionError('Exact concurrent replay did not succeed.')
    count = sql(f"SELECT count(*) FROM talent_private.m9_access_events WHERE grant_id='{gid}' AND action='grant';").stdout.strip()
    if count != '1': raise AssertionError('Concurrent replay duplicated audit.')
    other = sql(actor(admin_claim, grant('61000000-0000-4000-8000-000000000002','71000000-0000-4000-8000-000000000002')), check=False)
    if other.returncode == 0: raise AssertionError('Duplicate active scope accepted.')
    competing = [subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    for index, proc in enumerate(competing, start=3):
        proc.stdin.write(actor(admin_claim, grant(f'61000000-0000-4000-8000-{index:012}', f'71000000-0000-4000-8000-{index:012}', 'interviewer')))
        proc.stdin.close()
    for proc in competing: proc.wait(timeout=30)
    if sum(proc.returncode == 0 for proc in competing) != 1:
        raise AssertionError('Competing assignments were not serialized.')
    count = sql(f"SELECT count(*) FROM talent_private.m9_grants WHERE subject_id='{subject}' AND job_id='{job}' AND role_name='interviewer' AND state='active';").stdout.strip()
    if count != '1': raise AssertionError('Competing assignments created duplicate active scopes.')

    # Access check takes a row share lock; a concurrent revoke must wait for
    # that transaction, then future checks deny the revoked assignment.
    held_access = held(actor(subject_claim, f"BEGIN; DO $$ BEGIN PERFORM public.m9_access_check('{client}','{job}','recruiter',NULL); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    revoke = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    revoke.stdin.write(actor(admin_claim, f"SELECT public.m9_access_revoke('{gid}','{client}','{job}',1,'81000000-0000-4000-8000-000000000001');")); revoke.stdin.close()
    time.sleep(.2)
    if revoke.poll() is not None: raise AssertionError('Revoke did not serialize with access.')
    held_access.wait(timeout=15); revoke.wait(timeout=15)
    if held_access.returncode or revoke.returncode: raise AssertionError('Concurrent revoke failed.')
    if sql(actor(subject_claim, f"SELECT public.m9_access_check('{client}','{job}','recruiter',NULL);")).stdout.strip() != 'f':
        raise AssertionError('Revoked scope remained active.')

    # Client reassignment serializes with a check and remains detached after
    # reassignment back to the original client.
    held_scope = held(actor(subject_claim, f"BEGIN; DO $$ BEGIN PERFORM public.m9_access_check('{client}','{job}','interviewer',NULL); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    move = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    move.stdin.write(f"UPDATE public.talent_roles SET client_id='50000000-0000-4000-8000-000000000002' WHERE id='{job}';"); move.stdin.close()
    time.sleep(.2)
    if move.poll() is not None: raise AssertionError('Client reassignment did not serialize with access.')
    held_scope.wait(timeout=15); move.wait(timeout=15)
    if held_scope.returncode or move.returncode: raise AssertionError('Concurrent client reassignment failed.')
    sql(f"UPDATE public.talent_roles SET client_id='{client}' WHERE id='{job}';")
    if sql(actor(subject_claim, f"SELECT public.m9_access_check('{client}','{job}','interviewer',NULL);")).stdout.strip() != 'f':
        raise AssertionError('Reassigned job revived old scope.')
    sql(actor(admin_claim, grant('61000000-0000-4000-8000-000000000005','71000000-0000-4000-8000-000000000005', 'interviewer')))

    # Deleting a job must wait for an in-flight access check. Recreating the
    # same UUID must not revive the old assignment to the deleted incarnation.
    held_job = held(actor(subject_claim, f"BEGIN; DO $$ BEGIN PERFORM public.m9_access_check('{client}','{job}','interviewer',NULL); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    deletion = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deletion.stdin.write(f"DELETE FROM public.talent_roles WHERE id='{job}';"); deletion.stdin.close()
    time.sleep(.2)
    if deletion.poll() is not None: raise AssertionError('Job deletion did not serialize with access.')
    held_job.wait(timeout=15); deletion.wait(timeout=15)
    if held_job.returncode or deletion.returncode: raise AssertionError('Concurrent job deletion failed.')
    sql(f"INSERT INTO public.talent_roles(id,client_id) VALUES ('{job}','{client}');")
    if sql(actor(subject_claim, f"SELECT public.m9_access_check('{client}','{job}','interviewer',NULL);")).stdout.strip() != 'f':
        raise AssertionError('Recreated job revived deleted scope.')

    # MFA factor changes serialize with an in-flight Admin operation.
    held_admin = held(actor(admin_claim, f"BEGIN; DO $$ BEGIN PERFORM public.m9_access_list('{client}','{job}',0); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    factor = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    factor.stdin.write("UPDATE auth.mfa_factors SET status='unverified' WHERE user_id='10000000-0000-4000-8000-000000000001';"); factor.stdin.close()
    time.sleep(.2)
    if factor.poll() is not None: raise AssertionError('Factor update did not serialize with Admin use.')
    held_admin.wait(timeout=15); factor.wait(timeout=15)
    if held_admin.returncode or factor.returncode: raise AssertionError('Concurrent factor update failed.')
    if sql(actor(admin_claim, f"SELECT public.m9_access_list('{client}','{job}',0);"), check=False).returncode == 0:
        raise AssertionError('Unverified MFA factor accepted.')
    print('PASS: fictional role foundation, AAL2, tenant/version scope, audit and concurrent revoke/reassign/delete/MFA checks')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
