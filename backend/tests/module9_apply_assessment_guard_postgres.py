"""Fictional APPLY guard checks in disposable network-disabled PostgreSQL.

Synthetic prerequisite subset only, not actual Supabase Auth/PostgREST or the
independent local verification runner. Requires cached postgres:16 + Docker.
"""
from pathlib import Path
import json
import os
import select
import subprocess
import time
import sys
from uuid import uuid4

ROOT=Path(os.environ.get('MODULE9_TEST_REPO',str(Path(__file__).resolve().parents[2])))
sys.path.insert(0, str(ROOT / 'backend'))
from bulk_assessment_worker import validate_fixture_binding
MIGRATION=Path(os.environ.get('MODULE9_TEST_SQL',str(ROOT/'supabase/migrations/20261224002200_module9_apply_assessment_guard.sql')))
env={k:v for k,v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker=['docker','--host=unix:///var/run/docker.sock'];name='codex-m9-apply-assessment-'+uuid4().hex[:12]
psql=docker+['exec','-i',name,'psql','-X','-qAt','-U','postgres','-d','assessment_generation_test','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose']
owner='00000000-0000-4000-8000-000000000002';sid='00000000-0000-4000-8000-000000000001'
other='00000000-0000-4000-8000-000000000008';other_sid='00000000-0000-4000-8000-000000000007'
client='00000000-0000-4000-8000-000000000004';job='00000000-0000-4000-8000-000000000003';app='00000000-0000-4000-8000-000000000005'
admin='30000000-0000-4000-8000-000000000001';admin_sid='30000000-0000-4000-8000-000000000002';factor='30000000-0000-4000-8000-000000000003'
grant='30000000-0000-4000-8000-000000000004'; assessment='30000000-0000-4000-8000-000000000005'

def sql(statement,check=True):
    p=subprocess.run(psql,input=statement,text=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90)
    if check and p.returncode: raise AssertionError('Synthetic SQL failed: '+p.stderr[-3500:])
    return p

def actor(uid,session,statement,aal='aal1'):
    return f"SET test.actor='{uid}'; SET test.session='{session}'; SET test.aal='{aal}'; SET ROLE authenticated; {statement}"

def denied(statement,code):
    p=sql(statement,False)
    if p.returncode==0 or code not in p.stderr: raise AssertionError(f'Expected {code}, got {p.stderr[-600:]}')

def held(statement):
    p=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    p.stdin.write(statement+'\n');p.stdin.close();ready,_,_=select.select([p.stdout],[],[],20)
    if not ready or p.stdout.readline().strip()!='locked': p.kill();raise AssertionError('Lock holder failed')
    return p

def waiting(statement):
    p=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    p.stdin.write(statement+'\n');p.stdin.close();time.sleep(.4)
    if p.poll() is not None: raise AssertionError('Expected operation to wait')
    return p

def done(p):
    if p.wait(timeout=20): raise AssertionError('Concurrent operation failed: '+p.stderr.read()[-1000:])

def done_denied(p,code):
    if p.wait(timeout=20)==0 or code not in p.stderr.read():
        raise AssertionError('Concurrent scope transfer was not denied')

started=False
try:
    subprocess.run(docker+['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'],env=env,stdout=subprocess.DEVNULL,check=True);started=True
    if subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip()!='none': raise RuntimeError('Networking must be disabled')
    for _ in range(60):
        if subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
            if subprocess.run(docker+['exec',name,'createdb','-U','postgres','assessment_generation_test'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:break
        time.sleep(.5)
    else: raise RuntimeError('Disposable database did not start')
    # Use the genuine prerequisite migrations, with minimal fictional auth and
    # schema fixtures. 015–017 and 019–020 are deliberately not emulated.
    setup=(ROOT/'scripts/sql/apply_assessment_generation_test_setup.sql').read_text()
    setup='\n'.join(line for line in setup.splitlines() if 'CREATE TABLE talent_private.assessment_generation_quota' not in line and 'REVOKE ALL ON talent_private.assessment_generation_quota' not in line)
    sql(setup)
    migrations=ROOT/'supabase/migrations'
    for f in ('20261222000300_add_application_assessments.sql','20261222000200_get_application_assessment_context.sql',
              '20261222000400_get_latest_application_assessment.sql','20261222000500_save_application_assessment.sql',
              '20261223000100_candidate_review.sql','20261223000200_hunt_candidates.sql'):
        sql((migrations/f).read_text())
    sql((ROOT/'scripts/sql/hunt_assessment_test_setup.sql').read_text().replace('candidate_review_test','assessment_generation_test'))
    for f in ('20261223000300_hunt_assessments.sql','20261223000400_recruiter_apply_assessments.sql','20261224000200_bulk_assessment_prototype.sql'):
        sql((migrations/f).read_text())
    sql(f"""GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
      CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
      CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2'); CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
      ALTER TABLE auth.sessions ADD COLUMN aal auth.aal_level, ADD COLUMN factor_id uuid;
      CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status auth.factor_status NOT NULL);
      CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT jsonb_build_object('role','authenticated',
       'sub',current_setting('test.actor',true),'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
      INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
      INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_sid}','{admin}','aal2','{factor}');
      INSERT INTO auth.mfa_factors VALUES ('{factor}','{admin}','verified');
      CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));""")
    for f in ('20261224000800_module9_access_foundation.sql','20261224001100_module9_apply_review_guard.sql',
              '20261224001200_recruiter_account_status_guard.sql','20261224001300_module9_admin_session_mfa.sql',
              '20261224001400_module9_hunt_guard.sql','20261224001800_module9_review_hunt_cutover.sql',
              '20261224002100_module9_hunt_assessment_guard.sql'):
        sql((migrations/f).read_text())
    denied('BEGIN; '+MIGRATION.read_text()+' SELECT 1/0; COMMIT;','22012')
    # Precompile the old nested latest→context plan in a surviving synthetic
    # session, then install the wrappers in another session. New calls through
    # the same session must not retain an owner-only bypass. Production cutover
    # still requires a full session drain; this is only one interleaving.
    cached=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    cached.stdin.write(actor(owner,sid,f"SELECT count(*) FROM public.get_latest_application_assessment('{client}','{job}','{app}'); SELECT 'compiled';")+'\n');cached.stdin.flush()
    ready,_,_=select.select([cached.stdout],[],[],20)
    if not ready or cached.stdout.readline().strip()!='0' or cached.stdout.readline().strip()!='compiled':
        cached.kill();raise AssertionError('Old nested plan did not compile')
    sql('BEGIN; '+MIGRATION.read_text()+' COMMIT;')
    cached.stdin.write(f"SELECT * FROM public.get_latest_application_assessment('{client}','{job}','{app}');\n");cached.stdin.close()
    if cached.wait(timeout=20)==0 or 'PT503' not in cached.stderr.read(): raise AssertionError('Precompiled session bypassed cutover')
    sigs=['get_application_assessment_context(uuid,uuid,uuid)','get_latest_application_assessment(uuid,uuid,uuid)',
      'list_recruiter_application_assessments(uuid,uuid,uuid,integer)','get_recruiter_application_assessment_version(uuid,uuid,uuid,uuid)',
      'reserve_recruiter_application_assessment(uuid,uuid,uuid,uuid,integer,integer)']
    for sig in sigs:
        sql(f"""DO $$ BEGIN IF has_function_privilege('authenticated','talent_private.{sig}','EXECUTE')
          OR has_function_privilege('service_role','talent_private.{sig}','EXECUTE') OR has_function_privilege('anon','talent_private.{sig}','EXECUTE')
          OR has_function_privilege('anon','public.{sig}','EXECUTE') OR has_function_privilege('service_role','public.{sig}','EXECUTE')
          OR NOT has_function_privilege('authenticated','public.{sig}','EXECUTE') THEN RAISE EXCEPTION 'RPC ACL'; END IF; END $$;""")
    sql("""DO $$ BEGIN IF has_function_privilege('authenticated','talent_private.m9_lock_apply_assessment_scope(uuid,uuid,uuid)','EXECUTE')
      OR has_function_privilege('anon','talent_private.m9_lock_apply_assessment_scope(uuid,uuid,uuid)','EXECUTE')
      OR has_function_privilege('service_role','talent_private.m9_lock_apply_assessment_scope(uuid,uuid,uuid)','EXECUTE')
      OR NOT has_function_privilege('service_role','public.save_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean)','EXECUTE')
      OR NOT has_function_privilege('service_role','public.finalize_recruiter_application_assessment(uuid,uuid,uuid,uuid,uuid,uuid,integer,integer,text,text,jsonb,boolean)','EXECUTE')
      OR NOT has_function_privilege('service_role','public.fail_recruiter_application_assessment(uuid,uuid,uuid)','EXECUTE') THEN RAISE EXCEPTION 'Helper or service ACL'; END IF; END $$;""")
    context=f"public.get_application_assessment_context('{client}','{job}','{app}')"
    latest=f"public.get_latest_application_assessment('{client}','{job}','{app}')"
    listing=f"public.list_recruiter_application_assessments('{client}','{job}','{app}')"
    version=f"public.get_recruiter_application_assessment_version('{client}','{job}','{app}','{assessment}')"
    reserve=f"public.reserve_recruiter_application_assessment('{client}','{job}','{app}','30000000-0000-4000-8000-000000000006',1,1)"
    # Unknown fail-closed behavior applies even to historical context/latest;
    # the 004 endpoints also retain their pre-existing assessment gate.
    for x in (context,latest): denied(actor(owner,sid,'SELECT * FROM '+x+';'),'PT503')
    sql("SELECT talent_private.m9_apply_review_initialize_fresh('synthetic-fresh-fixture');")
    # A verified fresh fixture exercises original reservation/service behavior.
    sql('BEGIN;\n'+(ROOT/'scripts/sql/apply_assessment_generation_test_assertions.sql').read_text()+'\nROLLBACK;')
    # Backend uses POST. Read-only transactions cannot perform FOR SHARE and
    # direct PostgREST GET compatibility must be tested on a real local stack.
    denied(actor(owner,sid,'BEGIN READ ONLY; SELECT * FROM '+context+'; COMMIT;'),'25006')
    denied(actor(owner,sid,'BEGIN READ ONLY; SELECT * FROM '+latest+'; COMMIT;'),'25006')
    sql(actor(owner,sid,'SELECT * FROM '+context+'; SELECT * FROM '+latest+';'))
    # Gate-off legacy context/latest still work for inactive jobs; 004 has its
    # own pre-existing gate and reservation requires active job ownership.
    sql(f"UPDATE public.talent_roles SET status='Draft' WHERE id='{job}';")
    sql(actor(owner,sid,'SELECT * FROM '+context+'; SELECT * FROM '+latest+';'))
    sql(f"UPDATE public.talent_roles SET status='Active' WHERE id='{job}'; UPDATE talent_private.assessment_dev_gate SET enabled=true;")
    # Seed a valid saved AI result through original service calls, without AI.
    seed=f"public.reserve_recruiter_application_assessment('{client}','{job}','{app}','{assessment}',1,1)"
    sql(actor(owner,sid,'SELECT '+seed+';'))
    result={'competencies':[{'competency_name':'Python','score':80,'evidence':[{'source':'cv','question_id':None,'quote':'Fictional project'}],'rationale':'Fictional rationale','missing_evidence':[]}]}
    payload=json.dumps(result,separators=(',',':'))
    sql(f"SET ROLE service_role; SELECT * FROM public.finalize_recruiter_application_assessment('{assessment}','{client}','{job}','{app}','{owner}','{sid}',1,1,'fictional-unit','v1','{payload}'::jsonb,true);")
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); SELECT talent_private.m9_apply_review_activate();")
    denied(actor(owner,sid,'SELECT * FROM '+context+';'),'PT503')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    for x in (context,latest,listing,version,reserve): denied(actor(owner,sid,'SELECT * FROM '+x+';'),'PT404')
    sql(actor(admin,admin_sid,f"SELECT public.m9_access_grant('{grant}','30000000-0000-4000-8000-000000000007','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    # All guarded and nested reads work; original score and revision survive.
    sql(actor(owner,sid,f"""DO $$ DECLARE a record; BEGIN PERFORM * FROM {context}; SELECT * INTO a FROM {latest};
      IF a.assessment_id<>'{assessment}' OR a.overall_score<>80 OR a.coverage<>100 THEN RAISE EXCEPTION 'Saved assessment changed'; END IF;
      PERFORM {listing}; PERFORM * FROM {version}; END $$;"""))
    sql(actor(owner,sid,'BEGIN; SELECT '+reserve+'; ROLLBACK;'))
    denied(actor(other,other_sid,'SELECT * FROM '+context+';'),'PT404')
    denied(actor(owner,sid,f"SELECT * FROM public.get_application_assessment_context('{other}','{job}','{app}');"),'PT404')
    denied(actor(owner,sid,f"SELECT * FROM talent_private.get_application_assessment_context('{client}','{job}','{app}');"),'42501')
    # The 018 per-job advisory lock serializes this path with 021/other guards.
    holder=held(f"BEGIN; DO $$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended('{job}',734115)); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    reader=waiting(actor(owner,sid,'SELECT * FROM '+context+';'));done(holder);done(reader)
    # Context stays available for inactive jobs after role cutover too.
    sql(f"UPDATE public.talent_roles SET status='Draft' WHERE id='{job}';")
    sql(actor(owner,sid,'SELECT * FROM '+context+'; SELECT * FROM '+latest+';'))
    denied(actor(owner,sid,'SELECT '+reserve+';'),'PT404')
    sql(f"UPDATE public.talent_roles SET status='Active' WHERE id='{job}';")
    # Registered Admin AAL1 must fail even when assigned an exact role.
    aj='30000000-0000-4000-8000-000000000008';aa='30000000-0000-4000-8000-000000000009'
    sql(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{aj}','{client}','{admin}','Active'); INSERT INTO public.talent_applications(id,job_id,screening_revision) VALUES('{aa}','{aj}',1); INSERT INTO public.talent_application_assessment_contexts(application_id,competency_revision,screening_revision,competency_framework,screening_questionnaire) VALUES('{aa}',1,1,'{{\"competencies\":[{{\"name\":\"Python\",\"weight\":100}}]}}','{{\"questions\":[]}}');")
    sql(actor(admin,admin_sid,f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000010','30000000-0000-4000-8000-000000000011','{admin}','{client}','{aj}','recruiter',NULL);",'aal2'))
    admin_ctx=f"SELECT * FROM public.get_application_assessment_context('{client}','{aj}','{aa}');"
    denied(actor(admin,admin_sid,admin_ctx,'aal1'),'PT403');sql(actor(admin,admin_sid,admin_ctx,'aal2'))
    # No candidate data leaks on row contention: return a safe retry conflict.
    blocker=held(f"BEGIN; UPDATE public.talent_applications SET status=status WHERE id='{app}'; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    denied(actor(owner,sid,'SELECT * FROM '+context+';'),'PT409');done(blocker)
    # A held read pins role and application scope until commit.
    other_job='30000000-0000-4000-8000-000000000012'
    sql(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{other_job}','{client}','{other}','Active');")
    reader=held(actor(owner,sid,'BEGIN; DO $$ BEGIN PERFORM * FROM '+context+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    mover=waiting(f"UPDATE public.talent_applications SET job_id='{other_job}' WHERE id='{app}';");done(reader);done(mover)
    denied(actor(owner,sid,'SELECT * FROM '+context+';'),'PT404')
    sql(f"UPDATE public.talent_applications SET job_id='{job}' WHERE id='{app}';")
    reader=held(actor(owner,sid,'BEGIN; DO $$ BEGIN PERFORM * FROM '+latest+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    owner_move=waiting(f"UPDATE public.talent_roles SET owner_id='{other}' WHERE id='{job}';");done(reader);done(owner_move)
    denied(actor(owner,sid,'SELECT * FROM '+latest+';'),'PT404')
    sql(f"UPDATE public.talent_roles SET owner_id='{owner}' WHERE id='{job}';")
    # Inverse job transfer: the M9 check's first job SHARE may wait. Once the
    # transfer commits, current-owner recheck must deny without returning data.
    mover=held(f"BEGIN; UPDATE public.talent_roles SET owner_id='{other}' WHERE id='{job}'; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    reader=waiting(actor(owner,sid,'SELECT * FROM '+context+';'));done(mover);done_denied(reader,'PT404')
    sql(f"UPDATE public.talent_roles SET owner_id='{owner}' WHERE id='{job}';")
    # An in-flight applicant move is an explicit retry, never stale disclosure.
    mover=held(f"BEGIN; UPDATE public.talent_applications SET job_id='{other_job}' WHERE id='{app}'; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    denied(actor(owner,sid,'SELECT * FROM '+context+';'),'PT409');done(mover)
    denied(actor(owner,sid,'SELECT * FROM '+context+';'),'PT404');sql(f"UPDATE public.talent_applications SET job_id='{job}' WHERE id='{app}';")
    # Signed reservation and original service fail remain separate after revoke.
    sql(actor(owner,sid,'SELECT '+reserve+';'))
    reader=held(actor(owner,sid,'BEGIN; DO $$ BEGIN PERFORM * FROM '+context+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    revoke=waiting(actor(admin,admin_sid,f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'30000000-0000-4000-8000-000000000013');",'aal2'));done(reader);done(revoke)
    for x in (context,latest,listing,version,reserve): denied(actor(owner,sid,'SELECT * FROM '+x+';'),'PT404')
    pending='30000000-0000-4000-8000-000000000006'
    sql(f"BEGIN; SET ROLE service_role; DO $$ BEGIN IF public.fail_recruiter_application_assessment('{pending}','{owner}','{sid}') IS DISTINCT FROM true THEN RAISE EXCEPTION 'Service gap not observed'; END IF; END $$; ROLLBACK;")
    sql(f"DO $$ BEGIN IF (SELECT state FROM talent_private.apply_assessment_requests WHERE request_id='{pending}')<>'pending' THEN RAISE EXCEPTION 'Pending work changed'; END IF; END $$;")
    # No-op initial failure in an unauthorized request changes the saved AI.
    sql(f"DO $$ BEGIN IF (SELECT assessment_result->'competencies'->0->>'score' FROM public.talent_application_assessments WHERE id='{assessment}')<>'80' THEN RAISE EXCEPTION 'Original AI changed'; END IF; END $$;")
    sql(actor(admin,admin_sid,f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000014','30000000-0000-4000-8000-000000000015','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    reader=held(actor(owner,sid,'BEGIN; DO $$ BEGIN PERFORM * FROM '+context+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    pause=waiting('SELECT talent_private.m9_apply_review_pause();');done(reader);done(pause)
    for x in (context,latest,listing,version,reserve): denied(actor(owner,sid,'SELECT * FROM '+x+';'),'PT503')
    # Exercise real 002 fixture queue + unchanged 004 service finalizer with
    # 018/021/022 present. This is a DB simulation, not the Python worker.
    sql('SELECT talent_private.m9_apply_review_activate();')
    bulk_app='30000000-0000-4000-8000-000000000016';batch='30000000-0000-4000-8000-000000000017'
    sql(f"""UPDATE talent_private.bulk_assessment_dev_gate SET enabled=true,provenance_ready=true;
      INSERT INTO public.talent_applications(id,job_id,screening_revision) VALUES('{bulk_app}','{job}',1);
      INSERT INTO public.talent_application_assessment_contexts(application_id,competency_revision,screening_revision,competency_framework,screening_questionnaire)
       VALUES('{bulk_app}',1,1,'{{"competencies":[{{"name":"Python","weight":100}}]}}','{{"questions":[]}}');
      INSERT INTO talent_private.bulk_assessment_fixtures(kind,candidate_id,job_id,source_snapshot,context_snapshot,cv_sha256,mock_draft,expected_result)
       SELECT 'apply',a.id,a.job_id,to_jsonb(a),to_jsonb(c),repeat('a',64),'{{}}'::jsonb,'{payload}'::jsonb
       FROM public.talent_applications a JOIN public.talent_application_assessment_contexts c ON c.application_id=a.id WHERE a.id='{bulk_app}';""")
    items=json.dumps([{'kind':'apply','candidate_id':bulk_app}],separators=(',',':'))
    sql(actor(owner,sid,f"SELECT public.create_bulk_assessment('{client}','{job}','{batch}','{items}'::jsonb);"))
    claim=json.loads(sql("SET ROLE service_role; SELECT public.claim_bulk_assessment('30000000-0000-4000-8000-000000000018');").stdout)
    validate_fixture_binding(claim)
    item=claim['item_id'];token=claim['claim_token']
    sql(f"SET ROLE service_role; SELECT public.dispatch_bulk_assessment('{item}','{token}');")
    sql(f"SET ROLE service_role; SELECT * FROM public.finalize_recruiter_application_assessment('{item}','{client}','{job}','{bulk_app}','{owner}','{sid}',1,1,'fictional-mock-only','v1','{payload}'::jsonb,true);")
    sql(f"SET ROLE service_role; SELECT public.finish_bulk_assessment('{item}','{token}','completed','{item}');")
    sql(actor(owner,sid,f"DO $$ DECLARE x jsonb; BEGIN x:=public.get_bulk_assessment('{client}','{job}','{batch}'); IF x->>'state'<>'completed' OR x->'items'->0->>'assessment_id'<>'{item}' THEN RAISE EXCEPTION 'Mock bulk completion failed'; END IF; END $$;"))
    print('PASS: fictional mock-bulk APPLY database dispatch, unchanged finalizer and completion')
    print('PASS: fictional APPLY assessment guard, nested scope, scores, pending and concurrency')
finally:
    if started: subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
