"""Synthetic shortlist-owner guard checks in disposable, network-disabled PostgreSQL.

This independent harness does not use a Supabase project, real candidate
information, provider calls, network-enabled containers or the local runner.
MODULE9_TEST_REPO and MODULE9_TEST_MIGRATION permit testing a staged migration.
"""
from pathlib import Path
import json
import os
import re
import select
import subprocess
import time
from uuid import uuid4

TEST_PATH = Path(__file__).resolve()
ROOT = Path(os.environ.get('MODULE9_TEST_REPO', TEST_PATH.parents[2])).resolve()
MIGRATION = Path(os.environ.get('MODULE9_TEST_MIGRATION', ROOT / 'supabase/migrations/20261224001900_module9_shortlist_owner_guard.sql')).resolve()
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-shortlist-owner-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres',
                 '-d', 'assessment_generation_test', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose']
owner = '00000000-0000-4000-8000-000000000002'
owner_session = '00000000-0000-4000-8000-000000000001'
client = '00000000-0000-4000-8000-000000000004'
job = '00000000-0000-4000-8000-000000000003'
applicant = '00000000-0000-4000-8000-000000000005'
other = '00000000-0000-4000-8000-000000000008'
other_session = '00000000-0000-4000-8000-000000000007'
admin = '71000000-0000-4000-8000-000000000001'
admin_session = '71000000-0000-4000-8000-000000000002'
admin_factor = '71000000-0000-4000-8000-000000000003'


def sql(statement, *, check=True):
    response = subprocess.run(psql, input=statement, text=True, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90)
    if check and response.returncode:
        raise RuntimeError('Synthetic SQL failed: ' + response.stderr[-3500:])
    return response


def actor(uid, sid, statement, aal='aal1'):
    return f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; SET ROLE authenticated; {statement}"


def result(statement):
    return json.loads(sql(statement).stdout.strip())


def denied(statement, code, label):
    response = sql(statement, check=False)
    if response.returncode == 0 or code not in response.stderr:
        state = re.search(r'ERROR:\s+([A-Z0-9]{5}):', response.stderr)
        raise AssertionError(f"Expected {code} denial for {label}; got {state.group(1) if state else 'no SQLSTATE'}.")


def held(statement):
    process = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    process.stdin.write(statement + '\n'); process.stdin.close()
    ready, _, _ = select.select([process.stdout], [], [], 20)
    if not ready or process.stdout.readline().strip() != 'locked':
        process.kill()
        raise AssertionError('Could not observe an in-flight fictional transaction.')
    return process


def assert_blocked_then_finish(first, second, label):
    time.sleep(.5)
    assert second.poll() is None, label + ' did not serialize'
    assert first.wait(timeout=12)==0, label + ' first transaction failed'
    assert second.wait(timeout=12)==0, second.stderr.read()


