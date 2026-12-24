"""Fictional interviewer authorization against disposable PostgreSQL.

This standalone test is not the verification runner and does not use real
Supabase Auth/PostgREST, live data, or external providers. It requires a
cached postgres:16 image and the managed local Docker socket.
"""
from pathlib import Path
import json
import inspect
import os
import re
import select
import subprocess
import time
from uuid import uuid4


ROOT = Path(os.environ.get('MODULE9_TEST_REPO_ROOT', str(Path(__file__).resolve().parents[2])))
env = {key: value for key, value in os.environ.items() if key not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-m9-interviewer-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres',
                 '-d', 'bulk_assessment_test', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose']

owner = '00000000-0000-4000-8000-000000000002'
owner_session = '00000000-0000-4000-8000-000000000001'
client = '00000000-0000-4000-8000-000000000004'
job = '00000000-0000-4000-8000-000000000003'
applicant = '10000000-0000-4000-8000-000000000001'
interview = '10000000-0000-4000-8000-000000000002'
interview_other = '10000000-0000-4000-8000-000000000003'
question = '10000000-0000-4000-8000-000000000004'
hunt_candidate = '10000000-0000-4000-8000-000000000005'
hunt_interview = '10000000-0000-4000-8000-000000000006'
question_other = '10000000-0000-4000-8000-000000000007'
legacy_interview = '10000000-0000-4000-8000-000000000008'
legacy_update = '10000000-0000-4000-8000-000000000009'
admin = '20000000-0000-4000-8000-000000000001'
admin_session = '20000000-0000-4000-8000-000000000002'
admin_factor = '20000000-0000-4000-8000-000000000003'
interviewer = '20000000-0000-4000-8000-000000000004'
interviewer_session = '20000000-0000-4000-8000-000000000005'
other = '20000000-0000-4000-8000-000000000006'
other_session = '20000000-0000-4000-8000-000000000007'


def sql(statement, *, check=True):
    return subprocess.run(psql, input=statement, text=True, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=check, timeout=35)


def actor(uid, session, statement, aal='aal1'):
    return (f"SET test.actor='{uid}'; SET test.session='{session}'; "
            f"SET test.aal='{aal}'; SET ROLE authenticated; {statement}")


def denied(statement, code, label=None):
    result = sql(statement, check=False)
    if result.returncode == 0 or code not in result.stderr:
        function = re.search(r'public\.([a-z0-9_]+)\(', statement)
        state = re.search(r'ERROR:\s+([A-Z0-9]{5}):', result.stderr)
        callsite = inspect.currentframe().f_back.f_lineno
        raise AssertionError(f"Expected {code} denial for {label or (function.group(1) if function else 'statement')} at test line {callsite}; "
                             f"got {state.group(1) if state else 'no SQLSTATE'} (return code {result.returncode}).")


def result(statement):
    raw = sql(statement).stdout.strip()
    return json.loads(raw)


def literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def js(value):
    return literal(json.dumps(value, separators=(',', ':'), ensure_ascii=False)) + '::jsonb'


def held(statement):
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + '\n')
    proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill()
        raise AssertionError('Unable to observe held transaction.')
    return proc


