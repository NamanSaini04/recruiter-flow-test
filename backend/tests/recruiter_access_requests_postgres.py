"""Run on a cached, network-disabled disposable PostgreSQL container only."""
import os, select, subprocess
from pathlib import Path
from uuid import uuid4
root = Path(__file__).resolve().parents[2]
name = 'access-request-' + uuid4().hex[:12]
env = {k:v for k,v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker = ['docker','--host=unix:///var/run/docker.sock']
psql = docker + ['exec','-i',name,'psql','-X','-qAt','-U','postgres','-v','ON_ERROR_STOP=1']
def sql(text, failed=False):
 p = subprocess.run(psql, input=text, text=True, env=env, capture_output=True, timeout=30)
 if (p.returncode != 0) != failed: raise AssertionError(p.stderr[-1000:])
 return p.stdout.strip()
try:
 subprocess.run(docker+['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'],env=env,check=True,stdout=subprocess.DEVNULL)
 import time
 for _ in range(60):
  if subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0: break
  time.sleep(.5)
 else: raise RuntimeError('database unavailable')
 sql('CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role; CREATE SCHEMA talent_private;')
 sql((root/'supabase/migrations/20261223000200_hunt_candidates.sql').read_text().split('CREATE TABLE public.talent_hunt_candidates')[0])
 sql((root/'supabase/migrations/20261224003000_recruiter_access_requests.sql').read_text())
 call="public.submit_recruiter_access_request('Fictional Name','fictional@example.com','Fictional Company','Agency')"
 for role in ('anon','authenticated'):
  sql(f'SET ROLE {role}; SELECT {call};',True)
  sql(f'SET ROLE {role}; SELECT * FROM talent_private.recruiter_access_requests;',True)
 sql('SET ROLE service_role; SELECT * FROM talent_private.recruiter_access_requests;',True)
 assert sql(f'SET ROLE service_role; SELECT {call};')=='t'
 assert sql("SET ROLE service_role; SELECT public.submit_recruiter_access_request('Other','fictional@example.com','Changed','Other');")=='t'
 assert sql("SELECT count(*) || ':' || min(full_name) FROM talent_private.recruiter_access_requests;")=='1:Fictional Name'
 sql("SET ROLE service_role; SELECT public.submit_recruiter_access_request('Bad','invalid','Company','Agency');",True)
 sql("SET ROLE service_role; SELECT public.submit_recruiter_access_request(U&'bad\\202Ename','f@example.com','Company','Agency');",True)
 proc = subprocess.Popen(psql, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
 proc.stdin.write("SET ROLE service_role; BEGIN; SELECT public.submit_recruiter_access_request('First','race@example.com','Company','Agency'); SELECT 'locked'; SELECT pg_sleep(2); COMMIT;\n")
 proc.stdin.close()
 ready, _, _ = select.select([proc.stdout], [], [], 15)
 if not ready or proc.stdout.readline().strip() != 't' or proc.stdout.readline().strip() != 'locked':
  proc.kill(); raise AssertionError('Concurrent test did not acquire lock')
 assert sql("SET ROLE service_role; SELECT public.submit_recruiter_access_request('Second','race@example.com','Changed','Other');") == 't'
 if proc.wait(timeout=15): raise AssertionError('Concurrent first request failed')
 assert sql("SELECT full_name FROM talent_private.recruiter_access_requests WHERE email='race@example.com';") == 'First'
 sql("INSERT INTO talent_private.recruiter_access_requests(full_name,email,company,organisation_type) SELECT 'Fictional', n::text || '@example.com','Company','Agency' FROM generate_series(1,98) n;")
 sql("SET ROLE service_role; SELECT public.submit_recruiter_access_request('Fictional','overflow@example.com','Company','Agency');",True)
 assert sql(f'SET ROLE service_role; SELECT {call};')=='t'
 print('PASS: private access requests, ACLs, validation, duplicate preservation and durable quota')
finally:
 subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