def bootstrap():
    migrations = ROOT / 'supabase/migrations'
    setup = (ROOT / 'scripts/sql/apply_assessment_generation_test_setup.sql').read_text()
    setup = '\n'.join(line for line in setup.splitlines()
                      if 'CREATE TABLE talent_private.assessment_generation_quota' not in line
                      and 'REVOKE ALL ON talent_private.assessment_generation_quota' not in line)
    hunt = (ROOT / 'scripts/sql/hunt_assessment_test_setup.sql').read_text().replace('candidate_review_test', 'assessment_generation_test')
    extra = """
    CREATE TABLE talent_private.bulk_assessment_dev_gate(singleton boolean PRIMARY KEY,provenance_ready boolean NOT NULL DEFAULT false);
    INSERT INTO talent_private.bulk_assessment_dev_gate(singleton) VALUES(true);
    ALTER TABLE public.talent_applications ADD COLUMN candidate_name text NOT NULL DEFAULT 'Fictional Candidate';
    """
    before = ['20261222000300_add_application_assessments.sql', '20261222000200_get_application_assessment_context.sql',
              '20261222000500_save_application_assessment.sql', '20261223000100_candidate_review.sql', '20261223000200_hunt_candidates.sql']
    after = ['20261223000300_hunt_assessments.sql', '20261223000400_recruiter_apply_assessments.sql',
             '20261224000100_shortlist_management.sql', '20261224000300_shortlist_assessment_provenance.sql',
             '20261224000400_psychometric_assessments.sql', '20261224000500_interview_management.sql',
             '20261224000600_shortlist_capture.sql']
    read = lambda paths: '\n'.join((migrations / path).read_text() for path in paths)
    framework = (migrations / '20261218000700_add_competency_framework.sql').read_text().split('\n\nALTER TABLE')[0]
    schema = '\n'.join([setup, extra, read(before), hunt, 'DROP FUNCTION public.valid_competency_framework(jsonb);', framework, read(after)])
    schema += '\nCREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);\n'
    schema += (migrations / '20261224000700_manager_workspace.sql').read_text()
    sql(schema)
    sql("""
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2');
    CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
    ALTER TABLE auth.sessions ADD COLUMN aal auth.aal_level, ADD COLUMN factor_id uuid;
    CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status auth.factor_status NOT NULL);
    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$
     SELECT jsonb_build_object('role','authenticated','sub',current_setting('test.actor',true),
       'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
    """)
    for filename in ('20261224000800_module9_access_foundation.sql',
                     '20261224001100_module9_apply_review_guard.sql',
                     '20261224001200_recruiter_account_status_guard.sql',
                     '20261224001300_module9_admin_session_mfa.sql',
                     '20261224001400_module9_hunt_guard.sql',
                     '20261224001500_module9_interviewer_assignments.sql',
                     '20261224001600_module9_manager_binding.sql',
                     '20261224001700_module9_interview_owner_guard.sql',
                     '20261224001800_module9_review_hunt_cutover.sql'):
        sql((migrations / filename).read_text())
    sql(MIGRATION.read_text())
    sql(f"""
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
    INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','{admin_factor}');
    INSERT INTO auth.mfa_factors VALUES ('{admin_factor}','{admin}','verified');
    SELECT talent_private.m9_bootstrap_admin('{admin}');
    """)
    # Original fictional shortlist-capture suite runs after migration with the
    # new owner guard unactivated, verifying default-off compatibility.
    sql((ROOT / 'backend/tests/shortlist_capture_postgres_checks.sql').read_text())