def install_fixture():
    sql((ROOT / 'scripts/sql/bulk_assessment_test_setup.sql').read_text())
    framework = (ROOT / 'supabase/migrations/20261218000700_add_competency_framework.sql').read_text().split('\n\nALTER TABLE')[0]
    sql(framework.replace('CREATE FUNCTION public.valid_competency_framework(',
                          'CREATE OR REPLACE FUNCTION public.valid_competency_framework(', 1))
    controls = (ROOT / 'supabase/migrations/20261223000200_hunt_candidates.sql').read_text()
    start = controls.index('CREATE FUNCTION talent_private.hunt_has_forbidden_controls')
    end = controls.index('$function$;', start) + len('$function$;')
    sql(controls[start:end].replace('CREATE FUNCTION talent_private.hunt_has_forbidden_controls',
                                    'CREATE OR REPLACE FUNCTION talent_private.hunt_has_forbidden_controls', 1))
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
    INSERT INTO auth.users(id,email_confirmed_at) VALUES
     ('{owner}',now()), ('{interviewer}',now()), ('{other}',now()), ('{admin}',now());
    INSERT INTO auth.sessions(id,user_id) VALUES ('{interviewer_session}','{interviewer}'), ('{other_session}','{other}');
    INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','{admin_factor}');
    INSERT INTO auth.mfa_factors VALUES ('{admin_factor}','{admin}','verified');
    CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
    """)
    sql((ROOT / 'supabase/migrations/20261224001200_recruiter_account_status_guard.sql').read_text())
    review = (ROOT / 'supabase/migrations/20261223000100_candidate_review.sql').read_text()
    start = review.index('CREATE FUNCTION talent_private.lock_candidate_review_actor()')
    end = review.index('END $$;', start) + len('END $$;')
    sql(review[start:end] + '\nREVOKE ALL ON FUNCTION talent_private.lock_candidate_review_actor() FROM PUBLIC,anon,authenticated,service_role;')
    hunt = (ROOT / 'supabase/migrations/20261223000200_hunt_candidates.sql').read_text()
    start = hunt.index('CREATE FUNCTION talent_private.lock_hunt_job(')
    end = hunt.index('END $$;', start) + len('END $$;')
    sql(hunt[start:end].replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION', 1))
    sql((ROOT / 'supabase/migrations/20261224000500_interview_management.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261224000800_module9_access_foundation.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261224001300_module9_admin_session_mfa.sql').read_text())
    framework = {'competencies': [
        {'name': 'SQL', 'description': 'Fictional SQL competency', 'weight': 60},
        {'name': 'Systems', 'description': 'Fictional systems competency', 'weight': 40},
    ]}
    guide = [
        {'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
        {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'},
    ]
    sql(f"UPDATE public.talent_roles SET competency_framework={js(framework)} WHERE id='{job}'; "
        f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) "
        f"VALUES('{applicant}','{job}',1,'[]'); "
        "UPDATE talent_private.interview_dev_gate SET enabled=true;")
    # A pre-migration interview has no trustworthy source incarnation and is
    # deliberately ineligible for a new delegated assignment.
    create_legacy = (f"SELECT public.create_interview('{client}','{job}','{legacy_interview}','apply','{applicant}',"
                     f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
    sql(actor(owner, owner_session, create_legacy))
    sql((ROOT / 'supabase/migrations/20261224001500_module9_interviewer_assignments.sql').read_text())
    for item in (interview, interview_other, legacy_update):
        create = (f"SELECT public.create_interview('{client}','{job}','{item}','apply','{applicant}',"
                  f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
        sql(actor(owner, owner_session, create))
    # With both new gates still off, ordinary owner schedule/status updates
    # continue through the existing RPC and do not enable new functionality.
    updated = (f"SELECT public.update_interview('{client}','{job}','{legacy_update}',1,'{str(uuid4())}',"
               "'completed','2026-12-30T11:00:00Z',60,'Fictional interviewer','Fictional note','[]'::jsonb,'[]'::jsonb);")
    saved = result(actor(owner, owner_session, updated))
    assert saved['revision'] == 2 and saved['status'] == 'completed'
    assert sql('SELECT enabled FROM talent_private.m9_interviewer_dev_gate WHERE singleton;').stdout.strip() == 'f'
    assert sql('SELECT enabled FROM talent_private.m9_access_gate WHERE singleton;').stdout.strip() == 'f'
    assert sql(f"SELECT count(*) FROM talent_private.m9_interview_sources WHERE interview_id='{legacy_interview}';").stdout.strip() == '0'
    assert sql(f"SELECT count(*) FROM talent_private.m9_interview_sources WHERE interview_id='{legacy_update}' "
               f"AND candidate_kind='apply' AND apply_ref='{applicant}' AND cancelled_at IS NULL;").stdout.strip() == '1'
    denied(f"DELETE FROM talent_private.interviews WHERE id='{legacy_update}';", '23503')


def checks():
    migration = Path(os.environ.get('MODULE9_TEST_GUARD_SQL', str(ROOT / 'supabase/migrations/20261224001700_module9_interview_owner_guard.sql')))
    denied('BEGIN; ' + migration.read_text() + ' SELECT 1/0; COMMIT;', '22012')
    assert sql("SELECT to_regprocedure('public.get_interview(uuid,uuid,uuid)') IS NOT NULL AND to_regprocedure('talent_private.get_interview(uuid,uuid,uuid)') IS NULL;").stdout.strip() == 't'
    sql('BEGIN; ' + migration.read_text() + ' COMMIT;')
    signatures = [
        'create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb)',
        'update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb)',
        'list_interviews(uuid,uuid,text,uuid,integer)',
        'get_interview(uuid,uuid,uuid)',
        'get_interview_history(uuid,uuid,uuid,integer)',
    ]
    for signature in signatures:
        sql(f"""DO $$ BEGIN
        IF NOT has_function_privilege('authenticated','public.{signature}','EXECUTE')
          OR has_function_privilege('anon','public.{signature}','EXECUTE')
          OR has_function_privilege('service_role','public.{signature}','EXECUTE')
          OR has_function_privilege('authenticated','talent_private.{signature}','EXECUTE')
          OR has_function_privilege('anon','talent_private.{signature}','EXECUTE')
          OR has_function_privilege('service_role','talent_private.{signature}','EXECUTE') THEN
          RAISE EXCEPTION 'Interview ACL mismatch'; END IF; END $$;""")
    sql("""DO $$ BEGIN
     IF has_table_privilege('authenticated','talent_private.m9_owner_interview_gate','UPDATE')
       OR has_function_privilege('authenticated','talent_private.m9_owner_interview_activate()','EXECUTE')
       OR has_function_privilege('service_role','talent_private.m9_owner_interview_pause()','EXECUTE') THEN
       RAISE EXCEPTION 'Gate ACL mismatch'; END IF; END $$;""")
    guide = [{'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
             {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'}]
    fresh, request = str(uuid4()), str(uuid4())
    create = (f"SELECT public.create_interview('{client}','{job}','{fresh}','apply','{applicant}',"
              f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
    update = (f"SELECT public.update_interview('{client}','{job}','{fresh}',1,'{request}',"
              "'completed','2026-12-30T11:00:00Z',60,'Fictional interviewer','Fictional note','[]'::jsonb,'[]'::jsonb);")
    calls = [create, update, f"SELECT public.list_interviews('{client}','{job}','apply','{applicant}');",
             f"SELECT public.get_interview('{client}','{job}','{fresh}');",
             f"SELECT public.get_interview_history('{client}','{job}','{fresh}');"]
    # Before cutover all five retain the existing owner-only behavior.
    for call in calls:
        result(actor(owner, owner_session, call))
    denied(actor(other, other_session, calls[3]), 'PT404')
    # Start with no role grants. The new gate defaults off and is DBA-only.
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); UPDATE talent_private.m9_access_gate SET enabled=true; SELECT talent_private.m9_owner_interview_activate();")
    for call in calls:
        denied(actor(owner, owner_session, call), 'PT404')
    # Guard is closed when the foundational role gate is closed.
    sql("UPDATE talent_private.m9_access_gate SET enabled=false;")
    denied(actor(owner, owner_session, calls[3]), 'PT503')
    sql("UPDATE talent_private.m9_access_gate SET enabled=true;")
    grant = str(uuid4())
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{grant}','{str(uuid4())}','{owner}','{client}','{job}','recruiter',NULL);", 'aal2'))
    # Existing result and request replay semantics are preserved.
    for call in calls:
        result(actor(owner, owner_session, call))
    assert result(actor(owner, owner_session, calls[1]))['revision'] == 2
    # HUNT interview content still requires its separate closed development gate.
    denied(actor(owner, owner_session, f"SELECT public.list_interviews('{client}','{job}','hunt','{hunt_candidate}');"), 'PT503')
    # A separately granted recruiter still cannot cross the old owner boundary.
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{str(uuid4())}','{str(uuid4())}','{other}','{client}','{job}','recruiter',NULL);", 'aal2'))
    for call in calls:
        denied(actor(other, other_session, call), 'PT404')
    denied(actor(owner, owner_session, calls[3].replace(client, str(uuid4()))), 'PT404')
    denied(actor(owner, owner_session, calls[3].replace(job, str(uuid4()))), 'PT404')
    denied(actor(interviewer, interviewer_session, calls[3]), 'PT404')
    denied(actor(admin, admin_session, calls[3], 'aal1'), 'PT403')
    # Three-party order: job advisory holder, owner reader queued on the
    # advisory lock while holding gate shares, and gate closer. All finish.
    advisory = held(f"BEGIN; DO $$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended('{job}',734115)); END $$; SELECT 'locked'; SELECT pg_sleep(5); COMMIT;")
    waiter = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    waiter.stdin.write("SET application_name='m9_owner_guard_waiter'; " + actor(owner, owner_session, calls[3]) + '\n')
    waiter.stdin.close()
    for _ in range(30):
        waiting = sql("SELECT count(*) FROM pg_stat_activity WHERE application_name='m9_owner_guard_waiter' AND wait_event='advisory';").stdout.strip()
        if waiting == '1': break
        time.sleep(.1)
    else: raise AssertionError('Owner request did not reach the advisory lock')
    begin = time.monotonic()
    sql('UPDATE talent_private.interview_dev_gate SET enabled=false;')
    assert time.monotonic()-begin > .5, 'Gate closure did not wait for queued owner request'
    assert advisory.wait(timeout=10)==0, advisory.stderr.read()
    assert waiter.wait(timeout=10)==0, waiter.stderr.read()
    sql('UPDATE talent_private.interview_dev_gate SET enabled=true;')
    # Source row contention is retryable; callers must never block on a candidate move.
    locked_source = held(f"BEGIN; DO $$ BEGIN PERFORM 1 FROM public.talent_applications WHERE id='{applicant}' FOR UPDATE; END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    denied(actor(owner, owner_session, calls[3]), 'PT409')
    assert locked_source.wait(timeout=10)==0, locked_source.stderr.read()
    # Each gate closure waits for the held authorized operation to finish.
    for gate, closing in (('interview', 'UPDATE talent_private.interview_dev_gate SET enabled=false;'),
                          ('role', 'UPDATE talent_private.m9_access_gate SET enabled=false;'),
                          ('owner', 'SELECT talent_private.m9_owner_interview_pause();')):
        running = held('BEGIN; ' + actor(owner, owner_session, 'DO $$ BEGIN PERFORM ' + calls[3][7:-1] + '; END $$;') + " SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
        start = time.monotonic()
        sql(closing)
        assert time.monotonic()-start > 1.0, f'{gate} closure did not wait for read'
        assert running.wait(timeout=10)==0, running.stderr.read()
        denied(actor(owner, owner_session, calls[3]), 'PT503')
        if gate == 'interview': sql('UPDATE talent_private.interview_dev_gate SET enabled=true;')
        elif gate == 'role': sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
        else: sql('SELECT talent_private.m9_owner_interview_activate();')
    # Concurrent update replay is serialized and returns the original version.
    replay_request = str(uuid4())
    replay = (f"SELECT public.update_interview('{client}','{job}','{fresh}',2,'{replay_request}',"
              "'completed','2026-12-30T11:00:00Z',60,'Fictional interviewer','Fictional revision','[]'::jsonb,'[]'::jsonb);")
    running = held('BEGIN; ' + actor(owner, owner_session, 'DO $$ BEGIN PERFORM ' + replay[7:-1] + '; END $$;') + " SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    start = time.monotonic()
    assert result(actor(owner, owner_session, replay))['revision'] == 3
    assert time.monotonic()-start > 1.0, 'concurrent replay did not serialize'
    assert running.wait(timeout=10)==0, running.stderr.read()
    # Assigned interviewer submission and owner cancellation serialize on the
    # original interview/assignment ordering; cancellation removes future access.
    cancel_id, assigned_id, interview_grant = str(uuid4()), str(uuid4()), str(uuid4())
    cancel_create = (f"SELECT public.create_interview('{client}','{job}','{cancel_id}','apply','{applicant}',"
                     f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
    result(actor(owner, owner_session, cancel_create))
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{interview_grant}','{str(uuid4())}','{interviewer}','{client}','{job}','interviewer',NULL);", 'aal2'))
    sql('UPDATE talent_private.m9_interviewer_dev_gate SET enabled=true;')
    result(actor(owner, owner_session, f"SELECT public.m9_interview_assign('{assigned_id}','{str(uuid4())}','{client}','{job}','{cancel_id}','{interview_grant}','apply');"))
    evaluations = [{'competency_name': 'SQL', 'rating': 4, 'evidence': 'Fictional evidence.', 'note': 'Fictional note.'}]
    submission = f"public.m9_interviewer_submit('{assigned_id}','{str(uuid4())}',0,'apply',{js(evaluations)})"
    running = held('BEGIN; ' + actor(interviewer, interviewer_session, 'DO $$ BEGIN PERFORM ' + submission + '; END $$;') + " SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    cancel = (f"SELECT public.update_interview('{client}','{job}','{cancel_id}',1,'{str(uuid4())}',"
              "'cancelled','2026-12-30T10:00:00Z',60,'Fictional interviewer','Fictional cancellation','[]'::jsonb,'[]'::jsonb);")
    begin=time.monotonic()
    assert result(actor(owner, owner_session, cancel))['status']=='cancelled'
    assert time.monotonic()-begin>1.0, 'Cancellation did not wait for score submission'
    assert running.wait(timeout=10)==0, running.stderr.read()
    denied(actor(interviewer, interviewer_session, f"SELECT public.m9_interviewer_get('{assigned_id}','apply');"), 'PT404')
    # Disabled, banned and soft-deleted accounts are rejected.
    sql(f"UPDATE auth.users SET banned_until=now()+interval '1 day' WHERE id='{owner}';")
    denied(actor(owner, owner_session, calls[3]), 'PT401')
    sql(f"UPDATE auth.users SET banned_until=NULL,deleted_at=now() WHERE id='{owner}';")
    denied(actor(owner, owner_session, calls[3]), 'PT401')
    sql(f"UPDATE auth.users SET deleted_at=NULL WHERE id='{owner}';")
    sql(f"DELETE FROM auth.sessions WHERE id='{owner_session}';")
    denied(actor(owner, owner_session, calls[3]), 'PT401')
    sql(f"INSERT INTO auth.sessions(id,user_id) VALUES('{owner_session}','{owner}');")
    # An active check holds the grant through commit: revocation waits, then denies.
    proc = held('BEGIN; ' + actor(owner, owner_session, 'DO $$ BEGIN PERFORM ' + calls[3][7:-1] + '; END $$;') + " SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    rev = actor(admin, admin_session, f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'{str(uuid4())}');", 'aal2')
    begin = time.monotonic()
    result(rev)
    assert time.monotonic()-begin > 1.0, 'revocation did not wait for active owner read'
    assert proc.wait(timeout=10)==0, proc.stderr.read()
    for call in calls:
        denied(actor(owner, owner_session, call), 'PT404')
    # A different role for the same owner/job does not replace a recruiter grant.
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{str(uuid4())}','{str(uuid4())}','{owner}','{client}','{job}','interviewer',NULL);", 'aal2'))
    for call in calls: denied(actor(owner, owner_session, call), 'PT404')
    # Sticky cutover cannot fall back when paused or when base role gate closes.
    sql('SELECT talent_private.m9_owner_interview_pause();')
    denied(actor(owner, owner_session, calls[3]), 'PT503')
    denied('UPDATE talent_private.m9_owner_interview_gate SET activated=false;', 'P0001')
    denied('DELETE FROM talent_private.m9_owner_interview_gate;', 'P0001')
    denied('TRUNCATE talent_private.m9_owner_interview_gate;', 'P0001')
    sql('SELECT talent_private.m9_owner_interview_activate();')
    denied(actor(owner, owner_session, calls[3]), 'PT404')
    print('PASS: sticky default-off guard, five RPCs, ACL, tenant/role isolation and revocation race')

started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name,
                              '--network', 'none', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
                              'postgres:16'], env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name],
                               env=env, text=True).strip() != 'none':
        raise RuntimeError('Disposable test database must have networking disabled.')
    for _ in range(60):
        ready = subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ready.returncode == 0:
            created = subprocess.run(docker + ['exec', name, 'createdb', '-U', 'postgres', 'bulk_assessment_test'],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if created.returncode == 0:
                break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not become ready.')
    install_fixture()
    checks()
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
