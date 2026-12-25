"""Fictional HUNT authorization against a network-disabled database.

This standalone integration check does not use the local verification runner,
real Supabase Auth/PostgREST, external services, or real candidate information.
Requires the locally cached postgres:16 image and the managed Docker socket.
"""
from pathlib import Path
import json
import os
import select
import subprocess
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-hunt-import-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'candidate_review_test', '-v', 'ON_ERROR_STOP=1']

owner = '00000000-0000-4000-8000-000000000002'
owner_session = '00000000-0000-4000-8000-000000000001'
other = '00000000-0000-4000-8000-000000000008'
other_session = '00000000-0000-4000-8000-000000000007'
admin = '30000000-0000-4000-8000-000000000001'
admin_session = '30000000-0000-4000-8000-000000000002'
client = '00000000-0000-4000-8000-000000000004'
job = '00000000-0000-4000-8000-000000000003'
application = '00000000-0000-4000-8000-000000000005'
assessment = '00000000-0000-4000-8000-000000000006'
grant = '30000000-0000-4000-8000-000000000003'
request = '30000000-0000-4000-8000-000000000004'


def sql(statement, check=True):
    return subprocess.run(psql, input=statement, text=True, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=check, timeout=30)


def actor(uid, sid, statement, aal='aal1'):
    return (f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; "
            f"SET ROLE authenticated; {statement}")


def denied(statement, code):
    result = sql(statement, check=False)
    if result.returncode == 0 or code not in result.stderr:
        raise AssertionError(f'Expected denial {code}; return code {result.returncode}.')


def held(statement):
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + '\n'); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill()
        raise AssertionError('Could not observe in-flight review transaction.')
    return proc