def checks():
    uid = lambda: str(uuid4())
    request1 = '30000000-0000-4000-8000-000000000001'
    request2 = '30000000-0000-4000-8000-000000000002'
    request_old = uid()
    revision = result(f"SELECT to_jsonb(revision) FROM talent_private.shortlist_drafts WHERE client_id='{client}' AND job_id='{job}';")
    # Establish an old reviewed attestation before activation. It must never
    # authorize a new enhanced release after the signed-role cutover.
    sql(f"""SET ROLE service_role; DO $$ DECLARE r jsonb; BEGIN
     r:=public.shortlist_capture_preflight('{client}','{job}','{owner}','{owner_session}',{revision});
     PERFORM public.shortlist_attest_capture('{client}','{job}','{owner}','{owner_session}','{request_old}',{revision},r->'fingerprint');
    END $$;""")
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.shortlist_capture_attestations WHERE request_id='{request_old}';")==1
    before = result(actor(owner,owner_session,f"SELECT public.get_shortlist_release('{client}','{job}',1);"))
    assert before['version']==1
    sql("""DO $$ BEGIN
     IF (SELECT enabled OR activated FROM talent_private.m9_owner_shortlist_gate) THEN RAISE EXCEPTION 'default gate enabled'; END IF;
    END $$;""")
    signatures = [
      'get_shortlist_draft(uuid,uuid)', 'save_shortlist_draft(uuid,uuid,bigint,text,jsonb)',
      'release_shortlist(uuid,uuid,bigint,uuid)', 'reconcile_shortlist_release(uuid,uuid,bigint,uuid)',
      'list_shortlist_releases(uuid,uuid,integer)', 'get_shortlist_release(uuid,uuid,integer)',
      'get_shortlist_history(uuid,uuid,integer)', 'get_shortlist_request_result(uuid,uuid,bigint,uuid)',
      'shortlist_capture_capabilities(uuid,uuid)']
    for signature in signatures:
        for role in ('anon','service_role'):
            assert result(f"SELECT to_jsonb(has_function_privilege('{role}','public.{signature}','EXECUTE'));") is False
        assert result(f"SELECT to_jsonb(has_function_privilege('authenticated','public.{signature}','EXECUTE'));") is True
        for role in ('anon','authenticated','service_role'):
            assert result(f"SELECT to_jsonb(has_function_privilege('{role}','talent_private.{signature}','EXECUTE'));") is False
    for signature in ('shortlist_capture_preflight(uuid,uuid,uuid,uuid,bigint)',
                      'shortlist_attest_capture(uuid,uuid,uuid,uuid,uuid,bigint,jsonb)'):
        for role in ('anon','authenticated'):
            assert result(f"SELECT to_jsonb(has_function_privilege('{role}','public.{signature}','EXECUTE'));") is False
        assert result(f"SELECT to_jsonb(has_function_privilege('service_role','public.{signature}','EXECUTE'));") is True
        for role in ('anon','authenticated','service_role'):
            assert result(f"SELECT to_jsonb(has_function_privilege('{role}','talent_private.{signature}','EXECUTE'));") is False
    for signature in ('shortlist_release_legacy_internal(uuid,uuid,bigint,uuid)',
                      'shortlist_reconcile_legacy_internal(uuid,uuid,bigint,uuid)',
                      'shortlist_get_legacy_internal(uuid,uuid,integer)'):
        for role in ('anon','authenticated','service_role'):
            assert result(f"SELECT to_jsonb(has_function_privilege('{role}','public.{signature}','EXECUTE'));") is False
    for signature in ('shortlist_capture_assessment(text,uuid,uuid)',
                      'shortlist_capture_data(uuid,uuid,uuid,jsonb,boolean)',
                      'shortlist_service_actor(uuid,uuid,uuid,uuid)',
                      'lock_shortlist_capture_gates()', 'require_shortlist_capture_snapshot(jsonb)'):
        for role in ('anon','authenticated','service_role'):
            assert result(f"SELECT to_jsonb(has_function_privilege('{role}','talent_private.{signature}','EXECUTE'));") is False
    for role in ('anon','authenticated','service_role'):
        for privilege in ('SELECT','INSERT','UPDATE','DELETE'):
            assert result(f"SELECT to_jsonb(has_table_privilege('{role}','talent_private.shortlist_capture_attestations','{privilege}'));") is False
    for role in ('anon','authenticated','service_role'):
        denied(f'SET ROLE {role}; SELECT talent_private.m9_owner_shortlist_activate();','42501','unprivileged activation')
        denied(f'SET ROLE {role}; SELECT * FROM talent_private.m9_owner_shortlist_gate;','42501','private gate')
    denied('UPDATE talent_private.m9_owner_shortlist_gate SET enabled=true;','23514','unlatched enable')
    denied('DELETE FROM talent_private.m9_owner_shortlist_gate;','P0001','gate deletion')
    denied('TRUNCATE talent_private.m9_owner_shortlist_gate;','P0001','gate truncation')
    # Pausing an unactivated gate is itself a sticky cutover, not a route back
    # to unguarded legacy behavior. Roll back only to run the activation case.
    sql('BEGIN; SELECT talent_private.m9_owner_shortlist_pause(); ' +
        actor(owner,owner_session,f"""DO $$ BEGIN
         BEGIN PERFORM public.get_shortlist_draft('{client}','{job}'); RAISE EXCEPTION 'initial pause allowed legacy access';
         EXCEPTION WHEN SQLSTATE 'PT503' THEN NULL; END;
        END $$; ROLLBACK;"""))
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    # Activation must wait for a pre-cutover service preview already holding
    # the guard row; after commit, new service previews fail closed.
    preview=held(f"BEGIN; SET LOCAL ROLE service_role; DO $$ BEGIN PERFORM public.shortlist_capture_preflight('{client}','{job}','{owner}','{owner_session}',{revision}); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    activate=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    activate.stdin.write('SELECT talent_private.m9_owner_shortlist_activate();'); activate.stdin.close()
    assert_blocked_then_finish(preview,activate,'activation versus in-flight preflight')
    denied('UPDATE talent_private.m9_owner_shortlist_gate SET enabled=false,activated=false;','P0001','latch reset')
    signed = [
      f"public.get_shortlist_draft('{client}','{job}')",
      f"public.save_shortlist_draft('{client}','{job}',{revision},'','[]'::jsonb)",
      f"public.release_shortlist('{client}','{job}',1,'{request1}')",
      f"public.reconcile_shortlist_release('{client}','{job}',1,'{request1}')",
      f"public.list_shortlist_releases('{client}','{job}',0)",
      f"public.get_shortlist_release('{client}','{job}',1)",
      f"public.get_shortlist_history('{client}','{job}',0)",
      f"public.get_shortlist_request_result('{client}','{job}',1,'{request1}')",
      f"public.shortlist_capture_capabilities('{client}','{job}')",
    ]
    service_calls = [
      f"public.shortlist_capture_preflight('{client}','{job}','{owner}','{owner_session}',{revision})",
      f"public.shortlist_attest_capture('{client}','{job}','{owner}','{owner_session}','{uid()}',{revision},'{{}}'::jsonb)"]
    for call in service_calls:
        denied(f'SET ROLE service_role; SELECT {call};','PT503','activated service capture')
    # Active but ungranted owner and wrong-scope identities cannot use any of
    # the nine functions; role checks happen before touching live records.
    for call in signed:
        denied(actor(owner,owner_session,f'SELECT {call};'),'PT404','owner without recruiter grant')
        denied(actor(other,other_session,f'SELECT {call};'),'PT404','other recruiter')
    denied(actor(admin,admin_session,f"SELECT public.get_shortlist_draft('{client}','{job}');",'aal1'),'PT403','Admin AAL1')
    sql('SELECT talent_private.m9_owner_shortlist_pause();')
    for call in signed:
        denied(actor(owner,owner_session,f'SELECT {call};'),'PT503','paused signed RPC')
    for call in service_calls:
        denied(f'SET ROLE service_role; SELECT {call};','PT503','paused service capture')
    sql('SELECT talent_private.m9_owner_shortlist_activate();')
    grant = uid()
    result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{grant}','{uid()}','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{uid()}','{uid()}','{other}','{client}','{job}','interviewer',NULL);",'aal2'))
    for call in signed:
        denied(actor(other,other_session,f'SELECT {call};'),'PT404','interviewer role')
    # Even a recruiter grant must not confer ownership of another person's job.
    result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{uid()}','{uid()}','{other}','{client}','{job}','recruiter',NULL);",'aal2'))
    for call in signed:
        denied(actor(other,other_session,f'SELECT {call};'),'PT404','granted non-owner')
    for wrong_client,wrong_job in ((uid(),job),(client,uid())):
        denied(actor(owner,owner_session,f"SELECT public.get_shortlist_draft('{wrong_client}','{wrong_job}');"),'PT404','wrong client or job')
    # Enhanced captures cannot be newly released from a pre-cutover review;
    # the capabilities endpoint must also fail closed, rather than advertise it.
    assert result(actor(owner,owner_session,f"SELECT public.shortlist_capture_capabilities('{client}','{job}');")) == {'interview_enabled':True,'psychometric_enabled':True,'guarded_unavailable':True}
    denied(actor(owner,owner_session,f"SELECT public.release_shortlist('{client}','{job}',{revision},'{request_old}');"),'PT503','pre-cutover attestation')
    denied(actor(owner,owner_session,f"SELECT public.release_shortlist('{client}','{job}',{revision},'{uid()}');"),'PT503','new enhanced release')
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.shortlist_releases WHERE request_id='{request_old}';")==0
    # Existing enhanced snapshot stays inaccessible while its captured domain
    # gate is shut, and becomes readable again only with that gate open.
    sql('UPDATE talent_private.psych_dev_gate SET enabled=false;')
    denied(actor(owner,owner_session,f"SELECT public.get_shortlist_release('{client}','{job}',2);"),'PT503','closed snapshot domain')
    sql('UPDATE talent_private.psych_dev_gate SET enabled=true;')
    enhanced=result(actor(owner,owner_session,f"SELECT public.get_shortlist_release('{client}','{job}',2);"))
    assert enhanced['version']==2
    assert result(actor(owner,owner_session,f"SELECT public.release_shortlist('{client}','{job}',3,'{request2}');"))['release']==enhanced
    sql('UPDATE talent_private.psych_dev_gate SET enabled=false; UPDATE talent_private.interview_dev_gate SET enabled=false;')
    assert result(actor(owner,owner_session,f"SELECT public.shortlist_capture_capabilities('{client}','{job}');")) == {'interview_enabled':False,'psychometric_enabled':False}
    assert result(actor(owner,owner_session,f"SELECT public.get_shortlist_release('{client}','{job}',1);"))==before
    assert result(actor(owner,owner_session,f"SELECT public.release_shortlist('{client}','{job}',1,'{request1}');"))['release']==before
    assert result(actor(owner,owner_session,f"SELECT public.reconcile_shortlist_release('{client}','{job}',1,'{request1}');"))['release']==before
    assert result(actor(owner,owner_session,f"SELECT public.get_shortlist_request_result('{client}','{job}',1,'{request1}');"))['release']==before
    for call in (signed[0],signed[4],signed[6],signed[8]):
        result(actor(owner,owner_session,f'SELECT {call};'))
    # Test editing then roll it back so release and source records stay intact.
    sql(actor(owner,owner_session,f"BEGIN; SELECT public.save_shortlist_draft('{client}','{job}',{revision},'Fictional reviewer note','[]'); ROLLBACK;"))
    new_request=uid()
    fresh_release=result(actor(owner,owner_session,f"SELECT public.release_shortlist('{client}','{job}',{revision},'{new_request}');"))
    assert fresh_release['release']['version']==3
    assert result(actor(owner,owner_session,f"SELECT public.release_shortlist('{client}','{job}',{revision},'{new_request}');"))==fresh_release
    # All active role checks fail closed while the M9 role gate is disabled.
    sql('UPDATE talent_private.m9_access_gate SET enabled=false;')
    for call in signed:
        denied(actor(owner,owner_session,f'SELECT {call};'),'PT503','disabled role gate')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    read=held(actor(owner,owner_session,f"BEGIN; DO $$ BEGIN PERFORM public.get_shortlist_draft('{client}','{job}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    revoke=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    revoke.stdin.write(actor(admin,admin_session,f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'{uid()}');",'aal2')); revoke.stdin.close()
    assert_blocked_then_finish(read,revoke,'recruiter revocation versus in-flight read')
    for call in signed:
        denied(actor(owner,owner_session,f'SELECT {call};'),'PT404','revoked role')
    assert result(f"SELECT snapshot FROM talent_private.shortlist_releases WHERE job_id='{job}' AND version=1;")==before
    print('PASS: default-off legacy capture, sticky role guard, ACL, capture fail-closed and immutable replay')


started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name,
                              '--network', 'none', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16'],
                   env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name],
                               env=env, text=True).strip() != 'none':
        raise RuntimeError('Disposable PostgreSQL must not have networking.')
    for _ in range(60):
        ready = subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ready.returncode == 0:
            created = subprocess.run(docker + ['exec', name, 'createdb', '-U', 'postgres', 'assessment_generation_test'], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if created.returncode == 0:
                break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not become ready.')
    bootstrap()
    checks()
    print('PASS: fictional shortlist-owner guard and snapshot lifecycle')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
