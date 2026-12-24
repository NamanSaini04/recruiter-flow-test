"""Synthetic psychometric-owner guard checks in disposable, network-disabled PostgreSQL.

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
MIGRATION = Path(os.environ.get('MODULE9_TEST_MIGRATION', ROOT / 'supabase/migrations/20261224002000_module9_psych_owner_guard.sql')).resolve()
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-psych-owner-' + uuid4().hex[:12]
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


def checks():
    uid = lambda: str(uuid4())
    template = '50000000-0000-4000-8000-000000000001'
    original = '50000000-0000-4000-8000-000000000002'
    pending1, pending2, pending3 = uid(), uid(), uid()
    signatures = ['psych_list_templates(uuid,uuid)', 'psych_list_assignments(uuid,uuid,text,uuid)',
                  'psych_revoke(uuid,uuid,uuid,bigint,integer)', 'psych_get_assignment(uuid,uuid,uuid)',
                  'psych_get_history(uuid,uuid,uuid)']
    service = ['psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid)',
               'psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid)',
               'psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid)']
    for sig in signatures:
        assert result(f"SELECT to_jsonb(has_function_privilege('authenticated','public.{sig}','EXECUTE'));" )
        for role in ('anon','service_role'):
            assert not result(f"SELECT to_jsonb(has_function_privilege('{role}','public.{sig}','EXECUTE'));" )
        for role in ('anon','authenticated','service_role'):
            assert not result(f"SELECT to_jsonb(has_function_privilege('{role}','talent_private.{sig}','EXECUTE'));" )
    for sig in service:
        assert result(f"SELECT to_jsonb(has_function_privilege('service_role','public.{sig}','EXECUTE'));" )
        for role in ('anon','authenticated'):
            assert not result(f"SELECT to_jsonb(has_function_privilege('{role}','public.{sig}','EXECUTE'));" )
        for role in ('anon','authenticated','service_role'):
            assert not result(f"SELECT to_jsonb(has_function_privilege('{role}','talent_private.{sig}','EXECUTE'));" )
    for sig in ('psych_candidate_context(text)','psych_submit(text,uuid,integer,jsonb,jsonb)'):
        assert result(f"SELECT to_jsonb(has_function_privilege('service_role','public.{sig}','EXECUTE'));" )
        assert not result(f"SELECT to_jsonb(has_function_privilege('authenticated','public.{sig}','EXECUTE'));" )
        assert not result(f"SELECT to_jsonb(has_function_privilege('anon','public.{sig}','EXECUTE'));" )
    for role in ('anon','authenticated','service_role'):
        denied(f'SET ROLE {role}; SELECT * FROM talent_private.m9_psych_offboarding_receipts;', '42501', 'private receipts')
        denied(f'SET ROLE {role}; SELECT talent_private.m9_owner_psych_activate();', '42501', 'activation ACL')
        denied(f"SET ROLE {role}; SELECT talent_private.m9_owner_psych_guard('{client}','{job}');",'42501','private guard')
    denied('UPDATE talent_private.m9_owner_psych_gate SET enabled=true;', '23514', 'unlatched enable')
    denied('DELETE FROM talent_private.m9_owner_psych_gate;', 'P0001', 'latch deletion')
    denied('TRUNCATE talent_private.m9_owner_psych_gate;', 'P0001', 'latch truncate')
    sql(f"""
     UPDATE talent_private.psych_dev_gate SET enabled=true,hunt_enabled=true;
     INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
       VALUES ('{pending1}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('c',64)),
              ('{pending2}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('d',64)),
              ('{pending3}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('e',64));
    """)
    # Before opt-in, old owner checks remain and no offboarding endpoint is active.
    assert len(result(actor(owner,owner_session,f"SELECT public.psych_list_templates('{client}','{job}');"))['templates']) >= 1
    denied(actor(other,other_session,f"SELECT public.psych_list_templates('{client}','{job}');"),'PT404','other owner')
    sql('BEGIN; '+actor(owner,owner_session,f"SELECT public.psych_revoke('{client}','{job}','{pending1}',0,0);")+' ROLLBACK;')
    assert result(f"SELECT to_jsonb(status) FROM talent_private.psych_assignments WHERE id='{pending1}';")=='pending'
    denied(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"),'PT503','not activated')
    assert result("SET ROLE service_role; SELECT public.psych_candidate_context(repeat('c',64));")['id']==pending1
    # A preactivation service mutation holds the feature-gate lock until its
    # transaction ends; activation cannot race through an in-flight mutation.
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    first=held(f"BEGIN; SET ROLE service_role; DO $$ BEGIN PERFORM public.psych_rotate_capability('{client}','{job}','{pending1}',repeat('9',64),0,0,'{owner}','{owner_session}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); ROLLBACK;")
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write('SELECT talent_private.m9_owner_psych_activate();\n'); second.stdin.close()
    assert_blocked_then_finish(first,second,'service mutation vs activation')
    denied(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_revoke('{client}','{job}','00000000-0000-0000-0000-000000000000',0,0,'{uid()}');"),'PT422','zero assignment ID')
    denied(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_revoke('{client}','{job}','{pending1}',0,0,'00000000-0000-0000-0000-000000000000');"),'PT422','zero request ID')
    denied(actor(owner,owner_session,f"SELECT public.psych_list_templates('{client}','{job}');"),'PT404','missing recruiter grant')
    grant=uid()
    result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{grant}','{uid()}','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    admin_guard_job=uid()
    sql(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{admin_guard_job}','{client}','{admin}','Active');")
    result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{uid()}','{uid()}','{admin}','{client}','{admin_guard_job}','recruiter',NULL);",'aal2'))
    denied(actor(admin,admin_session,f"SELECT public.psych_list_templates('{client}','{admin_guard_job}');",'aal1'),'PT403','admin owner AAL1')
    assert result(actor(admin,admin_session,f"SELECT public.psych_list_templates('{client}','{admin_guard_job}');",'aal2')) == {'templates':[]}
    sql('BEGIN; '+actor(owner,owner_session,f"SELECT public.psych_revoke('{client}','{job}','{pending1}',0,0);")+' ROLLBACK;')
    denied(actor(owner,owner_session,f"SELECT public.psych_revoke('{client}','{job}','{pending1}',1,0);"),'PT409','normal stale revoke')
    denied(actor(other,other_session,f"SELECT public.psych_revoke('{client}','{job}','{pending1}',0,0);"),'PT404','normal cross-owner revoke')
    sql('UPDATE talent_private.m9_access_gate SET enabled=false;')
    denied(actor(owner,owner_session,f"SELECT public.psych_list_templates('{client}','{job}');"),'PT503','base role gate disabled')
    assert isinstance(result(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"))['items'],list)
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    huntjob='70000000-0000-4000-8000-000000000001'; huntcandidate='70000000-0000-4000-8000-000000000002'
    result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{uid()}','{uid()}','{owner}','{client}','{huntjob}','recruiter',NULL);",'aal2'))
    sql('UPDATE talent_private.psych_dev_gate SET hunt_enabled=false;')
    denied(actor(owner,owner_session,f"SELECT public.psych_list_assignments('{client}','{huntjob}','hunt','{huntcandidate}');"),'PT503','HUNT content gate')
    sql('UPDATE talent_private.psych_dev_gate SET hunt_enabled=true;')
    result(actor(owner,owner_session,f"SELECT public.psych_list_assignments('{client}','{huntjob}','hunt','{huntcandidate}');"))
    calls = [f"SELECT public.psych_list_templates('{client}','{job}');",
             f"SELECT public.psych_list_assignments('{client}','{job}','apply','{applicant}');",
             f"SELECT public.psych_get_assignment('{client}','{job}','{original}');",
             f"SELECT public.psych_get_history('{client}','{job}','{original}');"]
    for statement in calls:
        result(actor(owner,owner_session,statement))
        denied(actor(other,other_session,statement),'PT404','wrong role and owner')
    first=held('BEGIN; '+actor(owner,owner_session,f"DO $$ BEGIN PERFORM public.psych_list_templates('{client}','{job}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write('SELECT talent_private.m9_owner_psych_pause();\n'); second.stdin.close()
    assert_blocked_then_finish(first,second,'owner read vs pause')
    denied(actor(owner,owner_session,f"SELECT public.psych_list_templates('{client}','{job}');"),'PT503','paused owner read')
    sql('SELECT talent_private.m9_owner_psych_activate();')
    denied("SET ROLE service_role; SELECT public.psych_save_template(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);",'PT503','service template blocked')
    denied("SET ROLE service_role; SELECT public.psych_assign(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);",'PT503','service assignment blocked')
    denied("SET ROLE service_role; SELECT public.psych_rotate_capability(NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);",'PT503','service rotation blocked')
    # Candidate capability remains operational independent of the owner role.
    result(actor(admin,admin_session,f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'{uid()}');",'aal2'))
    assert result("SET ROLE service_role; SELECT public.psych_candidate_context(repeat('c',64));")['id']==pending1
    submitted = result(f"SET ROLE service_role; SELECT public.psych_submit(repeat('c',64),'{uid()}',0,'[{{\"item_id\":\"one\",\"value\":3}}]','{{}}');")
    assert submitted['response_version']==1
    rows=result(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"))['items']
    assert all(set(x)=={'id','status','link_revision','response_version'} for x in rows)
    assert {pending1,pending2,pending3}.issubset({x['id'] for x in rows})
    denied(actor(other,other_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"),'PT404','cross owner offboarding')
    # A revoke serialized before submission blocks that submission; a submit
    # serialized first changes response_version and fences the stale revoke.
    race1,race2,race3=uid(),uid(),uid()
    sql(f"""INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash)
      VALUES ('{race1}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('f',64)),
             ('{race2}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('1',64)),
             ('{race3}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[{{"id":"one","part":"B"}}]}}','[]',repeat('2',64));""")
    race_revoke=lambda item, rev, ver, req: actor(owner,owner_session,
        f"SELECT public.m9_psych_offboarding_revoke('{client}','{job}','{item}',{rev},{ver},'{req}');")
    first=held('BEGIN; '+actor(owner,owner_session,
        f"DO $$ BEGIN PERFORM public.m9_psych_offboarding_revoke('{client}','{job}','{race1}',0,0,'{uid()}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write(f"SET ROLE service_role; SELECT public.psych_submit(repeat('f',64),'{uid()}',0,'[{{\"item_id\":\"one\",\"value\":3}}]','{{}}');\n"); second.stdin.close()
    time.sleep(.5); assert second.poll() is None, 'submit must serialize with revoke'
    assert first.wait(timeout=12)==0
    assert second.wait(timeout=12)!=0 and 'PT404' in second.stderr.read(), 'revoked link submitted'
    first=held(f"BEGIN; SET ROLE service_role; DO $$ BEGIN PERFORM public.psych_submit(repeat('1',64),'{uid()}',0,'[{{\"item_id\":\"one\",\"value\":3}}]','{{}}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write(race_revoke(race2,0,0,uid())+'\n'); second.stdin.close()
    assert_blocked_then_finish(first,second,'submit-before-offboard')
    assert result(f"SELECT to_jsonb(status) FROM talent_private.psych_assignments WHERE id='{race2}';")=='completed'
    assert result(race_revoke(race2,0,1,uid()))=={'outcome':'unconfirmed'}
    # Existing candidate-context reads don't lock assignment. One begun before
    # revoke may finish after it; do not claim revocation recalls disclosures.
    first=held("BEGIN; SET ROLE service_role; DO $$ BEGIN PERFORM public.psych_candidate_context(repeat('2',64)); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write(race_revoke(race3,0,0,uid())+'\n'); second.stdin.close()
    assert second.wait(timeout=2)==0, 'candidate context unexpectedly held assignment lock'
    assert first.wait(timeout=12)==0
    denied("SET ROLE service_role; SELECT public.psych_candidate_context(repeat('2',64));",'PT404','later context revoked')
    # Stale receipt is durable: even if a privileged test edit later makes its
    # expected value match, replay cannot unexpectedly revoke a new revision.
    stale=uid()
    revoke=lambda assignment, rev, ver, request: actor(owner,owner_session,
        f"SELECT public.m9_psych_offboarding_revoke('{client}','{job}','{assignment}',{rev},{ver},'{request}');")
    assert result(revoke(pending2,1,0,stale)) == {'outcome':'unconfirmed'}
    sql(f"UPDATE talent_private.psych_assignments SET link_revision=1 WHERE id='{pending2}';")
    assert result(revoke(pending2,1,0,stale)) == {'outcome':'unconfirmed'}
    assert result(f"SELECT to_jsonb(status) FROM talent_private.psych_assignments WHERE id='{pending2}';")=='pending'
    denied(revoke(pending3,0,0,stale),'PT409','conflicting request ID')
    # Saturating no-op receipts must not stop a valid capability revocation.
    sql(f"""INSERT INTO talent_private.m9_psych_offboarding_receipts
      (request_id,client_id,job_id,actor_id,assignment_id,expected_revision,expected_response_version,changed)
      SELECT md5('fictional-noop-'||n)::uuid,'{client}','{job}','{owner}','{pending2}',0,0,false
      FROM generate_series(1,1000-(SELECT count(*)::int FROM talent_private.m9_psych_offboarding_receipts WHERE client_id='{client}' AND job_id='{job}' AND NOT changed))n;""")
    denied(revoke(uid(),0,0,uid()),'PT429','no-op receipt capacity')
    assert result(revoke(pending2,1,0,stale)) == {'outcome':'unconfirmed'}
    request=uid()
    assert result(revoke(pending3,0,0,request)) == {'outcome':'unconfirmed'}
    assert result(revoke(pending3,0,0,request)) == {'outcome':'unconfirmed'}
    assert result(f"SELECT to_jsonb(status) FROM talent_private.psych_assignments WHERE id='{pending3}';")=='revoked'
    denied("SET ROLE service_role; SELECT public.psych_candidate_context(repeat('e',64));",'PT404','revoked capability')
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.psych_events WHERE assignment_id='{pending3}' AND action='revoked' AND actor_id='{owner}';")==1
    # Exceptional legacy/operator states at event or revision capacity need a
    # trusted operator; the endpoint must not claim a successful revocation.
    cap1,cap2=uid(),uid()
    sql(f"""INSERT INTO talent_private.psych_assignments(id,client_id,job_id,owner_id,candidate_kind,candidate_id,template_id,template_version,spec,presentation,capability_hash,link_revision)
     VALUES('{cap1}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[]}}','[]',repeat('3',64),0),
           ('{cap2}','{client}','{job}','{owner}','apply','{applicant}','{template}',1,'{{"items":[]}}','[]',repeat('4',64),9007199254740991);
     INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) SELECT '{cap1}','reopened','{owner}' FROM generate_series(1,200);""")
    capreq1,capreq2=uid(),uid()
    denied(revoke(cap1,0,0,capreq1),'PT429','event capacity')
    denied(revoke(cap2,9007199254740991,0,capreq2),'PT429','link revision capacity')
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.psych_assignments WHERE id IN ('{cap1}','{cap2}') AND status='pending';")==2
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.psych_events WHERE assignment_id='{cap1}';")==200
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.m9_psych_offboarding_receipts WHERE request_id IN ('{capreq1}','{capreq2}');")==0
    # Offboarding works when guard/content gate is paused and job closed.
    sql(f"SELECT talent_private.m9_owner_psych_pause(); UPDATE talent_private.psych_dev_gate SET enabled=false; UPDATE public.talent_roles SET status='Closed' WHERE id='{job}';")
    assert result(revoke(pending2,1,0,uid())) == {'outcome':'unconfirmed'}
    assert result(f"SELECT to_jsonb(status) FROM talent_private.psych_assignments WHERE id='{pending2}';")=='revoked'
    denied(actor(owner,owner_session,f"SELECT public.psych_list_templates('{client}','{job}');"),'PT503','content paused')
    # Offboarding uses signed Admin MFA even when the role gate is paused.
    adminjob=uid()
    sql(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{adminjob}','{client}','{admin}','Closed');")
    denied(actor(admin,admin_session,f"SELECT public.m9_psych_offboarding_list('{client}','{adminjob}',0);",'aal1'),'PT403','admin AAL1')
    assert result(actor(admin,admin_session,f"SELECT public.m9_psych_offboarding_list('{client}','{adminjob}',0);",'aal2')) == {'items':[], 'has_more':False}
    # Account state and session are checked on the offboarding exception.
    sql(f"UPDATE auth.users SET banned_until=now()+interval '1 day' WHERE id='{owner}';")
    denied(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"),'PT401','banned account')
    sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{owner}';")
    sql(f"UPDATE auth.users SET email_confirmed_at=NULL WHERE id='{owner}';")
    denied(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"),'PT401','unconfirmed account')
    sql(f"UPDATE auth.users SET email_confirmed_at=now(),deleted_at=now() WHERE id='{owner}';")
    denied(actor(owner,owner_session,f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"),'PT401','soft deleted account')
    sql(f"UPDATE auth.users SET deleted_at=NULL WHERE id='{owner}';")
    denied(actor(owner,uid(),f"SELECT public.m9_psych_offboarding_list('{client}','{job}',0);"),'PT401','missing session')
    # Admin bootstrap and offboarding share the actor advisory lock: an owner
    # cannot proceed at AAL1 while their new Admin membership commits.
    race_owner,race_session,race_job=uid(),uid(),uid()
    sql(f"INSERT INTO auth.users(id,email_confirmed_at) VALUES('{race_owner}',now()); INSERT INTO auth.sessions(id,user_id) VALUES('{race_session}','{race_owner}'); INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{race_job}','{client}','{race_owner}','Closed');")
    first=held(f"BEGIN; DO $$ BEGIN PERFORM talent_private.m9_bootstrap_admin('{race_owner}'); END $$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    second=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write(actor(race_owner,race_session,f"SELECT public.m9_psych_offboarding_list('{client}','{race_job}',0);",'aal1')+'\n'); second.stdin.close()
    time.sleep(.5); assert second.poll() is None, 'offboarding raced admin bootstrap'
    assert first.wait(timeout=12)==0
    assert second.wait(timeout=12)!=0 and 'PT403' in second.stderr.read(), 'AAL1 passed after bootstrap'
    print('PASS: fictional psychometric owner scope, ACL, offboarding, replay and candidate capability')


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
