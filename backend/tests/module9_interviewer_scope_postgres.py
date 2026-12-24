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


ROOT = Path(__file__).resolve().parents[2]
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
    # Direct table access and anonymous/service-role RPC entrypoints cannot
    # bypass the public authenticated scope guards.
    signatures = [
        'm9_interview_assign(uuid,uuid,uuid,uuid,uuid,uuid,text)',
        'm9_interview_revoke(uuid,uuid,uuid,integer,uuid)',
        'm9_interviewer_get(uuid,text)',
        'm9_interviewer_submit(uuid,uuid,integer,text,jsonb)',
        'm9_interviewer_history(uuid,text,integer)',
        'm9_interviewer_list(text,integer)',
        'm9_owner_interviewer_scores(uuid,uuid,uuid,text,integer)',
        'm9_owner_interview_assignments(uuid,uuid,uuid,text,integer)',
        'm9_owner_interview_assignment_history(uuid,uuid,uuid,text,integer)',
    ]
    for signature in signatures:
        sql(f"""DO $$ BEGIN
         IF has_function_privilege('anon','public.{signature}','EXECUTE')
          OR has_function_privilege('service_role','public.{signature}','EXECUTE')
          OR NOT has_function_privilege('authenticated','public.{signature}','EXECUTE') THEN
          RAISE EXCEPTION 'Interviewer RPC privilege mismatch'; END IF; END $$;""")
    sql("""DO $$ BEGIN
     IF has_table_privilege('authenticated','talent_private.interviews','SELECT')
      OR has_table_privilege('authenticated','talent_private.interview_versions','SELECT')
      OR has_table_privilege('authenticated','talent_private.m9_grants','SELECT')
      OR has_table_privilege('anon','talent_private.m9_interview_sources','SELECT')
      OR has_table_privilege('authenticated','talent_private.m9_interview_sources','SELECT')
      OR has_table_privilege('service_role','talent_private.m9_interview_sources','UPDATE')
      OR has_table_privilege('authenticated','talent_private.m9_interview_assignments','SELECT')
      OR has_table_privilege('authenticated','talent_private.m9_interviewer_scores','INSERT')
      OR has_table_privilege('authenticated','talent_private.m9_interviewer_events','SELECT')
      OR has_table_privilege('authenticated','talent_private.m9_interviewer_dev_gate','UPDATE')
      OR has_table_privilege('service_role','talent_private.m9_grants','UPDATE') THEN
      RAISE EXCEPTION 'Private interview or grant table exposure'; END IF; END $$;""")

    owner_grant = '30000000-0000-4000-8000-000000000001'
    interviewer_grant = '30000000-0000-4000-8000-000000000002'
    other_grant = '30000000-0000-4000-8000-000000000003'
    assignment = '30000000-0000-4000-8000-000000000004'
    other_assignment = '30000000-0000-4000-8000-000000000005'
    assign_request = '30000000-0000-4000-8000-000000000006'
    score_request = '30000000-0000-4000-8000-000000000007'
    revoke_request = '30000000-0000-4000-8000-000000000008'

    def grant(gid, req, subject, role, cid=client, jid=job):
        return (f"SELECT public.m9_access_grant('{gid}','{req}','{subject}','{cid}',"
                f"'{jid}','{role}',NULL);")

    def assign(aid, req, iid, gid, kind='apply', cid=client, jid=job):
        return f"SELECT public.m9_interview_assign('{aid}','{req}','{cid}','{jid}','{iid}','{gid}','{kind}');"

    def get(aid=assignment, kind='apply'):
        return f"SELECT public.m9_interviewer_get('{aid}','{kind}');"

    def listing(kind='apply', offset=0):
        return f"SELECT public.m9_interviewer_list('{kind}',{offset});"

    def history(aid=assignment, kind='apply', offset=0):
        return f"SELECT public.m9_interviewer_history('{aid}','{kind}',{offset});"

    def scores(kind='apply', offset=0, iid=interview):
        return f"SELECT public.m9_owner_interviewer_scores('{client}','{job}','{iid}','{kind}',{offset});"

    def assignments(kind='apply', offset=0, iid=interview):
        return f"SELECT public.m9_owner_interview_assignments('{client}','{job}','{iid}','{kind}',{offset});"

    def audit(kind='apply', offset=0, iid=interview):
        return f"SELECT public.m9_owner_interview_assignment_history('{client}','{job}','{iid}','{kind}',{offset});"

    def submit(req, revision, evaluations, aid=assignment, kind='apply'):
        return f"SELECT public.m9_interviewer_submit('{aid}','{req}',{revision},'{kind}',{js(evaluations)});"

    def revoke(aid, req):
        return f"SELECT public.m9_interview_revoke('{aid}','{client}','{job}',1,'{req}');"

    evals = [{'competency_name': 'SQL', 'rating': 4,
              'evidence': 'Fictional evidence.', 'note': 'Fictional note.'}]

    # No new access works until its separate private gate is explicitly on.
    denied("SET ROLE anon; SELECT public.m9_interviewer_list('apply',0);", '42501')
    denied("SET ROLE service_role; SELECT public.m9_interviewer_list('apply',0);", '42501')
    denied(actor(owner, owner_session, assign(assignment, assign_request, interview, interviewer_grant)), 'PT503')
    denied(actor(interviewer, interviewer_session, get()), 'PT503')
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); "
        "UPDATE talent_private.m9_access_gate SET enabled=true; "
        "UPDATE talent_private.m9_interviewer_dev_gate SET enabled=true;")
    # Exact confirmed account and job role grants; metadata cannot substitute.
    for gid, uid, role in ((owner_grant, owner, 'recruiter'),
                           (interviewer_grant, interviewer, 'interviewer'),
                           (other_grant, other, 'interviewer')):
        sql(actor(admin, admin_session, grant(gid, str(uuid4()), uid, role), 'aal2'))
    denied(actor(owner, owner_session,
                 assign(str(uuid4()), str(uuid4()), legacy_interview, interviewer_grant)), 'PT404')
    # A privileged edit to any interview scope field permanently invalidates
    # its original captured source and current assignment, even if restored.
    alternate_job = '90000000-0000-4000-8000-000000000010'
    sql(f"INSERT INTO public.talent_roles SELECT '{alternate_job}',client_id,owner_id,status,competency_revision,"
        f"competency_framework,competency_approved_at,competency_approved_by FROM public.talent_roles WHERE id='{job}';")
    scope_guide = [
        {'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
        {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'},
    ]
    for index, (field, alternate, original) in enumerate((
        ('client_id', '90000000-0000-4000-8000-000000000001', client),
        ('job_id', alternate_job, job),
        ('owner_id', other, owner),
        ('candidate_kind', 'hunt', 'apply'),
        ('candidate_id', '90000000-0000-4000-8000-000000000002', applicant),
    ), start=100):
        scoped_interview = f'50000000-0000-4000-8000-{index:012}'
        scoped_assignment = f'60000000-0000-4000-8000-{index:012}'
        sql(actor(owner, owner_session,
            f"SELECT public.create_interview('{client}','{job}','{scoped_interview}','apply','{applicant}',"
            f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(scope_guide)});"))
        result(actor(owner, owner_session, assign(scoped_assignment, str(uuid4()), scoped_interview, interviewer_grant)))
        sql(f"UPDATE talent_private.interviews SET {field}={literal(alternate)} WHERE id='{scoped_interview}'; "
            f"UPDATE talent_private.interviews SET {field}={literal(original)} WHERE id='{scoped_interview}';")
        denied(actor(interviewer, interviewer_session, get(scoped_assignment)), 'PT404')
        denied(actor(owner, owner_session, assign(str(uuid4()), str(uuid4()), scoped_interview, interviewer_grant)), 'PT404')
        assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
                   f"WHERE assignment_id='{scoped_assignment}' AND action='scope_detached';").stdout.strip() == 't'
    # A source deleted and re-created before any assignment is not the same
    # captured candidate incarnation, even if the UUID is reused.
    before_candidate = '30000000-0000-4000-8000-000000000030'
    before_interview = '30000000-0000-4000-8000-000000000031'
    before_assignment = '30000000-0000-4000-8000-000000000032'
    guide_before = [
        {'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
        {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'},
    ]
    sql(f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{before_candidate}','{job}',1,'[]');")
    sql(actor(owner, owner_session,
        f"SELECT public.create_interview('{client}','{job}','{before_interview}','apply','{before_candidate}',"
        f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide_before)});"))
    sql(f"DELETE FROM public.talent_applications WHERE id='{before_candidate}'; "
        f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{before_candidate}','{job}',1,'[]');")
    denied(actor(owner, owner_session, assign(before_assignment, str(uuid4()), before_interview, interviewer_grant)), 'PT404')
    assert sql(f"SELECT count(*) FROM talent_private.m9_interview_assignments WHERE id='{before_assignment}';").stdout.strip() == '0'
    # Moving the candidate to a different job and back must invalidate both
    # an unassigned captured interview and an existing delegated assignment.
    for index, assigned in ((60, False), (63, True)):
        cid = f'30000000-0000-4000-8000-{index:012}'
        iid = f'30000000-0000-4000-8000-{index + 1:012}'
        aid = f'30000000-0000-4000-8000-{index + 2:012}'
        sql(f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{cid}','{job}',1,'[]');")
        sql(actor(owner, owner_session,
            f"SELECT public.create_interview('{client}','{job}','{iid}','apply','{cid}',"
            f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide_before)});"))
        if assigned:
            result(actor(owner, owner_session, assign(aid, str(uuid4()), iid, interviewer_grant)))
        sql(f"UPDATE public.talent_applications SET job_id='{alternate_job}' WHERE id='{cid}'; "
            f"UPDATE public.talent_applications SET job_id='{job}' WHERE id='{cid}';")
        denied(actor(owner, owner_session, assign(str(uuid4()), str(uuid4()), iid, interviewer_grant)), 'PT404')
        if assigned:
            denied(actor(interviewer, interviewer_session, get(aid)), 'PT404')
            assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
                       f"WHERE assignment_id='{aid}' AND action='scope_detached';").stdout.strip() == 't'
    denied(actor(other, other_session, assign(assignment, assign_request, interview, interviewer_grant)), 'PT404')
    denied(actor(owner, owner_session, assign(assignment, assign_request, interview, interviewer_grant,
                                             cid='90000000-0000-4000-8000-000000000001')), 'PT404')
    denied(actor(owner, owner_session, assign(assignment, assign_request, interview, interviewer_grant,
                                             kind='hunt')), 'PT503')
    created = result(actor(owner, owner_session, assign(assignment, assign_request, interview, interviewer_grant)))
    assert created['id'] == assignment and created['interviewer_id'] == interviewer
    assert created['client_id'] == client and created['job_id'] == job
    assert created['interview_id'] == interview and created['grant_id'] == interviewer_grant
    assert created['candidate_kind'] == 'apply' and created['state'] == 'active'
    assert result(actor(owner, owner_session, assign(assignment, assign_request, interview, interviewer_grant))) == created
    denied(actor(owner, owner_session, assign(assignment, assign_request, interview_other, interviewer_grant)), 'PT409')
    result(actor(owner, owner_session, assign(other_assignment, str(uuid4()), interview_other, other_grant)))
    unknown = '90000000-0000-4000-8000-000000000099'
    # Disabled and unauthorized callers cannot use distinct error classes to
    # enumerate a real assignment ID versus an unknown one.
    sql('UPDATE talent_private.m9_interviewer_dev_gate SET enabled=false;')
    for item in (assignment, unknown):
        denied(actor(owner, owner_session, revoke(item, str(uuid4()))), 'PT503')
        denied(actor(interviewer, interviewer_session, get(item)), 'PT503')
    sql('UPDATE talent_private.m9_interviewer_dev_gate SET enabled=true;')
    for item in (assignment, unknown):
        denied(actor(other, other_session, revoke(item, str(uuid4()))), 'PT404')
        denied(actor(admin, admin_session, get(item), 'aal1'), 'PT403')
    assert {item['id'] for item in result(actor(owner, owner_session, assignments()))['items']} == {assignment}
    events = result(actor(owner, owner_session, audit()))['events']
    assert len(events) == 1 and events[0]['action'] == 'assigned' and events[0]['actor_id'] == owner
    denied(actor(other, other_session, assignments()), 'PT404')
    denied(actor(other, other_session, audit()), 'PT404')

    # Assignment IDs are exact-interview capabilities only when the current
    # signed actor, original role grant, job and source are also valid.
    denied(actor(other, other_session, get()), 'PT404')
    denied(actor(interviewer, interviewer_session, get(other_assignment)), 'PT404')
    denied(actor(interviewer, interviewer_session, get(kind='hunt')), 'PT503')
    denied(actor(interviewer, interviewer_session, history(kind='hunt')), 'PT503')
    denied(actor(interviewer, interviewer_session, submit(score_request, 0, evals, kind='hunt')), 'PT503')
    view = result(actor(interviewer, interviewer_session, get()))
    assert set(view) == {'assignment', 'interview', 'scorecard'}
    assert view['scorecard'] is None
    assert set(view['interview']) == {'id', 'candidate_kind', 'candidate_id', 'status', 'scheduled_at',
                                      'duration_minutes', 'questions', 'framework_revision', 'framework',
                                      'framework_approved_at', 'framework_approved_by'}
    assert view['interview']['id'] == interview
    assert {item['id'] for item in result(actor(interviewer, interviewer_session, listing()))['items']} == {assignment}
    assert result(actor(interviewer, interviewer_session, history()))['items'] == []

    # One unavailable owner's assignment must not hide a different valid job
    # in the same interviewer's list, including concurrent revocation.
    owner2 = '40000000-0000-4000-8000-000000000001'
    owner2_session = '40000000-0000-4000-8000-000000000002'
    client2 = '40000000-0000-4000-8000-000000000003'
    job2 = '40000000-0000-4000-8000-000000000004'
    applicant2 = '40000000-0000-4000-8000-000000000005'
    interview2 = '40000000-0000-4000-8000-000000000006'
    owner2_grant = '40000000-0000-4000-8000-000000000007'
    interviewer2_grant = '40000000-0000-4000-8000-000000000008'
    assignment2 = '40000000-0000-4000-8000-000000000009'
    guide2 = [
        {'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
        {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'},
    ]
    sql(f"INSERT INTO auth.users(id,email_confirmed_at) VALUES('{owner2}',now()); "
        f"INSERT INTO auth.sessions(id,user_id) VALUES('{owner2_session}','{owner2}'); "
        f"INSERT INTO public.talent_roles SELECT '{job2}','{client2}','{owner2}',status,competency_revision,"
        f"competency_framework,now(),'{owner2}' FROM public.talent_roles WHERE id='{job}'; "
        f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{applicant2}','{job2}',1,'[]');")
    sql(actor(owner2, owner2_session,
        f"SELECT public.create_interview('{client2}','{job2}','{interview2}','apply','{applicant2}',"
        f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide2)});"))
    sql(actor(admin, admin_session, grant(owner2_grant, str(uuid4()), owner2, 'recruiter', client2, job2), 'aal2'))
    sql(actor(admin, admin_session, grant(interviewer2_grant, str(uuid4()), interviewer, 'interviewer', client2, job2), 'aal2'))
    result(actor(owner2, owner2_session, assign(assignment2, str(uuid4()), interview2, interviewer2_grant, cid=client2, jid=job2)))
    assert {item['id'] for item in result(actor(interviewer, interviewer_session, listing()))['items']} == {assignment, assignment2}
    sql(f"UPDATE auth.users SET banned_until=clock_timestamp()+interval '1 hour' WHERE id='{owner2}';")
    assert {item['id'] for item in result(actor(interviewer, interviewer_session, listing()))['items']} == {assignment}
    sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{owner2}';")
    assert {item['id'] for item in result(actor(interviewer, interviewer_session, listing()))['items']} == {assignment, assignment2}
    revoker = held(actor(owner2, owner2_session,
        f"BEGIN; DO $$ BEGIN PERFORM public.m9_interview_revoke('{assignment2}','{client2}','{job2}',1,'{str(uuid4())}'); END $$; "
        "SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    concurrent_list = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    concurrent_list.stdin.write(actor(interviewer, interviewer_session, listing()) + '\n')
    concurrent_list.stdin.close()
    if revoker.wait(timeout=20) != 0 or concurrent_list.wait(timeout=20) != 0:
        raise AssertionError('Concurrent revocation unexpectedly failed the assignment list.')
    concurrent_items = json.loads(concurrent_list.stdout.read().strip())['items']
    assert {item['id'] for item in concurrent_items} == {assignment}

    # Deleting an interviewer and recreating the same user UUID must not
    # attribute an earlier person's score to the replacement account.
    deleted_user = '40000000-0000-4000-8000-000000000010'
    deleted_session = '40000000-0000-4000-8000-000000000011'
    replacement_session = '40000000-0000-4000-8000-000000000012'
    deleted_grant = '40000000-0000-4000-8000-000000000013'
    replacement_grant = '40000000-0000-4000-8000-000000000014'
    deleted_assignment = '40000000-0000-4000-8000-000000000015'
    replacement_assignment = '40000000-0000-4000-8000-000000000016'
    deleted_interview = '40000000-0000-4000-8000-000000000017'
    sql(f"INSERT INTO auth.users(id,email_confirmed_at) VALUES('{deleted_user}',now()); "
        f"INSERT INTO auth.sessions(id,user_id) VALUES('{deleted_session}','{deleted_user}');")
    sql(actor(admin, admin_session, grant(deleted_grant, str(uuid4()), deleted_user, 'interviewer'), 'aal2'))
    sql(actor(owner, owner_session,
        f"SELECT public.create_interview('{client}','{job}','{deleted_interview}','apply','{applicant}',"
        f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide2)});"))
    result(actor(owner, owner_session, assign(deleted_assignment, str(uuid4()), deleted_interview, deleted_grant)))
    result(actor(deleted_user, deleted_session, submit(str(uuid4()), 0, evals, aid=deleted_assignment)))
    assert len(result(actor(owner, owner_session, scores(iid=deleted_interview)))['items']) == 1
    score_read = scores(iid=deleted_interview)[7:-1]
    active_read = held(actor(owner, owner_session,
        f"BEGIN; DO $$ BEGIN PERFORM {score_read}; END $$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    hard_delete = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    hard_delete.stdin.write(f"DELETE FROM auth.users WHERE id='{deleted_user}';\n")
    hard_delete.stdin.close()
    time.sleep(.5)
    if hard_delete.poll() is not None:
        raise AssertionError('Interviewer hard-delete did not wait for owner score read.')
    if active_read.wait(timeout=20) != 0 or hard_delete.wait(timeout=20) != 0:
        raise AssertionError('Concurrent owner score read and interviewer hard-delete failed.')
    sql(f"DELETE FROM auth.sessions WHERE id='{deleted_session}'; "
        f"INSERT INTO auth.users(id,email_confirmed_at) VALUES('{deleted_user}',now()); "
        f"INSERT INTO auth.sessions(id,user_id) VALUES('{replacement_session}','{deleted_user}');")
    sql(actor(admin, admin_session, grant(replacement_grant, str(uuid4()), deleted_user, 'interviewer'), 'aal2'))
    denied(actor(deleted_user, replacement_session, get(deleted_assignment)), 'PT404')
    assert result(actor(owner, owner_session, scores(iid=deleted_interview)))['items'] == []
    assert any(item['id'] == deleted_assignment and item['state'] == 'scope_unavailable'
               for item in result(actor(owner, owner_session, assignments(iid=deleted_interview)))['items'])
    result(actor(owner, owner_session, revoke(deleted_assignment, str(uuid4()))))
    result(actor(owner, owner_session, assign(replacement_assignment, str(uuid4()), deleted_interview, replacement_grant)))
    result(actor(deleted_user, replacement_session, get(replacement_assignment)))

    # Ratings are the 1–5 interviewer rubric with explicit evidence, kept
    # separate from all existing recruiter and original AI score records.
    for bad in ([], [{**evals[0], 'rating': 0}], [{**evals[0], 'rating': 6}],
                [{**evals[0], 'rating': True}], [{**evals[0], 'rating': 3.5}],
                [{**evals[0], 'rating': '4'}], [{**evals[0], 'rating': None}],
                [{**evals[0], 'evidence': ''}], [{**evals[0], 'competency_name': 'Other'}],
                [{**evals[0], 'evidence': '\u202e'}], evals + evals,
                [{**evals[0], 'extra': 'unexpected'}], {}):
        denied(actor(interviewer, interviewer_session, submit(str(uuid4()), 0, bad)), 'PT422')
    saved = result(actor(interviewer, interviewer_session, submit(score_request, 0, evals)))
    assert saved['assignment_id'] == assignment and saved['interview_id'] == interview
    assert saved['revision'] == 1 and saved['actor_id'] == interviewer and saved['evaluations'] == evals
    # The second captured competency is intentionally omitted; it must stay
    # unavailable rather than receiving an invented rating.
    assert all(item['competency_name'] != 'Systems' for item in saved['evaluations'])
    assert result(actor(interviewer, interviewer_session, submit(score_request, 0, evals))) == saved
    denied(actor(interviewer, interviewer_session,
                 submit(score_request, 0, [{**evals[0], 'rating': 3}])), 'PT409')
    denied(actor(interviewer, interviewer_session, submit(str(uuid4()), 0, evals)), 'PT409')
    assert result(actor(interviewer, interviewer_session, get()))['scorecard'] == saved
    assert len(result(actor(interviewer, interviewer_session, history()))['items']) == 1
    assert len(result(actor(owner, owner_session, scores()))['items']) == 1
    events = result(actor(owner, owner_session, audit()))['events']
    assert any(event['action'] == 'score_submitted' and event['actor_id'] == interviewer for event in events)
    denied(actor(other, other_session, scores()), 'PT404')
    assert sql(f"SELECT evaluations::text FROM talent_private.interviews WHERE id='{interview}';").stdout.strip() == '[]'

    # Simultaneous edits of one revision must produce exactly one new version;
    # the other editor observes a conflict rather than overwriting it.
    editors = [subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(2)]
    for index, process in enumerate(editors):
        changed = [{**evals[0], 'rating': 3 + index}]
        process.stdin.write(actor(interviewer, interviewer_session, submit(str(uuid4()), 1, changed)) + '\n')
        process.stdin.close()
    for process in editors:
        process.wait(timeout=30)
    if sum(process.returncode == 0 for process in editors) != 1:
        raise AssertionError('Concurrent score updates did not serialize.')
    loser = next(process for process in editors if process.returncode != 0)
    if 'PT409' not in loser.stderr.read():
        raise AssertionError('The stale concurrent score update did not report a conflict.')
    assert len(result(actor(interviewer, interviewer_session, history()))['items']) == 2

    # Account/session or original role revocation immediately blocks future
    # statements, irrespective of a previously issued assignment ID.
    sql(f"UPDATE auth.users SET banned_until=clock_timestamp()+interval '1 hour' WHERE id='{interviewer}';")
    denied(actor(interviewer, interviewer_session, get()), 'PT401')
    sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{interviewer}'; "
        f"UPDATE auth.sessions SET not_after=clock_timestamp()-interval '1 second' WHERE id='{interviewer_session}';")
    denied(actor(interviewer, interviewer_session, get()), 'PT401')
    sql(f"UPDATE auth.sessions SET not_after=NULL WHERE id='{interviewer_session}';")
    sql(f"DELETE FROM auth.sessions WHERE id='{interviewer_session}';")
    denied(actor(interviewer, interviewer_session, get()), 'PT401')
    sql(f"INSERT INTO auth.sessions(id,user_id) VALUES('{interviewer_session}','{interviewer}');")
    sql(f"UPDATE auth.users SET deleted_at=clock_timestamp() WHERE id='{interviewer}';")
    denied(actor(interviewer, interviewer_session, get()), 'PT401')
    sql(f"UPDATE auth.users SET deleted_at=NULL WHERE id='{interviewer}';")
    sql(f"UPDATE public.talent_roles SET status='Draft' WHERE id='{job}';")
    denied(actor(interviewer, interviewer_session, get()), 'PT404')
    sql(f"UPDATE public.talent_roles SET status='Active' WHERE id='{job}';")

    # Grant revocation cannot pass an in-flight authorized score submission.
    # Once it commits, the exact old assignment remains unavailable even if a
    # fresh grant is later issued to the same session and interviewer.
    other_submit = submit(str(uuid4()), 0, evals, aid=other_assignment)[7:-1]
    reader = held(actor(other, other_session, f"BEGIN; DO $$ BEGIN PERFORM {other_submit}; END $$; "
                        "SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    grant_revoke = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    grant_revoke.stdin.write(actor(admin, admin_session,
        f"SELECT public.m9_access_revoke('{other_grant}','{client}','{job}',1,'{str(uuid4())}');", 'aal2') + '\n')
    grant_revoke.stdin.close()
    time.sleep(.5)
    if grant_revoke.poll() is not None:
        raise AssertionError('Grant revocation did not wait for the authorized read.')
    if reader.wait(timeout=20) != 0 or grant_revoke.wait(timeout=20) != 0:
        raise AssertionError('Concurrent grant revocation failed.')
    denied(actor(other, other_session, get(other_assignment)), 'PT404')
    renewed_other_grant = '30000000-0000-4000-8000-000000000014'
    sql(actor(admin, admin_session, grant(renewed_other_grant, str(uuid4()), other, 'interviewer'), 'aal2'))
    denied(actor(other, other_session, get(other_assignment)), 'PT404')

    # Owner revocation serializes with the assigned interviewer's submission.
    temporary_assignment = '30000000-0000-4000-8000-000000000015'
    result(actor(owner, owner_session, assign(temporary_assignment, str(uuid4()), interview_other, interviewer_grant)))
    temp_submit = submit(str(uuid4()), 0, evals, aid=temporary_assignment)[7:-1]
    pending_submit = held(actor(interviewer, interviewer_session,
        f"BEGIN; DO $$ BEGIN PERFORM {temp_submit}; END $$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    assignment_revoke = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assignment_revoke.stdin.write(actor(owner, owner_session, revoke(temporary_assignment, str(uuid4()))) + '\n')
    assignment_revoke.stdin.close()
    time.sleep(.5)
    if assignment_revoke.poll() is not None:
        raise AssertionError('Owner revocation did not wait for score submission.')
    if pending_submit.wait(timeout=20) != 0 or assignment_revoke.wait(timeout=20) != 0:
        raise AssertionError('Concurrent owner revocation failed.')
    denied(actor(interviewer, interviewer_session, get(temporary_assignment)), 'PT404')

    # An owner ban also serializes with an in-flight submission and blocks
    # future access once committed; no queued score appears after the ban.
    owner_ban_submit = submit(str(uuid4()), 2, evals)[7:-1]
    pending_submit = held(actor(interviewer, interviewer_session,
        f"BEGIN; DO $$ BEGIN PERFORM {owner_ban_submit}; END $$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    owner_ban = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    owner_ban.stdin.write(f"UPDATE auth.users SET banned_until=clock_timestamp()+interval '1 hour' WHERE id='{owner}';\n")
    owner_ban.stdin.close()
    time.sleep(.5)
    if owner_ban.poll() is not None:
        raise AssertionError('Owner ban did not wait for score submission.')
    if pending_submit.wait(timeout=20) != 0 or owner_ban.wait(timeout=20) != 0:
        raise AssertionError('Concurrent owner ban failed.')
    denied(actor(interviewer, interviewer_session, get()), 'PT404')
    sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{owner}';")

    # Cancellation cannot commit ahead of an in-flight submission. Once it
    # commits, the interviewer loses content access, while the owner may still
    # inspect the existing source's attributed human score history.
    cancel_assignment = '30000000-0000-4000-8000-000000000016'
    result(actor(owner, owner_session, assign(cancel_assignment, str(uuid4()), interview_other, interviewer_grant)))
    cancel_submit = submit(str(uuid4()), 0, evals, aid=cancel_assignment)[7:-1]
    pending_submit = held(actor(interviewer, interviewer_session,
        f"BEGIN; DO $$ BEGIN PERFORM {cancel_submit}; END $$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    cancel_other = (f"SELECT public.update_interview('{client}','{job}','{interview_other}',1,'{str(uuid4())}',"
                    "'cancelled','2026-12-30T10:00:00Z',60,'Fictional interviewer','', '[]'::jsonb,'[]'::jsonb);")
    cancellation = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    cancellation.stdin.write(actor(owner, owner_session, cancel_other) + '\n')
    cancellation.stdin.close()
    time.sleep(.5)
    if cancellation.poll() is not None:
        raise AssertionError('Cancellation did not wait for score submission.')
    if pending_submit.wait(timeout=20) != 0 or cancellation.wait(timeout=20) != 0:
        raise AssertionError('Concurrent interview cancellation failed.')
    denied(actor(interviewer, interviewer_session, get(cancel_assignment)), 'PT404')
    assert len(result(actor(owner, owner_session, scores(iid=interview_other)))['items']) >= 1
    sql(f"UPDATE talent_private.interviews SET status='scheduled' WHERE id='{interview_other}';")
    denied(actor(interviewer, interviewer_session, get(cancel_assignment)), 'PT404')
    denied(actor(owner, owner_session,
                 assign(str(uuid4()), str(uuid4()), interview_other, interviewer_grant)), 'PT409', 'cancelled-then-reset-assignment')

    # The underlying source is not just a reusable UUID. If deletion is
    # permitted by the surrounding schema, reinserting the same candidate ID
    # must not resurrect the detached assignment or its access.
    extra_applicant = '30000000-0000-4000-8000-000000000020'
    extra_interview = '30000000-0000-4000-8000-000000000021'
    extra_assignment = '30000000-0000-4000-8000-000000000022'
    sql(f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{extra_applicant}','{job}',1,'[]');")
    guide = [
        {'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
        {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'},
    ]
    create_extra = (f"SELECT public.create_interview('{client}','{job}','{extra_interview}','apply','{extra_applicant}',"
                    f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
    sql(actor(owner, owner_session, create_extra))
    result(actor(owner, owner_session, assign(extra_assignment, str(uuid4()), extra_interview, interviewer_grant)))
    result(actor(interviewer, interviewer_session, get(extra_assignment)))
    sql(f"DELETE FROM public.talent_applications WHERE id='{extra_applicant}'; "
        f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{extra_applicant}','{job}',1,'[]');")
    denied(actor(interviewer, interviewer_session, get(extra_assignment)), 'PT404')
    assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
               f"WHERE assignment_id='{extra_assignment}' AND action='scope_detached';").stdout.strip() == 't'

    # HUNT source gates are checked before viewing or submitting, but the
    # owner may revoke the assignment after HUNT content is disabled.
    hunt_assignment = '30000000-0000-4000-8000-000000000009'
    sql(f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) "
        f"VALUES('{hunt_candidate}','{job}','Fictional source'); "
        "UPDATE talent_private.assessment_dev_gate SET enabled=true; "
        "UPDATE talent_private.interview_dev_gate SET hunt_enabled=true;")
    guide = [
        {'id': question, 'competency_name': 'SQL', 'question': 'Describe a fictional SQL exercise.'},
        {'id': question_other, 'competency_name': 'Systems', 'question': 'Describe a fictional systems exercise.'},
    ]
    before_hunt = '30000000-0000-4000-8000-000000000033'
    before_hunt_interview = '30000000-0000-4000-8000-000000000034'
    before_hunt_assignment = '30000000-0000-4000-8000-000000000035'
    sql(f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{before_hunt}','{job}','Fictional source');")
    sql(actor(owner, owner_session,
        f"SELECT public.create_interview('{client}','{job}','{before_hunt_interview}','hunt','{before_hunt}',"
        f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});"))
    sql(f"DELETE FROM public.talent_hunt_candidates WHERE id='{before_hunt}'; "
        f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{before_hunt}','{job}','Fictional replacement');")
    denied(actor(owner, owner_session,
                 assign(before_hunt_assignment, str(uuid4()), before_hunt_interview, interviewer_grant, kind='hunt')), 'PT404')
    assert sql(f"SELECT count(*) FROM talent_private.m9_interview_assignments WHERE id='{before_hunt_assignment}';").stdout.strip() == '0'
    for index, assigned in ((70, False), (73, True)):
        cid = f'30000000-0000-4000-8000-{index:012}'
        iid = f'30000000-0000-4000-8000-{index + 1:012}'
        aid = f'30000000-0000-4000-8000-{index + 2:012}'
        sql(f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{cid}','{job}','Fictional source');")
        sql(actor(owner, owner_session,
            f"SELECT public.create_interview('{client}','{job}','{iid}','hunt','{cid}',"
            f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});"))
        if assigned:
            result(actor(owner, owner_session, assign(aid, str(uuid4()), iid, interviewer_grant, kind='hunt')))
        sql(f"UPDATE public.talent_hunt_candidates SET job_id='{alternate_job}' WHERE id='{cid}'; "
            f"UPDATE public.talent_hunt_candidates SET job_id='{job}' WHERE id='{cid}';")
        denied(actor(owner, owner_session, assign(str(uuid4()), str(uuid4()), iid, interviewer_grant, kind='hunt')), 'PT404')
        if assigned:
            denied(actor(interviewer, interviewer_session, get(aid, kind='hunt')), 'PT404')
            assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
                       f"WHERE assignment_id='{aid}' AND action='scope_detached';").stdout.strip() == 't'
    create_hunt = (f"SELECT public.create_interview('{client}','{job}','{hunt_interview}','hunt','{hunt_candidate}',"
                   f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
    sql(actor(owner, owner_session, create_hunt))
    result(actor(owner, owner_session, assign(hunt_assignment, str(uuid4()), hunt_interview, interviewer_grant, kind='hunt')))
    result(actor(interviewer, interviewer_session, get(hunt_assignment, kind='hunt')))
    extra_hunt = '30000000-0000-4000-8000-000000000023'
    extra_hunt_interview = '30000000-0000-4000-8000-000000000024'
    extra_hunt_assignment = '30000000-0000-4000-8000-000000000025'
    sql(f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{extra_hunt}','{job}','Fictional source');")
    create_hunt_extra = (f"SELECT public.create_interview('{client}','{job}','{extra_hunt_interview}','hunt','{extra_hunt}',"
                         f"1,'2026-12-30T10:00:00Z',60,'Fictional interviewer',{js(guide)});")
    sql(actor(owner, owner_session, create_hunt_extra))
    result(actor(owner, owner_session, assign(extra_hunt_assignment, str(uuid4()), extra_hunt_interview, interviewer_grant, kind='hunt')))
    sql(f"DELETE FROM public.talent_hunt_candidates WHERE id='{extra_hunt}'; "
        f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{extra_hunt}','{job}','Fictional replacement');")
    denied(actor(interviewer, interviewer_session, get(extra_hunt_assignment, kind='hunt')), 'PT404')
    assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
               f"WHERE assignment_id='{extra_hunt_assignment}' AND action='scope_detached';").stdout.strip() == 't'
    sql('UPDATE talent_private.interview_dev_gate SET hunt_enabled=false;')
    denied(actor(interviewer, interviewer_session, get(hunt_assignment, kind='hunt')), 'PT503')
    denied(actor(interviewer, interviewer_session, submit(str(uuid4()), 0, evals, aid=hunt_assignment, kind='apply')), 'PT404')
    assert len(result(actor(owner, owner_session, assignments(kind='hunt', iid=hunt_interview)))['items']) == 1
    assert len(result(actor(owner, owner_session, audit(kind='hunt', iid=hunt_interview)))['events']) == 1
    denied(actor(owner, owner_session, assignments(kind='apply', iid=hunt_interview)), 'PT404')
    denied(actor(owner, owner_session, audit(kind='apply', iid=hunt_interview)), 'PT404')
    assert result(actor(owner, owner_session, revoke(hunt_assignment, str(uuid4()))))['state'] == 'revoked'

    # Assignment revocation remains available with the general interview gate
    # closed; it is idempotent for the same request and blocks later access.
    sql('UPDATE talent_private.interview_dev_gate SET enabled=false;')
    assert len(result(actor(owner, owner_session, assignments()))['items']) == 1
    assert result(actor(owner, owner_session, audit()))['events']
    denied(actor(owner, owner_session, scores()), 'PT503')
    revoked = result(actor(owner, owner_session, revoke(assignment, revoke_request)))
    assert revoked['state'] == 'revoked'
    assert result(actor(owner, owner_session, revoke(assignment, revoke_request))) == revoked
    sql('UPDATE talent_private.interview_dev_gate SET enabled=true;')
    denied(actor(interviewer, interviewer_session, get()), 'PT404')
    denied(actor(interviewer, interviewer_session, submit(score_request, 0, evals)), 'PT404')
    assert result(actor(owner, owner_session, assign(assignment, assign_request, interview, interviewer_grant))) == revoked

    # Revoking and reissuing the recruiter's original job grant must not
    # revive access or reveal score contents from assignments bound to it.
    old_owner_assignment = '30000000-0000-4000-8000-000000000026'
    renewed_owner_grant = '30000000-0000-4000-8000-000000000027'
    result(actor(owner, owner_session, assign(old_owner_assignment, str(uuid4()), interview, interviewer_grant)))
    owner_grant_submit = submit(str(uuid4()), 0, evals, aid=old_owner_assignment)[7:-1]
    pending_submit = held(actor(interviewer, interviewer_session,
        f"BEGIN; DO $$ BEGIN PERFORM {owner_grant_submit}; END $$; SELECT 'locked'; SELECT pg_sleep(4); COMMIT;"))
    owner_grant_revoke = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    owner_grant_revoke.stdin.write(actor(admin, admin_session,
        f"SELECT public.m9_access_revoke('{owner_grant}','{client}','{job}',1,'{str(uuid4())}');", 'aal2') + '\n')
    owner_grant_revoke.stdin.close()
    time.sleep(.5)
    if owner_grant_revoke.poll() is not None:
        raise AssertionError('Owner grant revocation did not wait for score submission.')
    if pending_submit.wait(timeout=20) != 0 or owner_grant_revoke.wait(timeout=20) != 0:
        raise AssertionError('Concurrent owner grant revocation failed.')
    denied(actor(interviewer, interviewer_session, get(old_owner_assignment)), 'PT404')
    sql(actor(admin, admin_session, grant(renewed_owner_grant, str(uuid4()), owner, 'recruiter'), 'aal2'))
    denied(actor(interviewer, interviewer_session, get(old_owner_assignment)), 'PT404')
    old_scores = result(actor(owner, owner_session, scores()))['items']
    assert all(item['assignment_id'] != old_owner_assignment for item in old_scores)
    assert all(item['assignment_id'] != assignment for item in old_scores)
    old_metadata = result(actor(owner, owner_session, assignments()))['items']
    assert any(item['id'] == old_owner_assignment and item['state'] == 'scope_unavailable' for item in old_metadata)
    assert any(item['id'] == assignment and item['state'] == 'revoked' for item in old_metadata)
    assert any(event['assignment_id'] == assignment and event['action'] == 'revoked'
               for event in result(actor(owner, owner_session, audit()))['events'])
    assert any(event['assignment_id'] == assignment and event['action'] == 'scope_detached'
               for event in result(actor(owner, owner_session, audit()))['events'])
    assert result(actor(owner, owner_session, revoke(old_owner_assignment, str(uuid4()))))['state'] == 'revoked'

    # A job moving to another client and back must not resurrect the original
    # job-scoped role grant or an assignment that depended on that grant.
    detached_assignment = '30000000-0000-4000-8000-000000000010'
    result(actor(owner, owner_session, assign(detached_assignment, str(uuid4()), interview, interviewer_grant)))
    result(actor(interviewer, interviewer_session, get(detached_assignment)))
    sql(f"UPDATE public.talent_roles SET client_id='90000000-0000-4000-8000-000000000001' WHERE id='{job}'; "
        f"UPDATE public.talent_roles SET client_id='{client}' WHERE id='{job}';")
    denied(actor(interviewer, interviewer_session, get(detached_assignment)), 'PT404')
    detached_events = sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
                          f"WHERE assignment_id='{detached_assignment}' AND action='scope_detached';").stdout.strip()
    assert detached_events == 't'

    # Client moves detach the old role grants; issue new ones to separately
    # verify that an owner move away and back also cannot revive an assignment.
    next_owner_grant = '30000000-0000-4000-8000-000000000011'
    next_interviewer_grant = '30000000-0000-4000-8000-000000000012'
    owner_move_assignment = '30000000-0000-4000-8000-000000000013'
    sql(actor(admin, admin_session, grant(next_owner_grant, str(uuid4()), owner, 'recruiter'), 'aal2'))
    sql(actor(admin, admin_session, grant(next_interviewer_grant, str(uuid4()), interviewer, 'interviewer'), 'aal2'))
    result(actor(owner, owner_session, assign(owner_move_assignment, str(uuid4()), interview, next_interviewer_grant)))
    result(actor(interviewer, interviewer_session, get(owner_move_assignment)))
    sql(f"UPDATE public.talent_roles SET owner_id='{other}' WHERE id='{job}'; "
        f"UPDATE public.talent_roles SET owner_id='{owner}' WHERE id='{job}';")
    denied(actor(interviewer, interviewer_session, get(owner_move_assignment)), 'PT404')
    assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
               f"WHERE assignment_id='{owner_move_assignment}' AND action='scope_detached';").stdout.strip() == 't'

    # Privileged edits to either captured grant must permanently detach the
    # assignment even if the scope/role is subsequently restored.
    for index, (grant_id, field, alternate, original) in enumerate((
        (next_owner_grant, 'client_id', '90000000-0000-4000-8000-000000000001', client),
        (next_owner_grant, 'role_name', 'interviewer', 'recruiter'),
        (next_interviewer_grant, 'client_id', '90000000-0000-4000-8000-000000000001', client),
        (next_interviewer_grant, 'role_name', 'recruiter', 'interviewer'),
    ), start=40):
        target = f'30000000-0000-4000-8000-{index:012}'
        result(actor(owner, owner_session, assign(target, str(uuid4()), interview, next_interviewer_grant)))
        result(actor(interviewer, interviewer_session, get(target)))
        sql(f"UPDATE talent_private.m9_grants SET {field}={literal(alternate)} WHERE id='{grant_id}'; "
            f"UPDATE talent_private.m9_grants SET {field}={literal(original)} WHERE id='{grant_id}';")
        denied(actor(interviewer, interviewer_session, get(target)), 'PT404')
        assert sql(f"SELECT count(*)>=1 FROM talent_private.m9_interviewer_events "
                   f"WHERE assignment_id='{target}' AND action='scope_detached';").stdout.strip() == 't'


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
    print('PASS: fictional interviewer assignment, scope, lifecycle and concurrency')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
