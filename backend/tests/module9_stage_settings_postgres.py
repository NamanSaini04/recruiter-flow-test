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
name = 'codex-m9-stage-' + uuid4().hex[:12]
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
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL,owner_id uuid);
CREATE TABLE public.talent_applications(id uuid PRIMARY KEY,job_id uuid);
CREATE TABLE talent_private.interviews(id uuid PRIMARY KEY,status text,job_id uuid,client_id uuid,owner_id uuid,candidate_kind text,candidate_id uuid);
CREATE TABLE talent_private.manager_access(id uuid PRIMARY KEY,job_id uuid,client_id uuid,owner_id uuid);
CREATE TABLE talent_private.manager_feedback(invitation_id uuid,request_id uuid,candidate_kind text,candidate_id uuid);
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



weights_a = '{"cv":"30","questionnaire":"10","psychometric":"25","interview":"35"}'
weights_b = '{"cv":"40","questionnaire":"10","psychometric":"20","interview":"30"}'
weights_c = '{"cv":"20","questionnaire":"20","psychometric":"20","interview":"40"}'
job2 = '40000000-0000-4000-8000-000000000002'
job3 = '40000000-0000-4000-8000-000000000003'


def value(statement):
    import json
    return json.loads(sql(actor(admin_claim, statement)).stdout.strip())


def denied(statement, code, claims=admin_claim):
    result = sql('\\set VERBOSITY verbose\n' + actor(claims, statement), check=False)
    if result.returncode == 0 or code not in result.stderr:
        raise AssertionError('Expected fictional denial: ' + code + ', return=' + str(result.returncode) + ', error=' + result.stderr[:400])


def defaults(revision, rid, weights):
    return f"SELECT public.m9_stage_set_defaults({revision},'{rid}','{weights}'::jsonb);"


def set_job(job_id, revision, rid, weights):
    return f"SELECT public.m9_stage_set_job('{client}','{job_id}',{revision},'{rid}','{weights}'::jsonb);"


def get_job(job_id, revision='NULL'):
    return f"SELECT public.m9_stage_get_job('{client}','{job_id}',{revision});"


