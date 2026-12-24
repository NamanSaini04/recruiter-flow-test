"""Fictional psychometric completion-intent checks in network-disabled PostgreSQL.

This independent harness does not use a Supabase project, real candidate
information, provider calls, network-enabled containers or the local runner.
MODULE9_TEST_REPO and MODULE9_NOTIFICATION_MIGRATION permit staged testing.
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
MIGRATION = Path(os.environ.get('MODULE9_TEST_MIGRATION', ROOT / 'supabase/migrations/20261224002000_module9_psych_owner_guard.sql')).resolve()
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH', 'OPENAI_API_KEY', 'OPENAI_BASE_URL', 'SERPER_API_KEY', 'SUPABASE_ACCESS_TOKEN', 'SUPABASE_DB_PASSWORD')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-psych-notify-' + uuid4().hex[:12]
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
                     '20261224001800_module9_review_hunt_cutover.sql',
                     '20261224001900_module9_shortlist_owner_guard.sql'):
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
    sql((migrations / '20261224000900_module9_notification_foundation.sql').read_text())
    sql(Path(os.environ.get('MODULE9_NOTIFICATION_MIGRATION', migrations / '20261224002300_module9_mock_psych_completion.sql')).read_text())


def checks():
    uid = lambda: str(uuid4())
    template = '50000000-0000-4000-8000-000000000001'
    assignment, req1, req2 = uid(), uid(), uid()
    answers = '[{"item_id":"one","value":3}]'
    sql(f"""INSERT INTO talent_private.psych_assignments
      (id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
      VALUES ('{assignment}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,
      '{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('1',64));""")
    submit = lambda char, req, ver: f"SET ROLE service_role; SELECT public.psych_submit(repeat('{char}',64),'{req}',{ver},'{answers}','{{}}');"
    count = lambda: result("SELECT to_jsonb(count(*)) FROM talent_private.m9_mock_notification_intents WHERE event_type='assessment_completed';")
    assert result('SELECT to_jsonb(enabled) FROM talent_private.m9_notification_dev_gate WHERE singleton;') is False
    assert count() == 0, 'migration backfilled historic response versions'
    assert result(submit('1',req1,0))['response_version']==1
    assert count()==0, 'gate-off submission enqueued'
    sql('UPDATE talent_private.m9_notification_dev_gate SET enabled=true WHERE singleton;')
    assert count()==0, 'gate enable backfilled historic submission'
    # Reopen is not itself completion; a new response version is a new event.
    rotate = f"SET ROLE service_role; SELECT public.psych_rotate_capability('{client}','{job}','{assignment}',repeat('2',64),0,1,'{owner}','{owner_session}');"
    result(rotate)
    assert count()==0
    first = result(submit('2',req2,1))
    assert first['response_version']==2 and count()==1
    assert result(submit('2',req2,1)) == first and count()==1
    denied(submit('2',req2,0),'PT409','conflicting request replay')
    payload=result(f"SELECT to_jsonb(i) FROM talent_private.m9_mock_notification_intents i WHERE event_type='assessment_completed' AND source_parent='{assignment}';")
    assert {k:payload[k] for k in ('event_type','source_parent','source_id','client_id','job_id','owner_id','candidate_kind','candidate_id','state')} == {
      'event_type':'assessment_completed','source_parent':assignment,'source_id':req2,'client_id':client,'job_id':job,'owner_id':owner,
      'candidate_kind':'apply','candidate_id':applicant,'state':'pending'}
    assert set(payload)=={'id','event_type','source_parent','source_id','client_id','job_id','owner_id','candidate_kind','candidate_id','state','mock_request_id','created_at','mock_processed_at'}
    # The queue's duplicate source is a no-op only for identical scope; a
    # conflicting scope cannot silently adopt another tenant's event.
    enqueue = lambda c: f"SELECT talent_private.m9_enqueue_mock_notification('assessment_completed','{assignment}','{req2}','{c}','{job}','{owner}','apply','{applicant}');"
    sql(enqueue(client))
    assert count()==1
    denied(enqueue(uid()),'PT409','conflicting event source scope')
    assert count()==1
    for role in ('anon','authenticated','service_role'):
        denied(f'SET ROLE {role}; SELECT * FROM talent_private.m9_mock_notification_intents;', '42501', role+' direct table access')
        denied(f'SET ROLE {role}; SELECT talent_private.m9_mock_psych_completed();', '42501', role+' trigger access')
    for role in ('anon','authenticated'):
        denied(f'SET ROLE {role}; SELECT public.m9_list_mock_notification_intents(50);', '42501', role+' list access')
    listing=result('SET ROLE service_role; SELECT public.m9_list_mock_notification_intents(50);')
    assert len(listing['items'])==1 and listing['items'][0]['event_type']=='assessment_completed'
    assert set(listing['items'][0])=={'id','event_type','client_id','job_id','candidate_kind','candidate_id','state'}
    # A failing source transaction rolls back both response and intent.
    extra, rollback_req = uid(), uid()
    sql(f"""INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
       VALUES('{extra}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('3',64));""")
    sql('BEGIN; '+submit('3',rollback_req,0)+' ROLLBACK;')
    assert count()==1
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.psych_response_versions WHERE request_id='{rollback_req}';")==0
    assert result(f"SELECT to_jsonb(status) FROM talent_private.psych_assignments WHERE id='{extra}';")=='pending'
    # Forced mismatch in privileged fixture rejects the source row atomically.
    mismatch, badreq = uid(), uid()
    sql(f"""INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
       VALUES('{mismatch}','{client}','{job}','{other}','apply','{applicant}','{template}',1,'{{"items":[]}}','[]',repeat('4',64));""")
    denied(f"INSERT INTO talent_private.psych_response_versions(assignment_id,version,request_id,capability_hash,base_version,responses,result) VALUES('{mismatch}',1,'{badreq}',repeat('4',64),0,'[]','{{}}');",'PT409','mismatched authoritative scope')
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.psych_response_versions WHERE request_id='{badreq}';")==0
    # A concurrent gate toggle never deadlocks submission: NOWAIT returns
    # PT409 and both the response and event remain absent; same request retries.
    first = held("BEGIN; UPDATE talent_private.m9_notification_dev_gate SET enabled=true WHERE singleton; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    denied(submit('3',rollback_req,0),'PT409','gate toggle contention')
    assert first.wait(timeout=12)==0
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.psych_response_versions WHERE request_id='{rollback_req}';")==0
    assert result(submit('3',rollback_req,0))['response_version']==1 and count()==2
    # HUNT candidate: same submission races serialize at the assignment and
    # return the same completed version while producing just one mock intent.
    huntjob = '70000000-0000-4000-8000-000000000001'
    huntcandidate = '70000000-0000-4000-8000-000000000002'
    hunttemplate = '70000000-0000-4000-8000-000000000005'
    hunt_assignment, hunt_req = uid(), uid()
    sql(f"""UPDATE talent_private.psych_dev_gate SET hunt_enabled=true;
       INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
       VALUES('{hunt_assignment}','{client}','{huntjob}','{owner}','hunt','{huntcandidate}','{hunttemplate}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('6',64));""")
    first=held(f"BEGIN; SET LOCAL ROLE service_role; DO $$ BEGIN PERFORM public.psych_submit(repeat('6',64),'{hunt_req}',0,'{answers}','{{}}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write(submit('6',hunt_req,0)+'\n'); second.stdin.close()
    assert_blocked_then_finish(first,second,'concurrent identical HUNT submits')
    assert json.loads(second.stdout.read())['response_version']==1
    assert count()==3
    h=result(f"SELECT to_jsonb(i) FROM talent_private.m9_mock_notification_intents i WHERE event_type='assessment_completed' AND source_parent='{hunt_assignment}';")
    assert h['client_id']==client and h['job_id']==huntjob and h['owner_id']==owner and h['candidate_kind']=='hunt' and h['candidate_id']==huntcandidate
    # Submission holding a share lock makes a later disable wait for commit.
    newer, req3 = uid(), uid()
    sql(f"""INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
       VALUES('{newer}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('5',64));""")
    first=held(f"BEGIN; SET LOCAL ROLE service_role; DO $$ BEGIN PERFORM public.psych_submit(repeat('5',64),'{req3}',0,'{answers}','{{}}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write('UPDATE talent_private.m9_notification_dev_gate SET enabled=false WHERE singleton;\n'); second.stdin.close()
    assert_blocked_then_finish(first,second,'submit before gate disable')
    assert count()==4
    assert result(submit('6',hunt_req,0))['response_version']==1 and count()==4
    print('PASS: psych completion mock intents, source transaction, retry, scope, ACL and gate race')

started=False
try:
    subprocess.run(docker + ['run','-d','--rm','--pull=never','--name',name,'--network','none',
                             '-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'],env=env,stdout=subprocess.DEVNULL,check=True)
    started=True
    if subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip()!='none':
        raise RuntimeError('Disposable PostgreSQL must not have networking.')
    for _ in range(60):
        ready=subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if ready.returncode==0 and subprocess.run(docker+['exec',name,'createdb','-U','postgres','assessment_generation_test'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
            break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not become ready.')
    bootstrap()
    checks()
finally:
    if started:
        subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
