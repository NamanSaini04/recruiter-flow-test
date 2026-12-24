"""Fictional manager-role checks in disposable, network-disabled PostgreSQL.

This is an independent test harness, not the verification runner. It uses
synthetic Auth tables and does not test real Supabase Auth, PostgREST, email,
providers, remote databases, or deployed behavior.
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
MIGRATION = Path(os.environ.get(
    'MODULE9_TEST_MIGRATION',
    ROOT / 'supabase/migrations/20261224001600_module9_manager_binding.sql',
)).resolve()
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-m9-manager-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres',
                 '-d', 'assessment_generation_test', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose']

owner = '00000000-0000-4000-8000-000000000002'
owner_session = '00000000-0000-4000-8000-000000000001'
client = '00000000-0000-4000-8000-000000000004'
job = '00000000-0000-4000-8000-000000000003'
applicant = '00000000-0000-4000-8000-000000000005'
other_owner = '00000000-0000-4000-8000-000000000008'
other_owner_session = '00000000-0000-4000-8000-000000000007'
admin = '70000000-0000-4000-8000-000000000001'
admin_session = '70000000-0000-4000-8000-000000000002'
admin_factor = '70000000-0000-4000-8000-000000000003'
manager = '70000000-0000-4000-8000-000000000004'
manager_session = '70000000-0000-4000-8000-000000000005'
other_manager = '70000000-0000-4000-8000-000000000006'
other_manager_session = '70000000-0000-4000-8000-000000000007'


def sql(statement, *, check=True):
    response = subprocess.run(psql, input=statement, text=True, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=90)
    if check and response.returncode:
        raise RuntimeError('Synthetic SQL failed: ' + response.stderr[-3500:])
    return response


def actor(uid, sid, statement, aal='aal1'):
    return f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; SET ROLE authenticated; {statement}"


def service(statement):
    return f'SET ROLE service_role; {statement}'


def result(statement):
    return json.loads(sql(statement).stdout.strip())


def denied(statement, code, label='request'):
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
        raise AssertionError('Could not observe an in-flight manager transaction.')
    return process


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
    # Enforce the actual role/session guards with synthetic Auth schema.
    sql(f"""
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
                     '20261224001500_module9_interviewer_assignments.sql'):
        sql((migrations / filename).read_text())
    sql(MIGRATION.read_text())
    # Historical fictional 007 checks run after migration 016 with all new
    # role-enforcement gates/latches in their unactivated default state.
    sql((ROOT / 'backend/tests/manager_workspace_checks.sql').read_text())
    sql(f"""
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{admin}',now()),('{manager}',now()),('{other_manager}',now());
    INSERT INTO auth.sessions(id,user_id) VALUES ('{manager_session}','{manager}'),('{other_manager_session}','{other_manager}');
    INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','{admin_factor}');
    INSERT INTO auth.mfa_factors VALUES ('{admin_factor}','{admin}','verified');
    SELECT talent_private.m9_bootstrap_admin('{admin}');
    """)


