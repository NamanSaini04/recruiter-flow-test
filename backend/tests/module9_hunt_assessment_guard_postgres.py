"""Fictional HUNT assessment access checks in network-disabled PostgreSQL.

Standalone synthetic harness; this is not the verification runner, real Auth
or PostgREST. Requires a cached postgres:16 image and local Docker socket.
"""
from pathlib import Path
import json
import os
import select
import subprocess
import time
import sys
from uuid import uuid4

ROOT = Path(os.environ.get('MODULE9_TEST_REPO', str(Path(__file__).resolve().parents[2])))
sys.path.insert(0, str(ROOT / 'backend'))
from bulk_assessment_worker import validate_fixture_binding
MIGRATION = Path(os.environ.get('MODULE9_TEST_SQL', str(ROOT / 'supabase/migrations/20261224002100_module9_hunt_assessment_guard.sql')))
env = {k: v for k, v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker = ['docker','--host=unix:///var/run/docker.sock']
name = 'codex-m9-hunt-assessment-' + uuid4().hex[:12]
psql = docker + ['exec','-i',name,'psql','-X','-qAt','-U','postgres','-d','candidate_review_test','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose']
owner='00000000-0000-4000-8000-000000000002'; owner_session='00000000-0000-4000-8000-000000000001'
other='00000000-0000-4000-8000-000000000008'; other_session='00000000-0000-4000-8000-000000000007'
admin='30000000-0000-4000-8000-000000000001'; admin_session='30000000-0000-4000-8000-000000000002'
factor='30000000-0000-4000-8000-000000000005'; client='00000000-0000-4000-8000-000000000004'
job='00000000-0000-4000-8000-000000000003'; candidate='30000000-0000-4000-8000-000000000011'
assessment='30000000-0000-4000-8000-000000000012'; grant='30000000-0000-4000-8000-000000000003'

def sql(statement, check=True):
    p=subprocess.run(psql,input=statement,text=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False,timeout=40)
    if check and p.returncode:
        raise AssertionError('Synthetic SQL failed: '+p.stderr)
    return p

def actor(uid,sid,statement,aal='aal1'):
    return f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; SET ROLE authenticated; {statement}"

def denied(statement, code):
    p=sql(statement,False)
    if p.returncode==0 or code not in p.stderr:
        raise AssertionError(f'Expected {code}; return code {p.returncode}.')

def held(statement):
    p=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    p.stdin.write(statement+'\n');p.stdin.close()
    ready,_,_=select.select([p.stdout],[],[],15)
    if not ready or p.stdout.readline().strip()!='locked':
        p.kill();raise AssertionError('Lock holder failed.')
    return p

def waiting(statement):
    p=subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    p.stdin.write(statement+'\n');p.stdin.close();time.sleep(.4)
    if p.poll() is not None:
        raise AssertionError('Operation did not wait for the held transaction.')
    return p

def done(p):
    if p.wait(timeout=20)!=0:
        raise AssertionError('Concurrent transaction failed.')

started=False
try:
    subprocess.run(docker+['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'],env=env,stdout=subprocess.DEVNULL,check=True)
    started=True
    if subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip()!='none':
        raise RuntimeError('Database networking must be disabled.')
    for _ in range(60):
        if subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
            if subprocess.run(docker+['exec',name,'createdb','-U','postgres','candidate_review_test'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
                break
        time.sleep(.5)
    else: raise RuntimeError('Disposable database did not start.')
    sql((ROOT/'scripts/sql/candidate_review_test_setup.sql').read_text())
    sql((ROOT/'supabase/migrations/20261223000100_candidate_review.sql').read_text())
    sql((ROOT/'supabase/migrations/20261223000200_hunt_candidates.sql').read_text())
    sql((ROOT/'scripts/sql/hunt_assessment_test_setup.sql').read_text())
    sql((ROOT/'supabase/migrations/20261223000300_hunt_assessments.sql').read_text())
    sql(f"""
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
    CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2'); CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
    ALTER TABLE auth.sessions ADD COLUMN aal auth.aal_level, ADD COLUMN factor_id uuid;
    CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status auth.factor_status NOT NULL);
    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT jsonb_build_object('role','authenticated',
      'sub',current_setting('test.actor',true),'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
    INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','{factor}');
    INSERT INTO auth.mfa_factors VALUES ('{factor}','{admin}','verified');
    CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
    """)
    for filename in ('20261224000800_module9_access_foundation.sql','20261224001100_module9_apply_review_guard.sql',
                     '20261224001200_recruiter_account_status_guard.sql','20261224001300_module9_admin_session_mfa.sql',
                     '20261224001400_module9_hunt_guard.sql','20261224001800_module9_review_hunt_cutover.sql'):
        sql((ROOT/'supabase/migrations'/filename).read_text())
    # A failing transactional migration must leave the public originals intact.
    denied('BEGIN; '+MIGRATION.read_text()+' SELECT 1/0; COMMIT;','22012')
    sql('BEGIN; '+MIGRATION.read_text()+' COMMIT;')
    signatures=['get_hunt_assessment(uuid,uuid,uuid,integer,uuid)','list_hunt_assessments(uuid,uuid,uuid,integer)',
      'override_hunt_competency_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text)',
      'reserve_hunt_assessment(uuid,uuid,uuid,uuid,text,boolean,boolean)']
    for sig in signatures:
        sql(f"""DO $$ BEGIN IF has_function_privilege('authenticated','talent_private.{sig}','EXECUTE')
          OR has_function_privilege('service_role','talent_private.{sig}','EXECUTE')
          OR has_function_privilege('anon','talent_private.{sig}','EXECUTE')
          OR has_function_privilege('anon','public.{sig}','EXECUTE')
          OR has_function_privilege('service_role','public.{sig}','EXECUTE')
          OR NOT has_function_privilege('authenticated','public.{sig}','EXECUTE')
          THEN RAISE EXCEPTION 'Invalid RPC ACL'; END IF; END $$;""")
    sql("""DO $$ BEGIN IF NOT has_function_privilege('service_role','public.finalize_hunt_assessment(uuid,uuid,uuid,text,text,jsonb)','EXECUTE')
      OR NOT has_function_privilege('service_role','public.fail_hunt_assessment(uuid,uuid,uuid)','EXECUTE')
      OR has_function_privilege('authenticated','public.finalize_hunt_assessment(uuid,uuid,uuid,text,text,jsonb)','EXECUTE')
      THEN RAISE EXCEPTION 'Service ACL changed'; END IF; END $$;""")
    # Unknown (including an old disabled gate) does not infer fresh provenance.
    sql("UPDATE talent_private.assessment_dev_gate SET enabled=true;")
    for expr in (f"public.get_hunt_assessment('{client}','{job}','{candidate}')",f"public.list_hunt_assessments('{client}','{job}','{candidate}')",
                 f"public.override_hunt_competency_score('{client}','{job}','{candidate}','{assessment}','Python',80,NULL,70,'Fictional review')",
                 f"public.reserve_hunt_assessment('{client}','{job}','{candidate}','{assessment}','Fictional evidence',true,true)"):
        denied(actor(owner,owner_session,'SELECT '+expr+';'),'PT503')
    # Only this provably fresh synthetic database uses legacy initialization.
    sql("SELECT talent_private.m9_hunt_rpc_initialize_fresh('synthetic-fresh-fixture'); UPDATE talent_private.assessment_dev_gate SET enabled=false;")
    # Existing fictional assessment/override/service-finalize regression runs
    # transactionally and rolls back all its mutations in verified legacy mode.
    sql('BEGIN;\n'+(ROOT/'scripts/sql/hunt_assessment_test_assertions.sql').read_text()+'\nROLLBACK;')
    sql(f"""
    UPDATE talent_private.assessment_dev_gate SET enabled=true;
    INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by)
      VALUES('{candidate}','{job}','https://www.linkedin.com/in/fictional-assessment/','Fictional candidate','recruiter_submitted','{owner}');
    INSERT INTO public.talent_hunt_assessment_requests(id,candidate_id,job_id,actor_id,session_id,competency_revision,competency_framework,evidence_text,state)
      SELECT '{assessment}','{candidate}','{job}','{owner}','{owner_session}',competency_revision,competency_framework,'Fictional evidence','complete'
      FROM public.talent_roles WHERE id='{job}';
    INSERT INTO public.talent_hunt_assessments(id,candidate_id,job_id,version,competency_revision,competency_framework,evidence_text,evidence_source,model_id,rubric_version,assessment_result,overall_score,coverage,generated_by)
      SELECT '{assessment}','{candidate}','{job}',1,competency_revision,competency_framework,'Fictional evidence','recruiter_submitted_unverified','fictional-unit','v1',
       '{{"competencies":[{{"competency_name":"Python","score":80,"evidence":[{{"source":"recruiter_submitted_unverified","question_id":null,"quote":"Fictional evidence"}}],"rationale":"Fictional rationale","missing_evidence":[]}},{{"competency_name":"SQL","score":null,"evidence":[],"rationale":"No example","missing_evidence":["SQL example"]}}]}}'::jsonb,NULL,60,'{owner}' FROM public.talent_roles WHERE id='{job}';
    """)
    get=f"public.get_hunt_assessment('{client}','{job}','{candidate}')"
    listing=f"public.list_hunt_assessments('{client}','{job}','{candidate}')"
    override=f"public.override_hunt_competency_score('{client}','{job}','{candidate}','{assessment}','Python',80,NULL,70,'Fictional review')"
    reserve=f"public.reserve_hunt_assessment('{client}','{job}','{candidate}','30000000-0000-4000-8000-000000000013','Fictional evidence',true,true)"
    # Legacy preserves owner behavior; cross-owner remains forbidden.
    sql(actor(owner,owner_session,'SELECT '+get+'; SELECT '+listing+'; BEGIN; SELECT '+override+'; ROLLBACK;'))
    denied(actor(other,other_session,'SELECT '+get+';'),'PT404')
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); SELECT talent_private.m9_hunt_rpc_activate();")
    denied(actor(owner,owner_session,'SELECT '+get+';'),'PT503')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    for expr in (get,listing,override,reserve): denied(actor(owner,owner_session,'SELECT '+expr+';'),'PT404')
    sql(actor(admin,admin_session,f"SELECT public.m9_access_grant('{grant}','30000000-0000-4000-8000-000000000014','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    # Signed reservation is preserved without a provider call or durable side effects.
    sql(actor(owner,owner_session,'BEGIN; SELECT '+reserve+'; ROLLBACK;'))
    # A current signed role permits original reads and audited human override.
    sql(actor(owner,owner_session,f"""DO $$ DECLARE a jsonb; BEGIN PERFORM {listing}; PERFORM {override}; a:={get};
      IF (a->'assessment'->'assessment_result'->'competencies'->0->>'score')::integer<>80
       OR (a->'overrides'->0->>'score')::integer<>70 OR jsonb_array_length(a->'events')<>1 THEN RAISE EXCEPTION 'Original or override changed'; END IF;
      END $$;"""))
    denied(actor(owner,owner_session,'SELECT '+override+';'),'PT409')
    # A real pending reservation remains intact when its recruiter loses the
    # grant; no provider is called and no uncertain work is retried or cleared.
    sql(actor(owner,owner_session,'SELECT '+reserve+';'))
    # Wrong-role and owner bypass remain denied, even with a same-job grant.
    sql(actor(admin,admin_session,f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000015','30000000-0000-4000-8000-000000000016','{other}','{client}','{job}','interviewer',NULL);",'aal2'))
    denied(actor(other,other_session,'SELECT '+get+';'),'PT404')
    denied(actor(owner,owner_session,f"SELECT public.get_hunt_assessment('{other}','{job}','{candidate}');"),'PT404')
    denied(actor(owner,owner_session,f"SELECT talent_private.get_hunt_assessment('{client}','{job}','{candidate}',0,NULL);"),'42501')
    # Registered Admins require signed AAL2 in addition to an exact scoped role.
    admin_job='30000000-0000-4000-8000-000000000020'; admin_candidate='30000000-0000-4000-8000-000000000021'
    sql(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{admin_job}','{client}','{admin}','Active'); "
        f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by) VALUES('{admin_candidate}','{admin_job}','https://www.linkedin.com/in/fictional-admin/','Fictional candidate','recruiter_submitted','{admin}');")
    sql(actor(admin,admin_session,f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000022','30000000-0000-4000-8000-000000000023','{admin}','{client}','{admin_job}','recruiter',NULL);",'aal2'))
    admin_get=f"SELECT public.get_hunt_assessment('{client}','{admin_job}','{admin_candidate}');"
    denied(actor(admin,admin_session,admin_get,'aal1'),'PT403');sql(actor(admin,admin_session,admin_get,'aal2'))
    # A denied attempt cannot mutate the AI row, score override or event audit.
    denied(actor(other,other_session,'SELECT '+override+';'),'PT404')
    sql(f"""DO $$ BEGIN IF (SELECT assessment_result->'competencies'->0->>'score' FROM public.talent_hunt_assessments WHERE id='{assessment}')<>'80'
      OR (SELECT count(*) FROM public.talent_hunt_assessment_overrides WHERE assessment_id='{assessment}')<>1 THEN RAISE EXCEPTION 'Denied write changed scores'; END IF; END $$;""")
    # Role revocation waits for an authorized read's transaction, then blocks it.
    reader=held(actor(owner,owner_session,'BEGIN; DO $$ BEGIN PERFORM '+get+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    revoke=waiting(actor(admin,admin_session,f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'30000000-0000-4000-8000-000000000017');",'aal2'))
    done(reader);done(revoke)
    for expr in (get,listing,reserve): denied(actor(owner,owner_session,'SELECT '+expr+';'),'PT404')
    pending='30000000-0000-4000-8000-000000000013'
    sql(f"DO $$ BEGIN IF (SELECT state FROM public.talent_hunt_assessment_requests WHERE id='{pending}')<>'pending' THEN RAISE EXCEPTION 'Pending reservation changed'; END IF; END $$;")
    # The service failure function remains callable with its original trust
    # boundary after a role revoke. Show the limitation in a rolled-back test.
    sql(f"BEGIN; SET ROLE service_role; DO $$ BEGIN IF public.fail_hunt_assessment('{pending}','{owner}','{owner_session}') IS DISTINCT FROM true THEN RAISE EXCEPTION 'Service fail gap not observed'; END IF; END $$; ROLLBACK;")
    sql(f"DO $$ BEGIN IF (SELECT state FROM public.talent_hunt_assessment_requests WHERE id='{pending}')<>'pending' THEN RAISE EXCEPTION 'Pending reservation cleared'; END IF; END $$;")
    # Regrant to test a held override versus role revocation. The immutable AI
    # score remains unchanged even though the human event is committed.
    grant2='30000000-0000-4000-8000-000000000018'
    sql(actor(admin,admin_session,f"SELECT public.m9_access_grant('{grant2}','30000000-0000-4000-8000-000000000019','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    event=int(sql(f"SELECT id FROM public.talent_hunt_assessment_overrides WHERE assessment_id='{assessment}' ORDER BY id DESC LIMIT 1;").stdout.strip())
    override2=f"public.override_hunt_competency_score('{client}','{job}','{candidate}','{assessment}','Python',70,{event},60,'Fictional second review')"
    writer=held(actor(owner,owner_session,'BEGIN; DO $$ BEGIN PERFORM '+override2+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    revoke=waiting(actor(admin,admin_session,f"SELECT public.m9_access_revoke('{grant2}','{client}','{job}',1,'30000000-0000-4000-8000-000000000024');",'aal2'))
    done(writer);done(revoke)
    denied(actor(owner,owner_session,'SELECT '+override2+';'),'PT404')
    sql(f"""DO $$ BEGIN IF (SELECT assessment_result->'competencies'->0->>'score' FROM public.talent_hunt_assessments WHERE id='{assessment}')<>'80'
      OR (SELECT count(*) FROM public.talent_hunt_assessment_overrides WHERE assessment_id='{assessment}')<>2 THEN RAISE EXCEPTION 'Incorrect override audit'; END IF; END $$;""")
    # A same-job advisory holder serializes the guarded operation as in 017/019.
    sql(actor(admin,admin_session,f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000025','30000000-0000-4000-8000-000000000026','{owner}','{client}','{job}','recruiter',NULL);",'aal2'))
    holder=held(f"BEGIN; DO $$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended('{job}',734115)); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;")
    reader=waiting(actor(owner,owner_session,'SELECT '+get+';'));done(holder);done(reader)
    # Gate pause waits for a held signed read and then denies new requests.
    reader=held(actor(owner,owner_session,'BEGIN; DO $$ BEGIN PERFORM '+get+"; END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"))
    pause=waiting('SELECT talent_private.m9_hunt_rpc_pause();');done(reader);done(pause)
    for expr in (get,listing,override,reserve): denied(actor(owner,owner_session,'SELECT '+expr+';'),'PT503')
    sql('SELECT talent_private.m9_hunt_rpc_activate(); UPDATE talent_private.assessment_dev_gate SET enabled=false;')
    for expr in (get,listing,override,reserve): denied(actor(owner,owner_session,'SELECT '+expr+';'),'PT503')
    # Exercise actual 002 fixture queue + unchanged 003 finalizer with 021
    # present. The worker's finalizer is deliberately NOT role-wrapped here.
    # This is a database fixture simulation, not a provider call or real worker.
    sql("""
    UPDATE talent_private.assessment_dev_gate SET enabled=true;
    CREATE TABLE public.talent_application_assessment_contexts(application_id uuid PRIMARY KEY,competency_revision integer,screening_revision integer,competency_framework jsonb,screening_questionnaire jsonb);
    CREATE TABLE talent_private.apply_assessment_requests(request_id uuid PRIMARY KEY,client_id uuid,job_id uuid,application_id uuid,actor_id uuid,session_id uuid,competency_revision integer,screening_revision integer,state text);
    """)
    sql((ROOT/'supabase/migrations/20261224000200_bulk_assessment_prototype.sql').read_text())
    mock_candidate='30000000-0000-4000-8000-000000000027'
    batch='30000000-0000-4000-8000-000000000028'
    result={"competencies":[{"competency_name":"Python","score":80,"evidence":[{"source":"recruiter_submitted_unverified","question_id":None,"quote":"Fictional bulk evidence"}],"rationale":"Fictional rationale","missing_evidence":[]},{"competency_name":"SQL","score":None,"evidence":[],"rationale":"No example","missing_evidence":["SQL example"]}]}
    payload=json.dumps(result,separators=(',',':'))
    sql(f"""UPDATE talent_private.bulk_assessment_dev_gate SET enabled=true,provenance_ready=true;
      INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by)
      VALUES('{mock_candidate}','{job}','https://www.linkedin.com/in/fictional-bulk-assessment/','Fictional candidate','recruiter_submitted','{owner}');
      INSERT INTO talent_private.bulk_assessment_fixtures(kind,candidate_id,job_id,source_snapshot,context_snapshot,evidence_text,mock_draft,expected_result)
       SELECT 'hunt',c.id,c.job_id,to_jsonb(c),to_jsonb(r),'Fictional bulk evidence','{{}}'::jsonb,'{payload}'::jsonb
       FROM public.talent_hunt_candidates c JOIN public.talent_roles r ON r.id=c.job_id WHERE c.id='{mock_candidate}';""")
    item_payload=json.dumps([{'kind':'hunt','candidate_id':mock_candidate}],separators=(',',':'))
    sql(actor(owner,owner_session,f"SELECT public.create_bulk_assessment('{client}','{job}','{batch}','{item_payload}'::jsonb);"))
    claim=json.loads(sql("SET ROLE service_role; SELECT public.claim_bulk_assessment('30000000-0000-4000-8000-000000000029');").stdout)
    validate_fixture_binding(claim)
    item=claim['item_id']; token=claim['claim_token']
    sql(f"SET ROLE service_role; SELECT public.dispatch_bulk_assessment('{item}','{token}');")
    sql(f"SET ROLE service_role; SELECT public.finalize_hunt_assessment('{item}','{owner}','{owner_session}','fictional-mock-only','v1','{payload}'::jsonb);")
    sql(f"SET ROLE service_role; SELECT public.finish_bulk_assessment('{item}','{token}','completed','{item}');")
    sql(actor(owner,owner_session,f"DO $$ DECLARE x jsonb; BEGIN x:=public.get_bulk_assessment('{client}','{job}','{batch}'); IF x->>'state'<>'completed' OR x->'items'->0->>'assessment_id'<>'{item}' THEN RAISE EXCEPTION 'Mock bulk completion failed'; END IF; END $$;"))
    print('PASS: fictional mock-bulk database dispatch, unchanged finalizer and completion')
    print('PASS: fictional HUNT assessment scoped guard, legacy preservation, ACL, scores and concurrency')
finally:
    if started:
        subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
