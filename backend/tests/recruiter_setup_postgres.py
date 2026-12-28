"""Fictional setup authorization in a disposable network-disabled database."""
from pathlib import Path
from uuid import uuid4
import json
import os
import select
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
env = {k: v for k, v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker = ['docker','--host=unix:///var/run/docker.sock']
name = 'codex-recruiter-setup-' + uuid4().hex[:12]
psql = docker + ['exec','-i',name,'psql','-X','-qAt','-U','postgres','-d','candidate_review_test','-v','ON_ERROR_STOP=1']
owner, session = '00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000001'
other, other_session = '00000000-0000-4000-8000-000000000008','00000000-0000-4000-8000-000000000007'
client_a, job_a = '00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'
client_b, job_b = '30000000-0000-4000-8000-000000000001','30000000-0000-4000-8000-000000000002'
third, third_session = '30000000-0000-4000-8000-000000000003','30000000-0000-4000-8000-000000000004'
admin, admin_session, admin_factor = '30000000-0000-4000-8000-000000000005','30000000-0000-4000-8000-000000000006','30000000-0000-4000-8000-000000000007'


def sql(statement, check=True):
    return subprocess.run(psql,input=statement,text=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=check,timeout=30)


def actor(uid, sid, statement, aal='aal1'):
    return f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; SET ROLE authenticated; {statement}"


def denied(statement, text):
    result = sql(statement, check=False)
    if result.returncode == 0 or text not in result.stderr:
        raise AssertionError(f'Expected {text}; got status {result.returncode}: {result.stderr[-400:]}')


started = False
try:
    subprocess.run(docker+['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'],env=env,stdout=subprocess.DEVNULL,check=True)
    started = True
    assert subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip() == 'none'
    for _ in range(60):
        if subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0:
            if subprocess.run(docker+['exec',name,'createdb','-U','postgres','candidate_review_test'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0:
                break
        time.sleep(.5)
    else: raise RuntimeError('Disposable PostgreSQL did not start.')
    sql((ROOT/'scripts/sql/candidate_review_test_setup.sql').read_text())
    sql((ROOT/'supabase/migrations/20261223000100_candidate_review.sql').read_text())
    sql((ROOT/'supabase/migrations/20261223000200_hunt_candidates.sql').read_text())
    sql(f"""
      GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
      CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
      CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2'); CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
      ALTER TABLE auth.sessions ADD COLUMN aal auth.aal_level, ADD COLUMN factor_id uuid;
      CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status auth.factor_status NOT NULL);
      CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$
       SELECT jsonb_build_object('role','authenticated','sub',current_setting('test.actor',true),'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
      INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{third}',now()),('{admin}',now());
      INSERT INTO auth.sessions(id,user_id) VALUES ('{third_session}','{third}');
      INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','{admin_factor}');
      INSERT INTO auth.mfa_factors(id,user_id,status) VALUES ('{admin_factor}','{admin}','verified');
      CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
      CREATE TABLE public.talent_clients(id uuid PRIMARY KEY,owner_id uuid NOT NULL,name text);
      INSERT INTO public.talent_clients VALUES ('{client_a}','{owner}','Fictional A'),('{client_b}','{owner}','Fictional B');
      INSERT INTO public.talent_roles VALUES ('{job_b}','{client_b}','{owner}','Active');
    """)
    for filename in ('20261224000800_module9_access_foundation.sql','20261224001200_recruiter_account_status_guard.sql','20261224001300_module9_admin_session_mfa.sql'):
        sql((ROOT/'supabase/migrations'/filename).read_text())
    sql((ROOT/'supabase/migrations/20261224002800_recruiter_setup.sql').read_text())
    get = 'SELECT public.get_recruiter_setup();'
    # An explicitly registered Admin may never use setup at AAL1, even with
    # the optional access foundation gate off. AAL2 must bind a live factor.
    sql(f"INSERT INTO talent_private.m9_admins(user_id) VALUES ('{admin}');")
    denied(actor(admin,admin_session,get),'Administrator verification required')
    assert json.loads(sql(actor(admin,admin_session,get,aal='aal2')).stdout) == {'setup':None}
    sql(f"UPDATE auth.sessions SET factor_id=NULL WHERE id='{admin_session}';")
    denied(actor(admin,admin_session,get,aal='aal2'),'Administrator verification required')
    sql(f"UPDATE auth.sessions SET factor_id='{admin_factor}' WHERE id='{admin_session}';")
    sql(f"UPDATE auth.mfa_factors SET status='unverified' WHERE id='{admin_factor}';")
    denied(actor(admin,admin_session,get,aal='aal2'),'Administrator verification required')
    assert json.loads(sql(actor(owner,session,get)).stdout) == {'setup':None}
    call = "SELECT public.put_recruiter_setup('Fictional Recruiter',NULL,NULL,0);"
    denied(actor(owner,session,"SELECT public.put_recruiter_setup(U&'\\00A0Name',NULL,NULL,0);"),'Invalid recruiter setup')
    created = json.loads(sql(actor(owner,session,call)).stdout)['setup']
    assert created['revision'] == 1 and created['selected_client_unavailable'] is False
    assert json.loads(sql(actor(owner,session,call)).stdout)['setup'] == created
    denied(actor(other,other_session,f"SELECT public.put_recruiter_setup('Other',NULL,'{client_a}',0);"),'Client unavailable')
    denied("SET ROLE anon; SELECT public.get_recruiter_setup();",'permission denied')
    denied("SET ROLE authenticated; SELECT * FROM talent_private.recruiter_setup;",'permission denied')
    update = f"SELECT public.put_recruiter_setup('Fictional Recruiter','Workspace','{client_b}',1);"
    assert json.loads(sql(actor(owner,session,update)).stdout)['setup']['revision'] == 2
    denied(actor(owner,session,"SELECT public.put_recruiter_setup('Changed',NULL,NULL,1);"),'Setup changed')
    client_c = str(uuid4())
    sql(f"INSERT INTO public.talent_clients VALUES ('{client_c}','{owner}','Fictional C');")
    selected_c = f"SELECT public.put_recruiter_setup('Fictional Recruiter','Workspace','{client_c}',2);"
    assert json.loads(sql(actor(owner,session,selected_c)).stdout)['setup']['revision'] == 3
    sql(f"DELETE FROM public.talent_clients WHERE id='{client_c}';")
    deleted = json.loads(sql(actor(owner,session,get)).stdout)['setup']
    assert deleted['selected_client_id'] is None and deleted['selected_client_unavailable'] is True
    update_b = f"SELECT public.put_recruiter_setup('Fictional Recruiter','Workspace','{client_b}',3);"
    assert json.loads(sql(actor(owner,session,update_b)).stdout)['setup']['revision'] == 4
    sql(f"UPDATE public.talent_clients SET owner_id='{other}' WHERE id='{client_b}';")
    stale = json.loads(sql(actor(owner,session,get)).stdout)['setup']
    assert stale['selected_client_id'] is None and stale['selected_client_unavailable'] is True
    sql(f"UPDATE public.talent_clients SET owner_id='{owner}' WHERE id='{client_b}';")
    assert json.loads(sql(actor(owner,session,get)).stdout)['setup']['selected_client_id'] == client_b
    sql("UPDATE talent_private.m9_access_gate SET enabled=true;")
    denied(actor(owner,session,get),'Recruiter setup unavailable')
    # Only the authorized administrator issues the exact scoped recruiter
    # assignment; registration and profile setup do not create grants.
    sql(f"UPDATE auth.mfa_factors SET status='verified' WHERE id='{admin_factor}';")
    grant = str(uuid4()); req = str(uuid4())
    issue = f"SELECT public.m9_access_grant('{grant}','{req}','{owner}','{client_a}','{job_a}','recruiter',NULL);"
    denied(actor(other,other_session,issue),'Administrator verification required')
    granted = json.loads(sql(actor(admin,admin_session,issue,aal='aal2')).stdout)
    assert granted['subject_id'] == owner and granted['client_id'] == client_a and granted['job_id'] == job_a
    assert json.loads(sql(actor(admin,admin_session,issue,aal='aal2')).stdout) == granted
    stale = json.loads(sql(actor(owner,session,get)).stdout)['setup']
    assert stale['selected_client_id'] is None and stale['selected_client_unavailable'] is True
    denied(actor(owner,session,f"SELECT public.put_recruiter_setup('Fictional Recruiter','Workspace','{client_b}',2);"),'Recruiter setup unavailable')
    scoped = f"SELECT public.put_recruiter_setup('Fictional Recruiter','Workspace','{client_a}',4);"
    saved = json.loads(sql(actor(owner,session,scoped)).stdout)['setup']
    assert saved['selected_client_id'] == client_a and saved['revision'] == 5
    assert json.loads(sql(actor(owner,session,get)).stdout)['setup'] == saved
    denied(actor(other,other_session,get),'Recruiter setup unavailable')
    revoke = str(uuid4())
    sql(actor(admin,admin_session,f"SELECT public.m9_access_revoke('{grant}','{client_a}','{job_a}',1,'{revoke}');",aal='aal2'))
    denied(actor(owner,session,get),'Recruiter setup unavailable')
    sql("UPDATE talent_private.m9_access_gate SET enabled=false;")
    sql(f"UPDATE auth.users SET banned_until=now()+interval '1 hour' WHERE id='{owner}';")
    denied(actor(owner,session,get),'Recruiter session expired or invalid')
    sql(f"UPDATE auth.users SET banned_until=NULL,deleted_at=now() WHERE id='{owner}';")
    denied(actor(owner,session,get),'Recruiter session expired or invalid')
    sql(f"UPDATE auth.users SET deleted_at=NULL,email_confirmed_at=NULL WHERE id='{owner}';")
    assert json.loads(sql(actor(owner,session,get)).stdout)['setup']['owner_id'] == owner
    sql("UPDATE talent_private.m9_access_gate SET enabled=true;")
    denied(actor(owner,session,get),'Session unavailable')
    sql("UPDATE talent_private.m9_access_gate SET enabled=false;")
    sql(f"UPDATE auth.users SET email_confirmed_at=now() WHERE id='{owner}'; DELETE FROM auth.sessions WHERE id='{session}';")
    denied(actor(owner,session,get),'Recruiter session expired or invalid')
    # Concurrent first creation for the same actor serializes and returns one id.
    start = actor(third,third_session,"BEGIN; SELECT public.put_recruiter_setup('Third',NULL,NULL,0); SELECT 'locked'; SELECT pg_sleep(3); COMMIT;")
    first = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    first.stdin.write(start+'\n'); first.stdin.close()
    ready,_,_ = select.select([first.stdout],[],[],15)
    if not ready: raise AssertionError('First creation did not return.')
    initial = json.loads(first.stdout.readline())['setup']
    if first.stdout.readline().strip() != 'locked': raise AssertionError('Transaction did not lock.')
    second = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    second.stdin.write(actor(third,third_session,"SELECT public.put_recruiter_setup('Third',NULL,NULL,0);")+'\n'); second.stdin.close()
    time.sleep(.5)
    assert second.poll() is None
    assert first.wait(timeout=15) == 0 and second.wait(timeout=15) == 0
    assert json.loads(second.stdout.read())['setup'] == initial
    print('PASS: recruiter setup authorization, owner scope, replay, stale changes, revocation and concurrent creation')
finally:
    if started:
        subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
