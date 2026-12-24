"""Fictional APPLY review authorization against a network-disabled database.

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
name = 'codex-m9-review-' + uuid4().hex[:12]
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
    sql(f"""
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
    CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status text NOT NULL);
    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$
     SELECT jsonb_build_object('role','authenticated','sub',current_setting('test.actor',true),
       'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
    INSERT INTO auth.sessions(id,user_id) VALUES ('{admin_session}','{admin}');
    INSERT INTO auth.mfa_factors VALUES ('30000000-0000-4000-8000-000000000005','{admin}','verified');
    CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
    """)
    sql((ROOT / 'supabase/migrations/20261224000800_module9_access_foundation.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261224001100_module9_apply_review_guard.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261224001200_recruiter_account_status_guard.sql').read_text())
    sql("""
    DO $$ BEGIN
     IF EXISTS(SELECT 1 FROM talent_private.m9_apply_review_gate WHERE enabled) THEN RAISE EXCEPTION 'gate enabled'; END IF;
     IF has_function_privilege('authenticated','talent_private.get_candidate_review(uuid,uuid,uuid,integer)','EXECUTE')
      OR has_function_privilege('service_role','talent_private.change_candidate_stage(uuid,uuid,uuid,text,text,text)','EXECUTE')
      OR has_function_privilege('anon','talent_private.override_candidate_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text)','EXECUTE')
      OR has_function_privilege('anon','public.get_candidate_review(uuid,uuid,uuid,integer)','EXECUTE')
      OR NOT has_function_privilege('authenticated','public.get_candidate_review(uuid,uuid,uuid,integer)','EXECUTE')
      OR has_table_privilege('authenticated','talent_private.m9_apply_review_gate','UPDATE') THEN
       RAISE EXCEPTION 'privilege violation'; END IF;
    END $$;
    """)
    call = f"public.get_candidate_review('{client}','{job}','{application}',0)"
    change = f"public.change_candidate_stage('{client}','{job}','{application}','Applied','Screening','Fictional review')"
    score = f"public.override_candidate_score('{client}','{job}','{application}','{assessment}','Python',80,NULL,75,'Fictional review')"
    # Gate-off path preserves old owner behavior, including valid human changes.
    sql(actor(owner, owner_session, f"BEGIN; SELECT {call}; SELECT {change}; SELECT {score}; ROLLBACK;"))
    # A caller cannot bypass the guarded public entrypoint using the moved function.
    denied(actor(owner, owner_session, f"SELECT talent_private.get_candidate_review('{client}','{job}','{application}',0);"), 'permission denied')
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); UPDATE talent_private.m9_access_gate SET enabled=true; UPDATE talent_private.m9_apply_review_gate SET enabled=true;")
    for expression in (call, change, score):
        denied(actor(owner, owner_session, f'SELECT {expression};'), 'Candidate review unavailable')
    # A grant for a different role is not a recruiter assignment.
    interviewer_grant = '30000000-0000-4000-8000-000000000009'
    interviewer_req = '30000000-0000-4000-8000-000000000010'
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{interviewer_grant}','{interviewer_req}','{other}','{client}','{job}','interviewer',NULL);", 'aal2'))
    denied(actor(other, other_session, f'SELECT {call};'), 'Candidate review unavailable')
    # Even if granted this role, a different recruiter must satisfy legacy ownership.
    sql(actor(admin, admin_session,
        f"SELECT public.m9_access_grant('{grant}','{request}','{owner}','{client}','{job}','recruiter',NULL);", 'aal2'))
    sql(actor(owner, owner_session, f"BEGIN; SELECT {call}; SELECT {change}; SELECT {score}; COMMIT;"))
    sql(f"""DO $$ BEGIN IF (SELECT assessment_result->'competencies'->0->>'score'
        FROM public.talent_application_assessments WHERE id='{assessment}') <> '80'
        THEN RAISE EXCEPTION 'Original AI score changed'; END IF; END $$;""")
    sql(f"UPDATE auth.users SET banned_until=clock_timestamp()+interval '1 hour' WHERE id='{owner}';")
    denied(actor(owner, owner_session, f'SELECT {call};'), 'Recruiter session expired or invalid')
    sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{owner}';")
    sql('UPDATE talent_private.m9_access_gate SET enabled=false;')
    denied(actor(owner, owner_session, f'SELECT {call};'), 'Access foundation unavailable')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    denied(actor(owner, owner_session, f"SELECT public.get_candidate_review('{other}','{job}','{application}',0);"), 'Candidate review unavailable')
    other_grant = '30000000-0000-4000-8000-000000000006'
    other_req = '30000000-0000-4000-8000-000000000007'
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{other_grant}','{other_req}','{other}','{client}','{job}','recruiter',NULL);", 'aal2'))
    denied(actor(other, other_session, f'SELECT {call};'), 'Application unavailable')
    # Two different writes for the same job must serialize without a lock-upgrade deadlock.
    event_id = int(sql(f"SELECT id FROM public.talent_candidate_review_events WHERE action='score_override' AND application_id='{application}' ORDER BY id DESC LIMIT 1;").stdout.strip())
    next_stage = f"public.change_candidate_stage('{client}','{job}','{application}','Screening','Under Review','Fictional review')"
    next_score = f"public.override_candidate_score('{client}','{job}','{application}','{assessment}','Python',75,{event_id},72,'Fictional review')"
    first_writer = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {next_stage}; END$$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    second_writer = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    second_writer.stdin.write(actor(owner, owner_session, f'SELECT {next_score};') + '\n')
    second_writer.stdin.close()
    time.sleep(.5)
    if second_writer.poll() is not None: raise AssertionError('Concurrent writer was not serialized.')
    if first_writer.wait(timeout=15) != 0 or second_writer.wait(timeout=15) != 0:
        raise AssertionError('Concurrent writers failed or deadlocked.')
    # The same lock order applies to a reader followed by a writer.
    held_reader = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {call}; END$$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    after_read = f"public.change_candidate_stage('{client}','{job}','{application}','Under Review','Interview','Fictional review')"
    blocked_writer = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    blocked_writer.stdin.write(actor(owner, owner_session, f'SELECT {after_read};') + '\n')
    blocked_writer.stdin.close()
    time.sleep(.5)
    if blocked_writer.poll() is not None: raise AssertionError('Reader and writer were not serialized.')
    if held_reader.wait(timeout=15) != 0 or blocked_writer.wait(timeout=15) != 0:
        raise AssertionError('Reader/writer execution failed or deadlocked.')
    # In-flight read holds its grant; revocation waits and future reads fail.
    reader = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {call}; END$$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    revocation = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    revocation.stdin.write(actor(admin, admin_session,
      f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'30000000-0000-4000-8000-000000000008');", 'aal2') + '\n')
    revocation.stdin.close()
    time.sleep(.5)
    if revocation.poll() is not None: raise AssertionError('Revocation did not serialize with in-flight review.')
    if reader.wait(timeout=15) != 0 or revocation.wait(timeout=15) != 0:
        raise AssertionError('Concurrent review/revocation failed.')
    denied(actor(owner, owner_session, f'SELECT {call};'), 'Candidate review unavailable')
    # A failed legacy guard or a disabled gate never grants access to a second owner.
    sql('UPDATE talent_private.m9_apply_review_gate SET enabled=false;')
    sql(actor(owner, owner_session, f'SELECT {call};'))
    denied(actor(other, other_session, f'SELECT {call};'), 'Application unavailable')
    print('PASS: default-off APPLY review RBAC, owner isolation, direct RPC denial and concurrent revocation')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