def checks():
    # No candidate content is ever created outside this disposable database.
    uid = lambda: str(uuid4())
    owner_grant, manager_grant = uid(), uid()
    invite = uid()
    admin_job, legacy_admin_invite = uid(), uid()
    sql(f"""
    INSERT INTO talent_private.shortlist_releases(job_id,version,request_id,client_id,actor_id,draft_revision,result_revision,released_at,has_hunt_assessment,snapshot)
    VALUES ('{job}',3,'{uid()}','{client}','{owner}',1,2,now(),false,
     '{{"version":3,"items":[{{"kind":"apply","id":"{applicant}","assessment":{{"overall_score":70}}}}]}}'::jsonb),
     ('{job}',4,'{uid()}','{client}','{owner}',1,2,now(),false,'{{"version":4,"items":[]}}'::jsonb);
    DO $$ BEGIN
     IF (SELECT enabled OR activated FROM talent_private.m9_manager_role_gate) THEN RAISE EXCEPTION 'default role gate is enabled'; END IF;
    END $$;
    INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{admin_job}','{client}','{admin}','Active');
    INSERT INTO talent_private.shortlist_releases(job_id,version,request_id,client_id,actor_id,draft_revision,result_revision,released_at,has_hunt_assessment,snapshot)
    VALUES('{admin_job}',1,'{uid()}','{client}','{admin}',1,2,now(),false,'{{"version":1,"items":[]}}');
    """)
    # This pre-activation invitation permits testing legacy admin offboarding
    # after the one-way latch, without relying on forbidden Admin service use.
    result(service(f"SELECT public.manager_create_invite('{client}','{admin_job}',1,'{legacy_admin_invite}','{other_manager}',repeat('3',64),'{admin}','{admin_session}');"))
    # Compatibility is deliberately narrower only *after* activation: the
    # pre-activation 007 owner offboarding permits an unconfirmed owner.
    sql(f"BEGIN; UPDATE auth.users SET email_confirmed_at=NULL WHERE id='{admin}'; " +
        actor(admin,admin_session,f"SELECT public.manager_list_access('{client}','{admin_job}',1); "
        f"SELECT public.manager_revoke_access('{client}','{admin_job}','{legacy_admin_invite}',1,'{uid()}'); ROLLBACK;",'aal2'))
    for role in ('anon', 'authenticated', 'service_role'):
        denied(f'SET ROLE {role}; SELECT talent_private.m9_manager_activate();', '42501', 'unprivileged latch')
        denied(f'SET ROLE {role}; SELECT * FROM talent_private.m9_manager_bindings;', '42501', 'private bindings')
        denied(f'SET ROLE {role}; SELECT * FROM talent_private.m9_manager_binding_events;', '42501', 'private binding audit')
    denied('UPDATE talent_private.m9_manager_role_gate SET enabled=true;', '23514', 'unlatched enable')
    denied('DELETE FROM talent_private.m9_manager_role_gate;', 'P0001', 'gate delete')
    denied('TRUNCATE talent_private.m9_manager_role_gate;', 'P0001', 'gate truncate')
    sql("UPDATE talent_private.m9_access_gate SET enabled=true; SELECT talent_private.m9_manager_activate();")
    denied('UPDATE talent_private.m9_manager_role_gate SET enabled=false,activated=false;', 'P0001', 'latch reset')
    # A failing guarded request cannot roll back the earlier committed latch.
    denied(service(f"SELECT public.manager_redeem_invite('{uid()}',repeat('a',64),'{manager}','{manager_session}');"), 'PT404', 'invalid first request')
    sql('SELECT talent_private.m9_manager_pause();')
    denied(service(f"SELECT public.manager_create_invite('{client}','{job}',3,'{uid()}','{manager}',repeat('a',64),'{owner}','{owner_session}');"), 'PT503', 'paused issuance')
    denied(actor(manager, manager_session, f"SELECT public.manager_get_release('{uid()}');"), 'PT503', 'paused content')
    sql('SELECT talent_private.m9_manager_activate();')
    # Admin uses a synthetic authenticated AAL2 session; service operations
    # cannot prove AAL2 for a registered Admin actor and must fail closed.
    def grant(gid, subject, role, version='NULL'):
        return result(actor(admin, admin_session,
            f"SELECT public.m9_access_grant('{gid}','{uid()}','{subject}','{client}','{job}','{role}',{version});", 'aal2'))
    def revoke(gid):
        return result(actor(admin, admin_session,
            f"SELECT public.m9_access_revoke('{gid}','{client}','{job}',1,'{uid()}');", 'aal2'))
    def create(i, recipient=manager, version=3, digest='0'):
        return result(service(f"SELECT public.manager_create_invite('{client}','{job}',{version},'{i}','{recipient}',repeat('{digest}',64),'{owner}','{owner_session}');"))
    def redeem(i, recipient=manager, sid=manager_session, digest='0'):
        return result(service(f"SELECT public.manager_redeem_invite('{i}',repeat('{digest}',64),'{recipient}','{sid}');"))
    def read(i, recipient=manager, sid=manager_session):
        return result(actor(recipient, sid, f"SELECT public.manager_get_release('{i}');"))
    def blocked(i, recipient=manager, sid=manager_session):
        denied(actor(recipient,sid,f"SELECT public.manager_get_release('{i}');"), 'PT404', 'out-of-scope release')
    grant(owner_grant,owner,'recruiter')
    grant(manager_grant,manager,'hiring_manager','3')
    denied(service(f"SELECT public.manager_create_invite('{client}','{job}',4,'{uid()}','{manager}',repeat('b',64),'{owner}','{owner_session}');"), 'PT404', 'wrong release grant')
    denied(service(f"SELECT public.manager_create_invite('{client}','{job}',3,'{uid()}','{other_manager}',repeat('b',64),'{owner}','{owner_session}');"), 'PT404', 'unassigned manager')
    assert create(invite)['state'] == 'pending'
    assert redeem(invite)['state'] == 'active'
    assert read(invite)['release']['version'] == 3
    sql(f"BEGIN; UPDATE auth.users SET email_confirmed_at=NULL WHERE id='{owner}'; " +
        actor(owner,owner_session,f"""DO $$ BEGIN
         BEGIN PERFORM public.m9_manager_offboarding_list('{client}','{job}',3,0); RAISE EXCEPTION 'unconfirmed owner listed offboarding';
         EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
         BEGIN PERFORM public.m9_manager_offboarding_revoke('{client}','{job}','{invite}',2,'{uid()}'); RAISE EXCEPTION 'unconfirmed owner revoked';
         EXCEPTION WHEN SQLSTATE 'PT401' THEN NULL; END;
        END $$; ROLLBACK;"""))
    blocked(invite,other_manager,other_manager_session)
    bindings = result(f"SELECT row_to_json(x) FROM (SELECT owner_grant_id,manager_grant_id,version FROM talent_private.m9_manager_bindings WHERE invitation_id='{invite}') x;")
    assert bindings == {'owner_grant_id':owner_grant,'manager_grant_id':manager_grant,'version':3}
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.m9_manager_binding_events WHERE invitation_id='{invite}' AND action='bound' AND actor_id='{owner}';") == 1
    feedback_request=uid()
    feedback_sql=f"SELECT public.manager_write_feedback('{invite}','apply','{applicant}',0,'{feedback_request}','Fictional evidence','','');"
    feedback=result(actor(manager,manager_session,feedback_sql))
    assert feedback['revision']==1 and result(actor(manager,manager_session,feedback_sql))==feedback
    denied(actor(manager,manager_session,f"SELECT public.manager_write_feedback('{invite}','apply','{applicant}',0,'{uid()}','Stale','','');"),'PT409','stale feedback')
    owner_feedback=result(actor(owner,owner_session,f"SELECT public.manager_owner_feedback('{client}','{job}',3);"))
    assert len(owner_feedback['items'])==1 and owner_feedback['items'][0]['strengths']=='Fictional evidence'
    denied(f"DELETE FROM talent_private.shortlist_releases WHERE job_id='{job}' AND version=3;",'23503','release referenced by invitation')
    sql(f"BEGIN; UPDATE auth.users SET banned_until=now()+interval '1 hour' WHERE id='{owner}'; " +
        actor(manager,manager_session,f"DO $$ BEGIN BEGIN PERFORM public.manager_get_release('{invite}'); RAISE EXCEPTION 'banned owner remained available'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END; END $$;") +
        f" RESET ROLE; UPDATE auth.users SET banned_until=NULL WHERE id='{owner}'; " +
        actor(manager,manager_session,f"DO $$ BEGIN PERFORM public.manager_get_release('{invite}'); END $$; ROLLBACK;"))
    sql(f"BEGIN; UPDATE public.talent_roles SET status='Closed' WHERE id='{job}'; " +
        actor(manager,manager_session,f"DO $$ BEGIN BEGIN PERFORM public.manager_get_release('{invite}'); RAISE EXCEPTION 'closed job remained available'; EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END; END $$;") +
        f" RESET ROLE; UPDATE public.talent_roles SET status='Active' WHERE id='{job}'; " +
        actor(manager,manager_session,f"DO $$ BEGIN PERFORM public.manager_get_release('{invite}'); END $$; ROLLBACK;"))
    # These local transactions model privileged identity/scope replacement;
    # rolling back leaves each scenario independent while the trigger effects
    # and access check occur in the same transaction.
    def no_revival(changes, label):
        test = f"BEGIN; {changes} " + actor(manager,manager_session,f"""
         DO $$ BEGIN
          BEGIN PERFORM public.manager_get_release('{invite}'); RAISE EXCEPTION 'revived';
          EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
         END $$; ROLLBACK;""")
        try: sql(test)
        except RuntimeError as error: raise AssertionError(label) from error
    no_revival(f"UPDATE public.talent_roles SET owner_id='{other_owner}' WHERE id='{job}'; UPDATE public.talent_roles SET owner_id='{owner}' WHERE id='{job}';",'job owner move-away/back')
    no_revival(f"UPDATE public.talent_roles SET client_id='{uid()}' WHERE id='{job}'; UPDATE public.talent_roles SET client_id='{client}' WHERE id='{job}';",'job client move-away/back')
    no_revival(f"UPDATE talent_private.m9_grants SET client_id='{uid()}' WHERE id='{manager_grant}'; UPDATE talent_private.m9_grants SET client_id='{client}' WHERE id='{manager_grant}';",'manager grant client move-away/back')
    no_revival(f"UPDATE talent_private.m9_grants SET client_id='{uid()}' WHERE id='{owner_grant}'; UPDATE talent_private.m9_grants SET client_id='{client}' WHERE id='{owner_grant}';",'owner grant client move-away/back')
    no_revival(f"UPDATE talent_private.shortlist_releases SET snapshot=jsonb_set(snapshot,'{{temporary}}','true'::jsonb) WHERE job_id='{job}' AND version=3; UPDATE talent_private.shortlist_releases SET snapshot=snapshot-'temporary' WHERE job_id='{job}' AND version=3;",'snapshot mutation and restoration')
    no_revival(f"UPDATE talent_private.shortlist_releases SET draft_revision=draft_revision+1 WHERE job_id='{job}' AND version=3; UPDATE talent_private.shortlist_releases SET draft_revision=draft_revision-1 WHERE job_id='{job}' AND version=3;",'release metadata mutation and restoration')
    no_revival(f"UPDATE talent_private.manager_access SET state='pending' WHERE id='{invite}'; UPDATE talent_private.manager_access SET state='active' WHERE id='{invite}';",'active invitation reset')
    no_revival(f"UPDATE talent_private.manager_access SET state='revoked',revoked_request_id='{uid()}',revoked_expected_revision=2 WHERE id='{invite}'; UPDATE talent_private.manager_access SET state='active',revoked_request_id=NULL,revoked_expected_revision=NULL WHERE id='{invite}';",'revoked invitation reset')
    no_revival(f"DELETE FROM auth.users WHERE id='{manager}'; INSERT INTO auth.users(id,email_confirmed_at) VALUES('{manager}',now());",'manager account recreation')
    no_revival(f"DELETE FROM auth.users WHERE id='{owner}'; INSERT INTO auth.users(id,email_confirmed_at) VALUES('{owner}',now());",'owner account recreation')
    sql(f"BEGIN; DELETE FROM auth.users WHERE id='{manager}'; INSERT INTO auth.users(id,email_confirmed_at) VALUES('{manager}',now()); " +
        actor(owner,owner_session,f"""DO $$ DECLARE data jsonb; BEGIN
         BEGIN data:=public.manager_owner_feedback('{client}','{job}',3);
          IF data::text LIKE '%Fictional evidence%' THEN RAISE EXCEPTION 'old feedback attributed to recreated account'; END IF;
         EXCEPTION WHEN SQLSTATE 'PT404' THEN NULL; END;
        END $$; ROLLBACK;"""))
    # A registered Admin may have a matching manager grant, but the service
    # adapter cannot prove the actor's actual signed AAL and must reject use.
    admin_grant=uid(); grant(admin_grant,admin,'hiring_manager','4')
    admin_invite=uid(); create(admin_invite,admin,4,'2')
    denied(service(f"SELECT public.manager_redeem_invite('{admin_invite}',repeat('2',64),'{admin}','{admin_session}');"),'PT404','admin service actor')
    for subject,role,version in ((admin,'recruiter','NULL'),(manager,'hiring_manager','1')):
        result(actor(admin,admin_session,f"SELECT public.m9_access_grant('{uid()}','{uid()}','{subject}','{client}','{admin_job}','{role}',{version});",'aal2'))
    denied(service(f"SELECT public.manager_create_invite('{client}','{admin_job}',1,'{uid()}','{manager}',repeat('3',64),'{admin}','{admin_session}');"),'PT404','admin owner service actor')
    for paused in (False,True):
        if paused: sql('SELECT talent_private.m9_manager_pause();')
        denied(actor(admin,admin_session,f"SELECT public.m9_manager_offboarding_list('{client}','{admin_job}',1,0);",'aal1'),'PT403','admin offboarding metadata at AAL1')
        denied(actor(admin,admin_session,f"SELECT public.m9_manager_offboarding_revoke('{client}','{admin_job}','{legacy_admin_invite}',1,'{uid()}');",'aal1'),'PT403','admin offboarding revocation at AAL1')
        assert any(x['id']==legacy_admin_invite for x in result(actor(admin,admin_session,f"SELECT public.m9_manager_offboarding_list('{client}','{admin_job}',1,0);",'aal2'))['items'])
    assert result(actor(admin,admin_session,f"SELECT public.m9_manager_offboarding_revoke('{client}','{admin_job}','{legacy_admin_invite}',1,'{uid()}');",'aal2'))['state']=='revoked'
    sql('SELECT talent_private.m9_manager_activate();')
    # Historical unbound grants never acquire a role merely through later grant issuance.
    blocked('62000000-0000-4000-8000-000000000001', '60000000-0000-4000-8000-000000000001', '60000000-0000-4000-8000-000000000003')
    sql('UPDATE talent_private.m9_access_gate SET enabled=false;')
    denied(actor(manager,manager_session,f"SELECT public.manager_get_release('{invite}');"), 'PT503','disabled M9 gate')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true; SELECT talent_private.m9_manager_pause();')
    denied(actor(manager,manager_session,f"SELECT public.manager_get_release('{invite}');"), 'PT503','paused role gate')
    denied(actor(owner,owner_session,f"SELECT public.manager_list_access('{client}','{job}',3);"),'PT503','paused full metadata')
    denied(actor(owner,owner_session,f"SELECT public.manager_revoke_access('{client}','{job}','{invite}',2,'{uid()}');"),'PT503','paused full revocation')
    denied(actor(owner,owner_session,f"SELECT public.m9_manager_binding_history('{client}','{job}',3,0);"),'PT503','paused detailed history')
    owner_metadata = result(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);"))
    assert all(set(x)=={'id','state','revision'} for x in owner_metadata['items'])
    assert any(x['id']==invite for x in owner_metadata['items'])
    denied(actor(other_owner,other_owner_session,f"SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);"),'PT404','cross-owner offboarding')
    denied(f"SET ROLE anon; SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);",'42501','anonymous offboarding')
    # Pausing M9 preserves opaque offboarding only while the older manager
    # workspace gate is enabled; disabling that independent gate fails closed.
    sql('UPDATE talent_private.manager_dev_gate SET enabled=false;')
    denied(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);"),'PT503','offboarding with manager workspace disabled')
    denied(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_revoke('{client}','{job}','{invite}',2,'{uid()}');"),'PT503','offboarding revoke with manager workspace disabled')
    sql('UPDATE talent_private.manager_dev_gate SET enabled=true;')
    assert any(x['id']==invite for x in result(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);"))['items'])
    sql('SELECT talent_private.m9_manager_activate();')
    # Hold a content read until its transaction commits, and ensure that role
    # revocation waits rather than racing a verified result.
    holding = held(actor(manager,manager_session,f"BEGIN; SELECT public.manager_get_release('{invite}'); SELECT 'locked'; SELECT pg_sleep(3); COMMIT;" ).replace(f"SELECT public.manager_get_release('{invite}');",f"DO $$ BEGIN PERFORM public.manager_get_release('{invite}'); END $$;"))
    revocation = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    revocation.stdin.write(actor(admin,admin_session,f"SELECT public.m9_access_revoke('{manager_grant}','{client}','{job}',1,'{uid()}');",'aal2')); revocation.stdin.close()
    time.sleep(.5)
    assert revocation.poll() is None, 'role revocation did not serialize with content read'
    assert holding.wait(timeout=12)==0
    assert revocation.wait(timeout=12)==0, revocation.stderr.read()
    blocked(invite)
    new_manager_grant=uid(); grant(new_manager_grant,manager,'hiring_manager','3')
    blocked(invite)
    assert result(f"SELECT to_jsonb(count(*)) FROM talent_private.m9_manager_binding_events WHERE invitation_id='{invite}' AND action='scope_detached';") >= 1
    audit=result(actor(owner,owner_session,f"SELECT public.m9_manager_binding_history('{client}','{job}',3,0);"))
    assert any(e['invitation_id']==invite and e['action']=='bound' and e['actor_id']==owner for e in audit['events'])
    assert any(e['invitation_id']==invite and e['action']=='scope_detached' and e['actor_id'] is None for e in audit['events'])
    denied(actor(other_owner,other_owner_session,f"SELECT public.m9_manager_binding_history('{client}','{job}',3,0);"),'PT404','cross-owner binding audit')
    # Owner can always revoke metadata even after the manager grant disappears.
    assert result(actor(owner,owner_session,f"SELECT public.manager_revoke_access('{client}','{job}','{invite}',2,'{uid()}');"))['state']=='revoked'
    next_invite=uid(); create(next_invite,digest='1'); redeem(next_invite,digest='1')
    assert read(next_invite)['release']['version']==3
    revoke(owner_grant)
    blocked(next_invite)
    denied(actor(owner,owner_session,f"SELECT public.manager_list_access('{client}','{job}',3);"),'PT404','metadata after recruiter revocation')
    denied(actor(owner,owner_session,f"SELECT public.manager_revoke_access('{client}','{job}','{next_invite}',2,'{uid()}');"),'PT404','full revocation after recruiter revocation')
    denied(actor(owner,owner_session,f"SELECT public.m9_manager_binding_history('{client}','{job}',3,0);"),'PT404','history after recruiter revocation')
    owner_metadata = result(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);"))
    assert all(set(x)=={'id','state','revision'} for x in owner_metadata['items'])
    assert any(x['id']==next_invite for x in owner_metadata['items'])
    offboarding_request=uid()
    offboarding_sql=f"SELECT public.m9_manager_offboarding_revoke('{client}','{job}','{next_invite}',2,'{offboarding_request}');"
    offboarded=result(actor(owner,owner_session,offboarding_sql))
    assert set(offboarded)=={'id','state','revision'} and offboarded['state']=='revoked'
    assert result(actor(owner,owner_session,offboarding_sql))==offboarded
    denied(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_revoke('{client}','{job}','{next_invite}',2,'{uid()}');"),'PT409','offboarding conflict')
    new_owner_grant=uid(); grant(new_owner_grant,owner,'recruiter')
    blocked(next_invite)
    owner_after_regrant=result(actor(owner,owner_session,f"SELECT public.manager_owner_feedback('{client}','{job}',3);"))
    assert 'Fictional evidence' not in json.dumps(owner_after_regrant), 'revoked invitation feedback revived after owner-grant replacement'
    assert all(x['id']!=next_invite for x in result(actor(owner,owner_session,f"SELECT public.manager_list_access('{client}','{job}',3);"))['items'])
    assert any(x['id']==next_invite and x['state']=='revoked' for x in result(actor(owner,owner_session,f"SELECT public.m9_manager_offboarding_list('{client}','{job}',3,0);"))['items'])
    assert result(f"SELECT snapshot FROM talent_private.shortlist_releases WHERE job_id='{job}' AND version=3;")['items'][0]['assessment']['overall_score']==70
    print('PASS: default gate, latch, ACL, exact release, grant lifecycle and role-read serialization')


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
    print('PASS: fictional manager exact-role binding, lifecycle and concurrency')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