started = False
try:
    subprocess.run(docker + ['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'], env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip() != 'none':
        raise RuntimeError('Test container must be network disabled.')
    for _ in range(60):
        if subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0: break
        time.sleep(.5)
    else: raise RuntimeError('Disposable PostgreSQL did not become ready.')
    sql(setup)
    sql((ROOT/'supabase/migrations/20261224000800_module9_access_foundation.sql').read_text())
    sql((ROOT/'backend/tests/module9_access_checks.sql').read_text())
    sql((ROOT/'supabase/migrations/20261224000900_module9_notification_foundation.sql').read_text())
    sql((ROOT/'supabase/migrations/20261224001000_module9_stage_settings.sql').read_text())
    assert sql('SELECT enabled FROM talent_private.m9_notification_dev_gate;').stdout.strip() == 'f'
    sql(f"INSERT INTO public.talent_applications(id,job_id) VALUES('{uuid4()}','{job}');")
    assert sql('SELECT count(*) FROM talent_private.m9_mock_notification_intents;').stdout.strip() == '0'
    assert sql("SELECT has_table_privilege('authenticated','talent_private.m9_stage_job_versions','SELECT');").stdout.strip() == 'f'
    assert sql("SELECT has_function_privilege('anon','public.m9_stage_get_defaults(integer)','EXECUTE');").stdout.strip() == 'f'
    denied('SELECT public.m9_stage_get_defaults(NULL);','PT503')
    assert sql('SELECT count(*) FROM talent_private.m9_stage_job_head;').stdout.strip() == '0'
    sql('UPDATE talent_private.m9_stage_gate SET enabled=true;')
    denied('SELECT public.m9_stage_get_defaults(NULL);','PT403',subject_claim)
    denied('SELECT public.m9_stage_get_defaults(NULL);','PT403',admin_claim.replace('aal2','aal1'))
    assert value('SELECT public.m9_stage_get_defaults(NULL);')['weights']['cv'] == '30'
    assert value(get_job(job)) == {'configured':False,'snapshot':None}
    denied(f"SELECT public.m9_stage_get_job('50000000-0000-4000-8000-000000000002','{job}',NULL);",'PT404')
    for invalid in ['{"cv":30,"questionnaire":"10","psychometric":"25","interview":"35"}', '{"cv":"30e0","questionnaire":"10","psychometric":"25","interview":"35"}', '{"cv":"30.00000000000000000000000000001","questionnaire":"10","psychometric":"25","interview":"35"}']:
        denied(defaults(1,str(uuid4()),invalid),'PT422')
    no_op = str(uuid4())
    result = value(defaults(1,no_op,weights_a))
    assert not result['changed'] and not result['replayed'] and result['snapshot']['revision'] == 1
    assert value(defaults(1,str(uuid4()),weights_b))['snapshot']['revision'] == 2
    replay = value(defaults(1,no_op,weights_a))
    assert replay['replayed'] and not replay['changed'] and replay['snapshot']['revision'] == 1
    denied(defaults(1,no_op,weights_b),'PT409')
    denied(defaults(1,str(uuid4()),weights_a),'PT409')
    rid = str(uuid4())
    initial = value(set_job(job,0,rid,weights_a))
    assert initial['snapshot']['revision'] == 1 and initial['snapshot']['source_default_revision'] is None
    sql(f"INSERT INTO public.talent_roles(id,client_id) VALUES('{job3}','{client}');")
    assert value(get_job(job3))['snapshot']['source_default_revision'] == 2
    update_id = str(uuid4())
    assert value(set_job(job3,1,update_id,weights_c))['snapshot']['revision'] == 2
    assert value(get_job(job3,'1'))['snapshot']['weights']['cv'] == '40'
    sql(f"DELETE FROM public.talent_roles WHERE id='{job3}';")
    sql('UPDATE talent_private.m9_stage_gate SET enabled=false;')
    sql(f"INSERT INTO public.talent_roles(id,client_id) VALUES('{job3}','{client}');")
    sql('UPDATE talent_private.m9_stage_gate SET enabled=true;')
    assert value(get_job(job3))['configured'] is False
    denied(get_job(job3,'1'),'PT404')
    denied(set_job(job3,1,update_id,weights_c),'PT409')
    sql(f"DELETE FROM public.talent_roles WHERE id='{job3}';")
    sql(f"INSERT INTO public.talent_roles(id,client_id) VALUES('{job3}','{client}');")
    assert value(get_job(job3))['snapshot']['revision'] == 1
    denied(get_job(job3,'2'),'PT404')
    denied(set_job(job3,1,update_id,weights_c),'PT409')
    assert len(value(f"SELECT public.m9_stage_history('{client}','{job3}',0);")['events']) == 1
    # A privileged scope move must detach, including with both gates off.
    sql('UPDATE talent_private.m9_stage_gate SET enabled=false; UPDATE talent_private.m9_access_gate SET enabled=false;')
    sql(f"UPDATE public.talent_roles SET client_id='50000000-0000-4000-8000-000000000002' WHERE id='{job3}';")
    sql(f"UPDATE public.talent_roles SET client_id='{client}' WHERE id='{job3}';")
    sql('UPDATE talent_private.m9_access_gate SET enabled=true; UPDATE talent_private.m9_stage_gate SET enabled=true;')
    assert value(get_job(job3))['configured'] is False
    denied(get_job(job3,'1'),'PT404')
    denied(set_job(job3,1,update_id,weights_c),'PT409')
    assert value(set_job(job3,0,str(uuid4()),weights_a))['changed']

    # A job mutation locks the legacy job row; concurrent delete must wait,
    # then a recreated UUID cannot inherit the prior incarnation.
    hold_id = str(uuid4())
    statement = actor(admin_claim, f"BEGIN; DO $$ BEGIN PERFORM public.m9_stage_set_job('{client}','{job3}',1,'{hold_id}','{weights_b}'::jsonb); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    holding = held(statement)
    concurrent_delete = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    concurrent_delete.stdin.write(f"DELETE FROM public.talent_roles WHERE id='{job3}';"); concurrent_delete.stdin.close()
    time.sleep(.2)
    if concurrent_delete.poll() is not None: raise AssertionError('Delete did not serialize with job settings update.')
    holding.wait(timeout=15); concurrent_delete.wait(timeout=15)
    if holding.returncode or concurrent_delete.returncode: raise AssertionError('Concurrent deletion failed.')
    sql(f"INSERT INTO public.talent_roles(id,client_id) VALUES('{job3}','{client}');")
    assert value(get_job(job3))['snapshot']['revision'] == 1
    denied(get_job(job3,'2'),'PT404')
    denied(set_job(job3,1,hold_id,weights_b),'PT409')
    # A default update holds its row lock through commit; insertion must wait
    # and capture that exact committed default version.
    rid2 = str(uuid4())
    statement = actor(admin_claim, f"BEGIN; DO $$ BEGIN PERFORM public.m9_stage_set_defaults(2,'{rid2}','{weights_a}'::jsonb); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    holding = held(statement)
    job4 = '40000000-0000-4000-8000-000000000004'
    concurrent = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    concurrent.stdin.write(f"INSERT INTO public.talent_roles(id,client_id) VALUES('{job4}','{client}');"); concurrent.stdin.close()
    time.sleep(.2)
    if concurrent.poll() is not None: raise AssertionError('Job insert did not serialize with default update.')
    holding.wait(timeout=15); concurrent.wait(timeout=15)
    if holding.returncode or concurrent.returncode: raise AssertionError('Concurrent snapshot failed.')
    assert value(get_job(job4))['snapshot']['source_default_revision'] == 3
    print('PASS: fictional stage settings ACL, exact inputs, no-op replay, immutable snapshots, job incarnation and concurrency')
finally:
    if started: subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
