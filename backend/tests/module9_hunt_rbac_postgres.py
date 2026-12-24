"""Fictional HUNT authorization against a network-disabled database.

This standalone integration check does not use the local verification runner,
real Supabase Auth/PostgREST, external services, or real candidate information.
Requires the locally cached postgres:16 image and the managed Docker socket.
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
name = 'codex-m9-hunt-' + uuid4().hex[:12]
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
    signatures = [
      'consume_hunt_search_quota(uuid,uuid)', 'list_hunt_candidates(uuid,uuid,integer)',
      'save_hunt_candidate(uuid,uuid,text,text)', 'get_hunt_history(uuid,uuid,uuid,integer)',
      'change_hunt_stage(uuid,uuid,uuid,text,text,text)',
      'link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean)']
    for signature in signatures:
        sql(f"""DO $$ BEGIN
          IF has_function_privilege('authenticated','talent_private.{signature}','EXECUTE')
           OR has_function_privilege('service_role','talent_private.{signature}','EXECUTE')
           OR has_function_privilege('anon','public.{signature}','EXECUTE')
           OR NOT has_function_privilege('authenticated','public.{signature}','EXECUTE') THEN
           RAISE EXCEPTION 'HUNT privilege mismatch'; END IF; END $$;""")
    sql("DO $$ BEGIN IF EXISTS(SELECT 1 FROM talent_private.m9_hunt_rpc_gate WHERE enabled) THEN RAISE EXCEPTION 'HUNT gate enabled'; END IF; END $$;")
    candidate = '30000000-0000-4000-8000-000000000011'
    sql(f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by) VALUES ('{candidate}','{job}','https://www.linkedin.com/in/fictional-hunt/','Fictional engineer','recruiter_submitted','{owner}');")
    expr = [
      f"public.consume_hunt_search_quota('{client}','{job}')",
      f"public.list_hunt_candidates('{client}','{job}',0)",
      f"public.save_hunt_candidate('{client}','{job}','https://www.linkedin.com/in/fictional-new/','Fictional engineer')",
      f"public.get_hunt_history('{client}','{job}','{candidate}',0)",
      f"public.change_hunt_stage('{client}','{job}','{candidate}','Hunted','Under Review','Fictional review')",
      f"public.link_hunt_application('{client}','{job}','{candidate}',NULL,0,'{application}','Fictional confirmation',true)"]
    # Independent HUNT gate off preserves all six original operations.
    sql(actor(owner, owner_session, 'BEGIN; ' + ' '.join(f'SELECT {x};' for x in expr) + ' ROLLBACK;'))
    sql('UPDATE talent_private.m9_apply_review_gate SET enabled=true;')
    sql(actor(owner, owner_session, f'SELECT {expr[1]};'))
    denied(actor(owner, owner_session, f"SELECT public.get_candidate_review('{client}','{job}','{application}',0);"), 'Access foundation unavailable')
    sql('UPDATE talent_private.m9_apply_review_gate SET enabled=false;')
    denied(actor(owner, owner_session, f"SELECT talent_private.list_hunt_candidates('{client}','{job}',0);"), 'permission denied')
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); UPDATE talent_private.m9_hunt_rpc_gate SET enabled=true;")
    denied(actor(owner, owner_session, f'SELECT {expr[1]};'), 'Access foundation unavailable')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    for value in expr:
        denied(actor(owner, owner_session, f'SELECT {value};'), 'HUNT unavailable')
    sql(actor(admin, admin_session,
      f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000009','30000000-0000-4000-8000-000000000010','{owner}','{client}','{job}','interviewer',NULL);", 'aal2'))
    denied(actor(owner, owner_session, f'SELECT {expr[1]};'), 'HUNT unavailable')
    sql(actor(admin, admin_session,
      f"SELECT public.m9_access_grant('{grant}','{request}','{owner}','{client}','{job}','recruiter',NULL);", 'aal2'))
    sql(actor(owner, owner_session, 'BEGIN; ' + ' '.join(f'SELECT {x};' for x in expr) + ' ROLLBACK;'))
    denied(actor(owner, owner_session, f"SELECT public.list_hunt_candidates('{other}','{job}',0);"), 'HUNT unavailable')
    sql(actor(admin, admin_session,
      f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000006','30000000-0000-4000-8000-000000000007','{other}','{client}','{job}','recruiter',NULL);", 'aal2'))
    denied(actor(other, other_session, f'SELECT {expr[1]};'), 'Requisition unavailable')
    sql(f"UPDATE auth.users SET banned_until=clock_timestamp()+interval '1 hour' WHERE id='{owner}';")
    denied(actor(owner, owner_session, f'SELECT {expr[1]};'), 'Recruiter session expired or invalid')
    sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{owner}'; UPDATE talent_private.m9_apply_review_gate SET enabled=true;")
    # With both gates enabled the shared job lock serializes HUNT and APPLY.
    first = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {expr[4]}; END$$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    apply_stage = f"public.change_candidate_stage('{client}','{job}','{application}','Applied','Screening','Fictional review')"
    second = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second.stdin.write(actor(owner, owner_session, f'SELECT {apply_stage};') + '\n'); second.stdin.close()
    time.sleep(.5)
    if second.poll() is not None: raise AssertionError('HUNT/APPLY operations were not serialized.')
    if first.wait(timeout=15) != 0 or second.wait(timeout=15) != 0:
        raise AssertionError('Concurrent HUNT/APPLY operations failed or deadlocked.')
    # Revocation waits for an in-flight guarded HUNT read, then denies all six.
    reader = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {expr[1]}; END$$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    revoke = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    revoke.stdin.write(actor(admin, admin_session,
      f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'30000000-0000-4000-8000-000000000008');", 'aal2') + '\n'); revoke.stdin.close()
    time.sleep(.5)
    if revoke.poll() is not None: raise AssertionError('Revocation did not wait for the HUNT read.')
    if reader.wait(timeout=15) != 0 or revoke.wait(timeout=15) != 0:
        raise AssertionError('Concurrent HUNT/revocation failed.')
    for value in expr:
        denied(actor(owner, owner_session, f'SELECT {value};'), 'HUNT unavailable')
    sql('UPDATE talent_private.m9_hunt_rpc_gate SET enabled=false;')
    sql(actor(owner, owner_session, f'SELECT {expr[1]};'))
    denied(actor(other, other_session, f'SELECT {expr[1]};'), 'Requisition unavailable')
    print('PASS: HUNT default-off role guard, direct RPCs, scoped ownership, revocation and cross-workflow concurrency')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
