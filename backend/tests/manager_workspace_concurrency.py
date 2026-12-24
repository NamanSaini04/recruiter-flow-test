"""Overlapping fictional manager operations in the dedicated offline container."""
import os
import re
import subprocess
import sys
import time
from uuid import uuid4

name = sys.argv[1]
if not re.fullmatch(r'codex-manager-workspace-[a-f0-9]{12}', name):
    raise SystemExit('Dedicated manager test container required.')
env = {k: v for k, v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker = ['docker','--host=unix:///var/run/docker.sock']
if subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',name], env=env, text=True).strip() != 'none':
    raise SystemExit('Container must have networking disabled.')
base=docker+['exec','-i',name,'psql','-X','-qAt','-U','postgres','-d','assessment_generation_test','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose']
owner="SET test.actor='00000000-0000-4000-8000-000000000002'; SET test.session='00000000-0000-4000-8000-000000000001'; SET ROLE authenticated; "
manager="SET test.actor='60000000-0000-4000-8000-000000000001'; SET test.session='60000000-0000-4000-8000-000000000003'; SET ROLE authenticated; "
client='00000000-0000-4000-8000-000000000004'; job='00000000-0000-4000-8000-000000000003'
owner_id='00000000-0000-4000-8000-000000000002'; owner_sid='00000000-0000-4000-8000-000000000001'
manager_id='60000000-0000-4000-8000-000000000001'; manager_sid='60000000-0000-4000-8000-000000000003'
candidate='00000000-0000-4000-8000-000000000005'

def sql(statement, *, prefix='', failure=None):
    p=subprocess.run(base+['-c',prefix+statement],env=env,text=True,capture_output=True,timeout=15)
    if failure is None:
        assert p.returncode==0,p.stderr[-1000:]
    else:
        assert p.returncode and failure in p.stderr,(failure,p.stderr[-1000:])
    return p.stdout.strip()

def prepare(invite, digest):
    sql(f"SELECT public.manager_create_invite('{client}','{job}',1,'{invite}','{manager_id}',repeat('{digest}',64),'{owner_id}','{owner_sid}');",prefix='SET ROLE service_role; ')
    sql(f"SELECT public.manager_redeem_invite('{invite}',repeat('{digest}',64),'{manager_id}','{manager_sid}');",prefix='SET ROLE service_role; ')

def held(statement, verify):
    app='codex_manager_'+uuid4().hex
    proc=subprocess.Popen(docker+['exec','-e',f'PGAPPNAME={app}','-i',name,'psql','-X','-qAt','-U','postgres','-d','assessment_generation_test','-v','ON_ERROR_STOP=1','-c',statement],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
    try:
        for _ in range(100):
            if proc.poll() is not None: raise AssertionError(proc.stderr.read())
            if sql(f"SELECT count(*) FROM pg_stat_activity WHERE application_name='{app}' AND wait_event='PgSleep';") == '1': break
            time.sleep(.1)
        else: raise AssertionError('Could not confirm held transaction.')
        verify()
        _,err=proc.communicate(timeout=12)
        assert proc.returncode==0,err
    finally:
        if proc.poll() is None:
            proc.terminate(); proc.communicate(timeout=10)

invite='62000000-0000-4000-8000-000000000002'; prepare(invite,'b')
feedback=f"SELECT public.manager_write_feedback('{invite}','apply','{candidate}',0,'63000000-0000-4000-8000-000000000010','Fictional evidence','','');"
revoke=f"SELECT public.manager_revoke_access('{client}','{job}','{invite}',2,'64000000-0000-4000-8000-000000000010');"
held('BEGIN; '+manager+f"SELECT public.manager_get_release('{invite}'); SELECT pg_sleep(4); COMMIT;",
     lambda:sql(f"SET lock_timeout='500ms'; UPDATE auth.users SET banned_until=now()+interval '1 hour' WHERE id='{manager_id}';",failure='55P03'))
held('BEGIN; '+manager+f"SELECT public.manager_get_release('{invite}'); SELECT pg_sleep(4); COMMIT;",
     lambda:sql(f"SET lock_timeout='500ms'; UPDATE auth.users SET banned_until=now()+interval '1 hour' WHERE id='{owner_id}';",failure='55P03'))
held('BEGIN; '+manager+feedback+' SELECT pg_sleep(4); COMMIT;',lambda:sql("SET lock_timeout='500ms'; "+revoke,prefix=owner,failure='55P03'))
sql(revoke,prefix=owner)
sql(f"SELECT public.manager_get_release('{invite}');",prefix=manager,failure='PT404')

invite='62000000-0000-4000-8000-000000000003'; prepare(invite,'c')
revoke=f"SELECT public.manager_revoke_access('{client}','{job}','{invite}',2,'64000000-0000-4000-8000-000000000011');"
held('BEGIN; '+owner+revoke+' SELECT pg_sleep(4); COMMIT;',lambda:sql("SET lock_timeout='500ms'; SELECT public.manager_get_release('"+invite+"');",prefix=manager,failure='55P03'))
sql(f"SELECT public.manager_get_release('{invite}');",prefix=manager,failure='PT404')
print('PASS: Auth-account changes and revocation serialize with manager read and feedback')

from concurrent.futures import ThreadPoolExecutor
import json
import threading

invite='62000000-0000-4000-8000-000000000006'; prepare(invite,'f')
barrier=threading.Barrier(2)
def raced(request_id, text):
    barrier.wait(timeout=5)
    statement=(f"SELECT public.manager_write_feedback('{invite}','apply','{candidate}',0,'{request_id}',"
               f"'{text}','','');")
    return subprocess.run(base+['-c',manager+statement],env=env,text=True,capture_output=True,timeout=20)
with ThreadPoolExecutor(max_workers=2) as pool:
    first=pool.submit(raced,'63000000-0000-4000-8000-000000000020','Fictional first')
    second=pool.submit(raced,'63000000-0000-4000-8000-000000000021','Fictional second')
    outcomes=[first.result(),second.result()]
assert sum(p.returncode==0 for p in outcomes)==1
assert all(p.returncode==0 or 'PT409' in p.stderr for p in outcomes)
assert sql(f"SELECT count(*) FROM talent_private.manager_feedback WHERE invitation_id='{invite}';")=='1'
sql(f"SELECT public.manager_revoke_access('{client}','{job}','{invite}',2,'64000000-0000-4000-8000-000000000012');",prefix=owner)

invite='62000000-0000-4000-8000-000000000007'; prepare(invite,'1')
barrier=threading.Barrier(2)
with ThreadPoolExecutor(max_workers=2) as pool:
    first=pool.submit(raced,'63000000-0000-4000-8000-000000000022','Fictional same')
    second=pool.submit(raced,'63000000-0000-4000-8000-000000000022','Fictional same')
    outcomes=[first.result(),second.result()]
assert all(p.returncode==0 for p in outcomes),[p.stderr for p in outcomes]
assert json.loads(outcomes[0].stdout)==json.loads(outcomes[1].stdout)
assert sql(f"SELECT count(*) FROM talent_private.manager_feedback WHERE invitation_id='{invite}';")=='1'
print('PASS: concurrent feedback is stale-safe and same-ID idempotent')
sql(f"SELECT public.manager_revoke_access('{client}','{job}','{invite}',2,'64000000-0000-4000-8000-000000000013');",prefix=owner)

barrier=threading.Barrier(2)
def issue(invitation, digest):
    barrier.wait(timeout=5)
    statement=f"SELECT public.manager_create_invite('{client}','{job}',1,'{invitation}','{manager_id}',repeat('{digest}',64),'{owner_id}','{owner_sid}');"
    return subprocess.run(base+['-c','SET ROLE service_role; '+statement],env=env,text=True,capture_output=True,timeout=20)
with ThreadPoolExecutor(max_workers=2) as pool:
    first=pool.submit(issue,'62000000-0000-4000-8000-000000000008','2')
    second=pool.submit(issue,'62000000-0000-4000-8000-000000000009','3')
    outcomes=[first.result(),second.result()]
assert sum(p.returncode==0 for p in outcomes)==1
assert all(p.returncode==0 or 'PT409' in p.stderr for p in outcomes)
assert sql(f"SELECT count(*) FROM talent_private.manager_access WHERE job_id='{job}' AND version=1 AND manager_id='{manager_id}' AND state='pending' AND expires_at>clock_timestamp();")=='1'
print('PASS: concurrent invitations cannot create duplicate effective access')
