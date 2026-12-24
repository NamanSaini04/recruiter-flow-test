"""Fictional applicant-read checks in isolated PostgreSQL and PostgREST.

This standalone harness is not the independent verification runner and does
not use real Supabase, candidate data or an external provider.
"""
import base64, hashlib, hmac, json, os, select, subprocess, time, uuid
from pathlib import Path
root=Path(os.environ.get('M9_TEST_REPO',str(Path(__file__).resolve().parents[2]))).resolve()
guard=Path(os.environ.get('M9_TEST_MIGRATION',str(root/'supabase/migrations/20261224002400_module9_applicant_read_guard.sql'))).read_text(); listing=''
docker=['docker','--host=unix:///var/run/docker.sock']; name='applicant-rls-'+uuid.uuid4().hex[:10]; net=name+'-net'; rest=name+'-rest'
env={k:v for k,v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
owner='00000000-0000-4000-8000-000000000001'; sid='00000000-0000-4000-8000-000000000002'; other='00000000-0000-4000-8000-000000000003'; osid='00000000-0000-4000-8000-000000000004'; admin='00000000-0000-4000-8000-000000000005'; asid='00000000-0000-4000-8000-000000000006'; job='00000000-0000-4000-8000-000000000007'; client='00000000-0000-4000-8000-000000000008'; other_client='00000000-0000-4000-8000-000000000012'; app='00000000-0000-4000-8000-000000000009'

def run(args,**kwargs): return subprocess.run(docker+args,env=env,check=True,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**kwargs)
def sql(q,fail=False):
 p=subprocess.run(docker+['exec','-i',name,'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres'],input=q,text=True,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15)
 if not fail and p.returncode: raise AssertionError(p.stderr[-1500:])
 if fail and not p.returncode: raise AssertionError('Expected SQL denial')
 return p.stdout.strip()
def as_actor(uid,session,stmt):
 claims=json.dumps({'role':'authenticated','sub':uid,'session_id':session,'aal':'aal2'},separators=(',',':'))
 return f"SET ROLE authenticated; SET request.jwt.claims='{claims}'; {stmt}"
def visible(uid=owner,session=sid):return sql(as_actor(uid,session,'BEGIN READ ONLY; SELECT count(*) FROM public.talent_applications; COMMIT;'))
def page(uid=owner,session=sid):return json.loads(sql(as_actor(uid,session,f"BEGIN READ ONLY; SELECT public.m9_list_job_applications('{client}','{job}',25,0); COMMIT;")))
def expect(value,actual):
 if value!=actual: raise AssertionError(f'Expected {value!r}, got {actual!r}')
def init():
 setup=f'''CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
 CREATE ROLE authenticator LOGIN PASSWORD 'fixture-password'; GRANT anon,authenticated TO authenticator;
 CREATE SCHEMA auth; CREATE SCHEMA talent_private; GRANT USAGE ON SCHEMA auth,talent_private TO authenticated; GRANT USAGE ON SCHEMA public TO anon,authenticated,service_role;
 CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
 CREATE TABLE auth.sessions(id uuid PRIMARY KEY,user_id uuid,not_after timestamptz);
 CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('request.jwt.claims',true),'')::jsonb $$;
 CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(auth.jwt()->>'sub','')::uuid $$;
 GRANT EXECUTE ON FUNCTION auth.uid(),auth.jwt() TO authenticated;
 CREATE TABLE public.talent_clients(id uuid PRIMARY KEY,owner_id uuid NOT NULL,UNIQUE(id,owner_id));
 CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL,owner_id uuid NOT NULL,status text DEFAULT 'Active', FOREIGN KEY(client_id,owner_id) REFERENCES public.talent_clients(id,owner_id) ON DELETE CASCADE);
 CREATE TABLE public.talent_applications(id uuid PRIMARY KEY,job_id uuid,candidate_name text,candidate_email text DEFAULT 'fictional@example.test',cv_size_bytes integer DEFAULT 10,answers jsonb DEFAULT '[]'::jsonb,screening_revision integer DEFAULT 1,status text DEFAULT 'Applied',submitted_at timestamptz DEFAULT now());
 CREATE TABLE talent_private.m9_admins(user_id uuid PRIMARY KEY);
 CREATE TABLE talent_private.m9_access_gate(singleton boolean PRIMARY KEY,enabled boolean); INSERT INTO talent_private.m9_access_gate VALUES(true,false);
 CREATE TABLE talent_private.m9_apply_review_gate(singleton boolean PRIMARY KEY,cutover text,access_enabled boolean); INSERT INTO talent_private.m9_apply_review_gate VALUES(true,'unknown',false);
 CREATE TABLE talent_private.m9_grants(subject_id uuid,subject_ref uuid,job_id uuid,job_ref uuid,client_id uuid,role_name text,release_version int,state text,id uuid DEFAULT gen_random_uuid());
 CREATE TABLE talent_private.m9_access_events(subject_id uuid,action text,grant_id uuid,client_id uuid,job_id uuid,role_name text,release_version int);
 INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
 INSERT INTO auth.sessions(id,user_id) VALUES ('{sid}','{owner}'),('{osid}','{other}'),('{asid}','{admin}');
 INSERT INTO public.talent_clients VALUES ('{client}','{owner}'),('{other_client}','{other}');
 INSERT INTO public.talent_roles(id,client_id,owner_id) VALUES ('{job}','{client}','{owner}');
 INSERT INTO public.talent_applications(id,job_id,candidate_name) VALUES ('{app}','{job}','Fictional candidate');
 ALTER TABLE public.talent_roles ENABLE ROW LEVEL SECURITY; ALTER TABLE public.talent_applications ENABLE ROW LEVEL SECURITY;
 GRANT SELECT ON public.talent_roles,public.talent_applications TO authenticated;
 GRANT SELECT,INSERT ON public.talent_applications TO service_role;
 CREATE POLICY role_read ON public.talent_roles FOR SELECT TO authenticated USING (owner_id=auth.uid());
 CREATE POLICY application_owner_read ON public.talent_applications FOR SELECT TO authenticated USING
   (EXISTS(SELECT 1 FROM public.talent_roles r WHERE r.id=talent_applications.job_id AND r.owner_id=auth.uid()));
 '''
 sql(setup)
 sql((root/'supabase/migrations/20261224001200_recruiter_account_status_guard.sql').read_text())
 sql('REVOKE ALL ON FUNCTION talent_private.active_recruiter_session() FROM PUBLIC,anon,authenticated,service_role; GRANT EXECUTE ON FUNCTION talent_private.active_recruiter_session() TO authenticated; CREATE POLICY active_session ON public.talent_applications AS RESTRICTIVE FOR SELECT TO authenticated USING (talent_private.active_recruiter_session());')
 source=(root/'supabase/migrations/20261224000800_module9_access_foundation.sql').read_text()
 start=source.index('CREATE FUNCTION talent_private.m9_detach_reassigned_job()');end=source.index('-- This explicit, audited bootstrap',start)
 sql(source[start:end]);sql(guard);sql(listing)

def baseline():
 expect('0',visible()); expect('unavailable',page()['access']); sql("UPDATE talent_private.m9_apply_review_gate SET cutover='legacy';"); expect('1',visible());expect('available',page()['access']); expect('0',visible(other,osid));expect('unavailable',page(other,osid)['access'])
 # Registered administrators are denied even with AAL2 and owned records.
 sql(f"INSERT INTO talent_private.m9_admins VALUES ('{owner}');"); expect('0',visible());expect('unavailable',page()['access']);sql('DELETE FROM talent_private.m9_admins;')
 # ACLs: no anonymous helper or direct table access, privileged service can submit fictional data.
 sql(f"SET ROLE anon; SELECT * FROM talent_private.m9_applicant_read_allowed('{job}');",True)
 sql(f"SET ROLE service_role; SELECT * FROM talent_private.m9_applicant_read_allowed('{job}');",True)
 sql('SET ROLE authenticated; SELECT * FROM talent_private.m9_grants;',True)
 sql('SET ROLE anon; SELECT * FROM public.talent_applications;',True)
 sql(f"SET ROLE anon; SELECT public.m9_list_job_applications('{client}','{job}',25,0);",True)
 sql(f"SET ROLE service_role; SELECT public.m9_list_job_applications('{client}','{job}',25,0);",True)
 sql(f"SET ROLE service_role; INSERT INTO public.talent_applications(id,job_id,candidate_name) VALUES ('00000000-0000-4000-8000-000000000010','{job}','Fictional service submission');")
 sql("DELETE FROM public.talent_applications WHERE candidate_name='Fictional service submission';")
 sql("UPDATE talent_private.m9_apply_review_gate SET cutover='enforced',access_enabled=true;"); expect('0',visible())
 sql('UPDATE talent_private.m9_access_gate SET enabled=true;');expect('0',visible())
 sql(f"INSERT INTO talent_private.m9_grants(subject_id,subject_ref,job_id,job_ref,client_id,role_name,release_version,state) VALUES ('{owner}','{owner}','{job}','{job}','{client}','recruiter',NULL,'active');");expect('1',visible());expect(1,len(page()['applications']))
 sql('DELETE FROM public.talent_applications;');expect({'access':'available','applications':[],'has_more':False},page());sql(f"INSERT INTO public.talent_applications(id,job_id,candidate_name) VALUES ('{app}','{job}','Fictional candidate');")
 sql("UPDATE talent_private.m9_grants SET role_name='interviewer';");expect('0',visible())
 sql("UPDATE talent_private.m9_grants SET role_name='recruiter',client_id='00000000-0000-4000-8000-000000000011';");expect('0',visible())
 sql(f"UPDATE public.talent_roles SET owner_id='{other}' WHERE id='{job}';",True)
 sql(f"UPDATE public.talent_clients SET owner_id='{other}' WHERE id='{client}';",True)
 sql(f"UPDATE talent_private.m9_grants SET client_id='{client}'; UPDATE public.talent_roles SET client_id='{other_client}',owner_id='{other}' WHERE id='{job}';");expect('0',visible());expect('unavailable',page()['access'])
 sql(f"UPDATE public.talent_roles SET client_id='{client}',owner_id='{owner}' WHERE id='{job}';");expect('0',visible());expect('1',sql("SELECT count(*) FROM talent_private.m9_access_events WHERE action='scope_detached';"))
 sql(f"DELETE FROM talent_private.m9_grants; INSERT INTO talent_private.m9_grants(subject_id,subject_ref,job_id,job_ref,client_id,role_name,release_version,state) VALUES ('{owner}','{owner}','{job}','{job}','{client}','recruiter',NULL,'active');");expect('1',visible())
 # Enforced access additionally requires a confirmed, current account.
 sql(f"UPDATE auth.users SET email_confirmed_at=NULL WHERE id='{owner}';");expect('0',visible());expect('unavailable',page()['access'])
 sql(f"UPDATE auth.users SET email_confirmed_at=now(),deleted_at=now() WHERE id='{owner}';");expect('0',visible());expect('unavailable',page()['access'])
 sql(f"UPDATE auth.users SET deleted_at=NULL WHERE id='{owner}';")
 # The listing requires an active job; the underlying SELECT preserves the
 # original RLS policy's broader inactive-job behavior.
 sql(f"UPDATE public.talent_roles SET status='Closed' WHERE id='{job}';");expect('1',visible());expect('unavailable',page()['access'])
 sql(f"UPDATE public.talent_roles SET status='Active' WHERE id='{job}';")
 sql(f"UPDATE auth.users SET banned_until=now()+interval '1 day' WHERE id='{owner}';");expect('0',visible())
 sql(f"UPDATE auth.users SET banned_until=NULL WHERE id='{owner}'; DELETE FROM auth.sessions WHERE id='{sid}';");expect('0',visible())
 sql(f"INSERT INTO auth.sessions VALUES ('{sid}','{owner}',NULL);");expect('1',visible())
 sql("UPDATE talent_private.m9_apply_review_gate SET access_enabled=false;");expect('0',visible())
 sql("UPDATE talent_private.m9_apply_review_gate SET access_enabled=true;");expect('1',visible())
 # RR reader pins a previous snapshot; revoke does not wait for read-only auth.
 p=subprocess.Popen(docker+['exec','-i',name,'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
 p.stdin.write(as_actor(owner,sid,'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SELECT count(*) FROM public.talent_applications;')+'\n');p.stdin.flush()
 ready,_,_=select.select([p.stdout],[],[],10)
 if not ready:raise AssertionError('Snapshot reader stalled')
 expect('1',p.stdout.readline().strip());sql("UPDATE talent_private.m9_grants SET state='revoked';");expect('0',visible())
 p.stdin.write('SELECT count(*) FROM public.talent_applications; COMMIT;\n');p.stdin.close();expect('1',p.stdout.readline().strip())
 if p.wait(timeout=10):raise AssertionError(p.stderr.read())
 sql("UPDATE talent_private.m9_grants SET state='active';")
 # Gate and owner changes are visible to newly started statements, while an
 # already-open RR transaction consistently sees its original status + rows.
 for change, restore in (("UPDATE talent_private.m9_apply_review_gate SET access_enabled=false;", "UPDATE talent_private.m9_apply_review_gate SET access_enabled=true;"),
                         (f"UPDATE public.talent_roles SET client_id='{other_client}',owner_id='{other}' WHERE id='{job}';",f"UPDATE public.talent_roles SET client_id='{client}',owner_id='{owner}' WHERE id='{job}';")):
  reader=subprocess.Popen(docker+['exec','-i',name,'psql','-X','-qAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
  query=f"SELECT public.m9_list_job_applications('{client}','{job}',25,0)->>'access';"
  reader.stdin.write(as_actor(owner,sid,'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; '+query)+'\n');reader.stdin.flush()
  ready,_,_=select.select([reader.stdout],[],[],10)
  if not ready:raise AssertionError('Snapshot listing stalled')
  expect('available',reader.stdout.readline().strip());sql(change);expect('unavailable',page()['access'])
  reader.stdin.write(query+' COMMIT;\n');reader.stdin.close();expect('available',reader.stdout.readline().strip())
  if reader.wait(timeout=10):raise AssertionError(reader.stderr.read())
  sql(restore)
  if visible()=='0':sql(f"DELETE FROM talent_private.m9_grants; INSERT INTO talent_private.m9_grants(subject_id,subject_ref,job_id,job_ref,client_id,role_name,release_version,state) VALUES ('{owner}','{owner}','{job}','{job}','{client}','recruiter',NULL,'active');")
 print('PASS: synthetic read-only RLS, ACL, service submission, owner, Admin and MVCC checks')

def token(uid,session):
 enc=lambda x:base64.urlsafe_b64encode(x).rstrip(b'=')
 head=enc(json.dumps({'alg':'HS256','typ':'JWT'},separators=(',',':')).encode());body=enc(json.dumps({'role':'authenticated','sub':uid,'session_id':session,'aal':'aal2','exp':int(time.time())+300},separators=(',',':')).encode());data=head+b'.'+body
 return (data+b'.'+enc(hmac.new(b'local-fictional-secret-32-bytes!!',data,hashlib.sha256).digest())).decode()
def http(path,uid=owner,session=sid,method='GET',body=None):
 data=json.dumps(body,separators=(',',':')) if body is not None else ''
 request=f'{method} {path} HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {token(uid,session)}\r\nContent-Type: application/json\r\nContent-Length: {len(data.encode())}\r\nConnection: close\r\n\r\n{data}'
 out=run(['exec','-i',name,'bash','-c','exec 3<>/dev/tcp/'+rest+'/3000; cat >&3; cat <&3'],input=request).stdout
 head,body=out.split('\r\n\r\n',1) if '\r\n\r\n' in out else out.split('\n\n',1)
 if '200 OK' not in head:raise AssertionError('PostgREST status: '+head.splitlines()[0])
 return json.loads(body)
def get(uid,session):return http('/talent_applications?select=id',uid,session)
def rpc(method='GET',uid=owner,session=sid):
 params={'p_client_id':client,'p_job_id':job,'p_limit':25,'p_offset':0}
 path='/rpc/m9_list_job_applications'
 if method=='GET':return http(path+'?'+'&'.join(f'{k}={v}' for k,v in params.items()),uid,session)
 return http(path,uid,session,'POST',params)

def postgrest():
 run(['run','-d','--rm','--pull=never','--name',rest,'--network',net,'-e',f'PGRST_DB_URI=postgres://authenticator:fixture-password@{name}:5432/postgres','-e','PGRST_DB_SCHEMAS=public','-e','PGRST_DB_ANON_ROLE=anon','-e','PGRST_JWT_SECRET=local-fictional-secret-32-bytes!!','ghcr.io/supabase/postgrest:v16.8'])
 for _ in range(50):
  try:
   if len(get(owner,sid))==1:break
  except (subprocess.SubprocessError,OSError,ValueError,AssertionError):pass
  time.sleep(.2)
 else:raise AssertionError('PostgREST did not start')
 expect(1,len(rpc()['applications']));expect(rpc(),rpc('POST'));expect('unavailable',rpc(uid=other,session=osid)['access']);expect(0,len(get(other,osid)));sql("UPDATE talent_private.m9_apply_review_gate SET cutover='unknown',access_enabled=false;");expect(0,len(get(owner,sid)));expect('unavailable',rpc()['access'])
 sql("UPDATE talent_private.m9_apply_review_gate SET cutover='enforced',access_enabled=false;");expect(0,len(get(owner,sid)));expect('unavailable',rpc('POST')['access'])
 sql("UPDATE talent_private.m9_apply_review_gate SET cutover='legacy';");expect(1,len(get(owner,sid)));expect('available',rpc()['access'])
 sql(f"INSERT INTO talent_private.m9_admins VALUES ('{owner}');");expect(0,len(get(owner,sid)));expect('unavailable',rpc()['access'])
 print('PASS: internal-only PostgREST GET/POST enforced, paused, legacy, other owner and Admin denial')

try:
 # Separate network-disabled PostgreSQL test, then disposable internal-only pair.
 run(['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'])
 for _ in range(60):
  try:run(['exec',name,'pg_isready','-U','postgres']);break
  except subprocess.CalledProcessError:time.sleep(.25)
 else:raise AssertionError('Postgres did not start')
 expect('none',run(['inspect','--format','{{.HostConfig.NetworkMode}}',name]).stdout.strip())
 init();baseline()
 # Start a fresh fixture on an internal-only network without published ports.
 run(['rm','-f',name]);run(['network','create','--internal',net])
 run(['run','-d','--rm','--pull=never','--name',name,'--network',net,'-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'])
 for _ in range(60):
  try:run(['exec',name,'pg_isready','-U','postgres']);break
  except subprocess.CalledProcessError:time.sleep(.25)
 else:raise AssertionError('Internal Postgres did not start')
 init();sql(f"UPDATE talent_private.m9_apply_review_gate SET cutover='enforced',access_enabled=true; UPDATE talent_private.m9_access_gate SET enabled=true; INSERT INTO talent_private.m9_grants(subject_id,subject_ref,job_id,job_ref,client_id,role_name,release_version,state) VALUES ('{owner}','{owner}','{job}','{job}','{client}','recruiter',NULL,'active');");postgrest()
finally:
 for c in (rest,name):subprocess.run(docker+['rm','-f',c],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 subprocess.run(docker+['network','rm',net],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