started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name, '--network', 'none',
                            '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16'], env=env,
                   stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name],
                               env=env, text=True).strip() != 'none':
        raise RuntimeError('Test container is not network-disabled.')
    for _ in range(60):
        if subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            created = subprocess.run(docker + ['exec', name, 'createdb', '-U', 'postgres', 'candidate_review_test'],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if created.returncode == 0:
                break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not start.')
    sql((ROOT / 'scripts/sql/candidate_review_test_setup.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261223000100_candidate_review.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261223000200_hunt_candidates.sql').read_text())
    sql(f"""
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
    CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2');
    CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
    ALTER TABLE auth.sessions ADD COLUMN aal auth.aal_level, ADD COLUMN factor_id uuid;
    CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status auth.factor_status NOT NULL);
    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$
     SELECT jsonb_build_object('role','authenticated','sub',current_setting('test.actor',true),
       'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
    INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','30000000-0000-4000-8000-000000000005');
    INSERT INTO auth.mfa_factors VALUES ('30000000-0000-4000-8000-000000000005','{admin}','verified');
    CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
    """)
    for filename in ('20261224000800_module9_access_foundation.sql',
                     '20261224001100_module9_apply_review_guard.sql',
                     '20261224001200_recruiter_account_status_guard.sql',
                     '20261224001300_module9_admin_session_mfa.sql',
                     '20261224001400_module9_hunt_guard.sql'):
        sql((ROOT / 'supabase/migrations' / filename).read_text())

    sql((ROOT / 'supabase/migrations/20261224002600_hunt_import.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261224003200_hunt_import_item_audit.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261224003300_hunt_import_recovery.sql').read_text())
    sql("DO $$ BEGIN IF EXISTS(SELECT 1 FROM talent_private.hunt_import_gate WHERE enabled) THEN RAISE EXCEPTION 'Import gate enabled'; END IF; END $$;")
    items = [{"source_url": f"https://www.linkedin.com/in/fictional-{i}/", "source_title": f"Fictional profile {i}"} for i in range(50)]
    payload = json.dumps(items, separators=(',', ':'))
    call = f"public.import_hunt_candidates('{client}','{job}','{request}',$payload${payload}$payload$::jsonb)"
    denied(actor(owner, owner_session, f'SELECT {call};'), 'Import unavailable')
    sql("UPDATE talent_private.hunt_import_gate SET enabled=true;")
    sql("UPDATE talent_private.m9_hunt_rpc_gate SET enabled=true;")
    denied(actor(owner, owner_session, f"SELECT public.list_hunt_import_history('{client}','{job}');"), 'Access foundation unavailable')
    sql("UPDATE talent_private.m9_hunt_rpc_gate SET enabled=false;")
    recovery_id = str(uuid4())
    recover_items = json.dumps([{"source_url":"https://www.linkedin.com/in/recovery-example/","source_title":"Fictional"}, {"source_url":"https://www.linkedin.com/in/recovery-failure/","source_title":"Fictional"}], separators=(',', ':'))
    start = f"public.start_hunt_recovery('{client}','{job}','{recovery_id}',$payload${recover_items}$payload$::jsonb)"
    recovery = json.loads(sql(actor(owner, owner_session, f'SELECT {start};')).stdout)
    assert [x['status'] for x in recovery['items']] == ['pending','pending']
    assert json.loads(sql(actor(owner, owner_session, f'SELECT {start};')).stdout) == recovery
    different = json.dumps([{"source_url":"https://www.linkedin.com/in/another/","source_title":"Fictional"}], separators=(',', ':'))
    denied(actor(owner,owner_session,f"SELECT public.start_hunt_recovery('{client}','{job}','{recovery_id}',$payload${different}$payload$::jsonb);"), 'Import request differs')
    denied(actor(other, other_session, f'SELECT {start};'), 'Requisition unavailable')
    denied(actor(other, other_session, f"SELECT public.list_hunt_recovery('{client}','{job}');"), 'Requisition unavailable')
    denied(f"SET ROLE anon; SELECT public.list_hunt_recovery('{client}','{job}');", 'permission denied')
    operation = str(uuid4())
    process = f"public.process_hunt_recovery_item('{client}','{job}','{recovery_id}',1,0,'{operation}')"
    sql(actor(owner,owner_session,f'BEGIN; SELECT {process}; ROLLBACK;'))
    again = json.loads(sql(actor(owner,owner_session,f"SELECT public.list_hunt_recovery('{client}','{job}');")).stdout)
    assert again['batches'][0]['items'][0]['status'] == 'pending'
    first_process = held(actor(owner,owner_session,f"BEGIN; DO $$BEGIN PERFORM {process}; END$$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    second_process = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second_process.stdin.write(actor(owner,owner_session,f'SELECT {process};')+'\n'); second_process.stdin.close()
    time.sleep(.5)
    if second_process.poll() is not None: raise AssertionError('Concurrent recovery replay was not serialized.')
    if first_process.wait(timeout=15) != 0 or second_process.wait(timeout=15) != 0: raise AssertionError('Concurrent recovery replay failed.')
    recovered = json.loads(second_process.stdout.read())
    assert recovered['items'][0]['status'] == 'successful' and recovered['items'][0]['attempt'] == 1
    denied(actor(owner,owner_session,f"SELECT public.process_hunt_recovery_item('{client}','{job}','{recovery_id}',1,1,'{operation}');"), 'Import operation differs')
    sql("CREATE FUNCTION public.test_recovery_failure() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN IF NEW.source_url='https://www.linkedin.com/in/recovery-failure/' THEN RAISE SQLSTATE 'PT422' USING MESSAGE='Fictional failure'; END IF; RETURN NEW; END$$; CREATE TRIGGER test_recovery_failure BEFORE INSERT ON public.talent_hunt_candidates FOR EACH ROW EXECUTE FUNCTION public.test_recovery_failure();")
    failed_op = str(uuid4())
    failed = json.loads(sql(actor(owner,owner_session,f"SELECT public.process_hunt_recovery_item('{client}','{job}','{recovery_id}',2,0,'{failed_op}');")).stdout)
    assert failed['items'][1]['status'] == 'failed' and failed['items'][1]['error_code'] == 'invalid_profile'
    sql("DROP TRIGGER test_recovery_failure ON public.talent_hunt_candidates; DROP FUNCTION public.test_recovery_failure();")
    retry = json.loads(sql(actor(owner,owner_session,f"SELECT public.process_hunt_recovery_item('{client}','{job}','{recovery_id}',2,1,'{uuid4()}');")).stdout)
    assert retry['items'][0]['status'] == 'successful' and retry['items'][1]['status'] == 'successful' and retry['items'][1]['attempt'] == 2
    assert sql(f"SELECT count(*) FROM talent_private.hunt_recovery_events WHERE job_id='{job}' AND request_id='{recovery_id}';").stdout.strip() == '3'
    denied(f"SET ROLE authenticated; SELECT * FROM talent_private.hunt_recovery_items;", 'permission denied')
    denied(actor(owner,owner_session,f"SELECT public.process_hunt_recovery_item('{client}','{job}','{recovery_id}',1,0,'{uuid4()}');"), 'Import item changed')
    denied(actor(other, other_session, f'SELECT {call};'), 'Requisition unavailable')
    denied(f"SET ROLE anon; SELECT {call};", 'permission denied')
    sql(actor(owner, owner_session, f"SELECT public.save_hunt_candidate('{client}','{job}','https://www.linkedin.com/in/fictional-0/','Fictional profile 0');"))
    first = json.loads(sql(actor(owner, owner_session, f'SELECT {call};')).stdout)
    details = json.loads(sql(actor(owner, owner_session, f"SELECT public.get_hunt_import_batch_items('{client}','{job}','{request}');")).stdout)
    assert details['available'] is True and len(details['items']) == 50
    assert sum(item['created'] for item in details['items']) == 49
    denied(actor(other, other_session, f"SELECT public.get_hunt_import_batch_items('{client}','{job}','{request}');"), 'Requisition unavailable')
    denied(f"SET ROLE anon; SELECT public.get_hunt_import_batch_items('{client}','{job}','{request}');", 'permission denied')
    legacy = str(uuid4())
    sql(f"INSERT INTO talent_private.hunt_import_batches(job_id,client_id,actor_id,request_id,payload_sha256,created_count,duplicate_count) VALUES ('{job}','{client}','{owner}','{legacy}','legacy',1,0);")
    old = json.loads(sql(actor(owner, owner_session, f"SELECT public.get_hunt_import_batch_items('{client}','{job}','{legacy}');")).stdout)
    assert old == {'available': False, 'items': []}
    assert first['created'] == 49 and first['duplicates'] == 1 and first['request_id'] == request
    assert json.loads(sql(actor(owner, owner_session, f'SELECT {call};')).stdout) == first
    assert sql(f"SELECT count(*) FROM public.talent_hunt_candidates WHERE job_id='{job}';").stdout.strip() == '52'
    changed = json.dumps(items[:-1], separators=(',', ':'))
    denied(actor(owner, owner_session, f"SELECT public.import_hunt_candidates('{client}','{job}','{request}',$payload${changed}$payload$::jsonb);"), 'Import request differs')
    bad = json.dumps([{"source_url": "https://www.linkedin.com/in/fictional-rollback/", "source_title": "Fictional"}, {"source_url": "https://invalid.example.test/", "source_title": "Fictional"}], separators=(',', ':'))
    denied(actor(owner, owner_session, f"SELECT public.import_hunt_candidates('{client}','{job}','{uuid4()}',$payload${bad}$payload$::jsonb);"), 'Invalid profile')
    assert sql(f"SELECT count(*) FROM public.talent_hunt_candidates WHERE source_url='https://www.linkedin.com/in/fictional-rollback/';").stdout.strip() == '0'
    unicode_request = str(uuid4())
    unicode_items = [{"source_url": f"https://www.linkedin.com/in/unicode-{i}/", "source_title": "😀" * 200} for i in range(50)]
    unicode_payload = json.dumps(unicode_items, ensure_ascii=False, separators=(',', ':'))
    unicode_call = f"public.import_hunt_candidates('{client}','{job}','{unicode_request}',$payload${unicode_payload}$payload$::jsonb)"
    unicode_result = json.loads(sql(actor(owner, owner_session, f'SELECT {unicode_call};')).stdout)
    assert unicode_result['created'] == 50 and unicode_result['duplicates'] == 0
    audit = json.loads(sql(actor(owner, owner_session, f"SELECT public.list_hunt_import_history('{client}','{job}');")).stdout)
    assert len(audit['events']) == 3 and set(audit['events'][0]) == {'request_id','actor_id','created_count','duplicate_count','created_at'}
    assert sql("SELECT count(*) FROM information_schema.columns WHERE table_schema='talent_private' AND table_name='hunt_import_batches' AND column_name='items';").stdout.strip() == '0'
    sql(f"DELETE FROM auth.sessions WHERE id='{owner_session}';")
    denied(actor(owner, owner_session, f"SELECT public.list_hunt_import_history('{client}','{job}');"), 'session')
    denied(actor(owner, owner_session, f"SELECT public.list_hunt_recovery('{client}','{job}');"), 'session')
    denied(actor(owner, owner_session, f'SELECT {process};'), 'session')
    denied(actor(owner, owner_session, f"SELECT public.get_hunt_import_batch_items('{client}','{job}','{request}');"), 'session')
    sql(f"INSERT INTO auth.sessions(id,user_id) VALUES ('{owner_session}','{owner}');")
    concurrent_request = str(uuid4())
    one = json.dumps([{"source_url":"https://www.linkedin.com/in/concurrent/","source_title":"Fictional profile"}], separators=(',', ':'))
    concurrent = f"public.import_hunt_candidates('{client}','{job}','{concurrent_request}',$payload${one}$payload$::jsonb)"
    first_tx = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {concurrent}; END$$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    second_tx = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second_tx.stdin.write(actor(owner, owner_session, f'SELECT {concurrent};') + '\n'); second_tx.stdin.close()
    time.sleep(.5)
    if second_tx.poll() is not None: raise AssertionError('Concurrent replay was not serialized.')
    if first_tx.wait(timeout=15) != 0 or second_tx.wait(timeout=15) != 0: raise AssertionError('Concurrent replay failed.')
    concurrent_result = json.loads(second_tx.stdout.read())
    assert concurrent_result['created'] == 1 and concurrent_result['duplicates'] == 0
    assert sql(f"SELECT count(*) FROM talent_private.hunt_import_batches WHERE job_id='{job}' AND request_id='{concurrent_request}';").stdout.strip() == '1'
    print('PASS: HUNT import default gate, isolation, 50 rows, deduplication, atomic rollback, audit, replay and concurrency')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
