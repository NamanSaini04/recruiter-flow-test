"""Synthetic migration/RPC checks against an explicitly named disposable container.

See PSYCH_DATABASE_TESTING.md. No live Supabase or external network is used.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]

if len(sys.argv) != 2 or not sys.argv[1].startswith('codex-psych-'):
    raise SystemExit('Require a uniquely named disposable codex-psych-* container.')
container = sys.argv[1]
env = dict(os.environ)
for key in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH'):
    env.pop(key, None)
docker = ['docker','--host=unix:///var/run/docker.sock']
if subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',container],env=env,text=True).strip() != 'none':
    raise SystemExit('Container must have networking disabled.')
base = docker+['exec','-i',container,'psql','-X','-qAt','-U','postgres','-d','bulk_assessment_test','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose']

def run(sql, role=None, error=None):
    prefix = ''
    if role == 'owner':
        prefix = f"SET test.actor='{owner}'; SET test.session='{session}'; SET ROLE authenticated; "
    elif role == 'other':
        prefix = "SET test.actor='00000000-0000-4000-8000-000000000008'; SET test.session='00000000-0000-4000-8000-000000000007'; SET ROLE authenticated; "
    elif role:
        prefix = f'SET ROLE {role}; '
    p = subprocess.run(base+['-c',prefix+sql],env=env,text=True,capture_output=True,timeout=20)
    if error is not None:
        assert p.returncode != 0 and error in p.stderr, (error,p.stderr[-700:])
        return None
    assert p.returncode == 0, p.stderr[-1000:]
    return json.loads(p.stdout.strip()) if p.stdout.strip() else None

def literal(x): return "'" + str(x).replace("'", "''") + "'"
def js(x): return literal(json.dumps(x,ensure_ascii=False,separators=(',',':'))) + '::jsonb'
def invoke(name,*args): return 'SELECT public.'+name+'('+','.join(args)+');'
owner='00000000-0000-4000-8000-000000000002'
session='00000000-0000-4000-8000-000000000001'
client='00000000-0000-4000-8000-000000000004'
job='00000000-0000-4000-8000-000000000003'
apply='00000000-0000-4000-8000-000000000101'
hunt='00000000-0000-4000-8000-000000000102'
template='10000000-0000-4000-8000-000000000001'
assignment='20000000-0000-4000-8000-000000000001'
second='20000000-0000-4000-8000-000000000002'
third='20000000-0000-4000-8000-000000000003'
hash1='a'*64; hash2='b'*64; hash3='c'*64; hash4='d'*64
spec={'title':'Fictional demonstration only','layer':'demo','source_version':'fictional-demo-v1','items':[
 {'id':'D-A1','part':'A','dimension':'Imaginary demo topic','stem':'Which fictional item would you choose?',
  'options':[{'id':str(i),'text':f'Fictional option {i}','score':i} for i in range(1,5)]},
 {'id':'D-B1','part':'B','pattern':'Fictional demo pattern','stem':'This is a fictional demo statement.'},
 {'id':'D-C1','part':'C','stem':'Write a fictional demo reflection.'}]}
responses=[{'item_id':q['id'],'value': q['options'][0]['id'] if q['part']=='A' else 3 if q['part']=='B' else 'Fictional reflection.'} for q in spec['items']]
result={'source_version':'fictional-demo-v1','notice':'Fictional demonstration; no validated result.'}
ownerargs=[literal(client),literal(job)]
save=invoke('psych_save_template',*ownerargs,literal(template),'0',literal('integrated'),literal('Fictional integration test'),js(spec),literal(owner),literal(session))
run(save,'service_role',error='PT503')
assert run("SELECT jsonb_build_object('table',has_table_privilege('authenticated','talent_private.psych_assignments','SELECT'),'save',has_function_privilege('authenticated','public.psych_save_template(uuid,uuid,uuid,integer,text,text,jsonb,uuid,uuid)','EXECUTE'),'candidate',has_function_privilege('authenticated','public.psych_candidate_context(text)','EXECUTE'),'assign',has_function_privilege('authenticated','public.psych_assign(uuid,uuid,uuid,text,uuid,uuid,integer,text,uuid,uuid)','EXECUTE'),'rotate',has_function_privilege('authenticated','public.psych_rotate_capability(uuid,uuid,uuid,text,bigint,integer,uuid,uuid)','EXECUTE')); ") == {'table':False,'save':False,'candidate':False,'assign':False,'rotate':False}
run('UPDATE talent_private.psych_dev_gate SET enabled=true;')
run(save,'authenticated',error='42501')
t=run(save,'service_role'); assert t['version']==1 and t['spec']==spec
listed = run(invoke('psych_list_templates',*ownerargs),'owner')
assert listed == {'templates':[{'id':template,'kind':'integrated','label':'Fictional integration test','version':1,'layer':'demo','source_version':'fictional-demo-v1'}]}
assert all(key not in json.dumps(listed) for key in ('spec','score','pattern','options','dimension','stem'))
run(invoke('psych_list_templates',*ownerargs),'other',error='PT404')
run(f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{apply}','{job}',1,'[]'); INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{hunt}','{job}','Fictional');")
def assign(a,kind,c,cap,actor=owner,sid=session): return invoke('psych_assign',*ownerargs,literal(a),literal(kind),literal(c),literal(template),'1',literal(cap),literal(actor),literal(sid))
run(assign(second,'hunt',hunt,hash3),'service_role',error='PT503')
run(assign(assignment,'apply',apply,hash1),'owner',error='42501')
run(assign(assignment,'apply',apply,hash1,owner,'00000000-0000-4000-8000-000000000007'),'service_role',error='PT401')
run(f"UPDATE auth.sessions SET not_after=clock_timestamp()-interval '1 second' WHERE id='{session}';")
run(assign(assignment,'apply',apply,hash1),'service_role',error='PT401')
run(f"UPDATE auth.sessions SET not_after=NULL WHERE id='{session}';")
run(assign(second,'apply',apply,hash3,'00000000-0000-4000-8000-000000000008','00000000-0000-4000-8000-000000000007'),'service_role',error='PT404')
a=run(assign(assignment,'apply',apply,hash1),'service_role'); assert a['link_revision']==0 and a['status']=='pending' and a['template_kind']=='integrated' and a['layer']=='demo' and 'capability_hash' not in a
assert run(assign(assignment,'apply',apply,hash1),'service_role')==a
run(assign(assignment,'apply',apply,hash2),'service_role',error='PT409')
run(invoke('psych_assign',*ownerargs,literal(assignment),literal('apply'),literal(apply),'NULL','1',literal(hash1),literal(owner),literal(session)),'service_role',error='PT422')
ctx=run(invoke('psych_candidate_context',literal(hash1)),'service_role')
assert ctx['spec']==spec and ctx['candidate_kind']=='apply'
assert len(ctx['presentation'])==len(spec['items'])
for q in ctx['presentation']:
    assert set(q)<= {'id','part','stem','options'}
    for option in q.get('options',[]): assert set(option)=={'id','text'}
request=str(uuid4())
def submit(cap,req,version,answers,res): return invoke('psych_submit',literal(cap),literal(req),str(version),js(answers),js(res))
invalid=deepcopy(responses); invalid[0]['value']='BAD'
run(submit(hash1,request,0,invalid,result),'service_role',error='PT422')
receipt=run(submit(hash1,request,0,responses,result),'service_role'); assert receipt=={'id':assignment,'status':'completed','response_version':1}
assert run(submit(hash1,request,0,responses,result),'service_role')==receipt
run(submit(hash1,request,0,invalid,result),'service_role',error='PT409')
run(submit(hash1,str(uuid4()),1,responses,result),'service_role',error='PT409')
rotate=lambda cap,rev: invoke('psych_rotate_capability',*ownerargs,literal(assignment),literal(cap),str(rev),'1',literal(owner),literal(session))
run(rotate(hash2,0),'owner',error='42501')
run(invoke('psych_rotate_capability',*ownerargs,literal(assignment),literal(hash2),'0','1',literal(owner),literal('00000000-0000-4000-8000-000000000007')),'service_role',error='PT401')
run(invoke('psych_rotate_capability',*ownerargs,literal(assignment),literal(hash2),'0','1',literal('00000000-0000-4000-8000-000000000008'),literal('00000000-0000-4000-8000-000000000007')),'service_role',error='PT404')
assert run(rotate(hash2,0),'service_role')['link_revision']==1
run(rotate(hash3,0),'service_role',error='PT409')
run(invoke('psych_candidate_context',literal(hash1)),'service_role',error='PT404')
run(rotate(hash1,1),'service_role',error='PT409')
assert run(submit(hash2,str(uuid4()),1,responses,result),'service_role')['response_version']==2
history=run(invoke('psych_get_history',*ownerargs,literal(assignment)),'owner')
assert [v['version'] for v in history['versions']]==[2,1] and history['versions'][0]['responses']==responses
assert all('capability' not in json.dumps(e) for e in (history,run(invoke('psych_list_assignments',*ownerargs,literal('apply'),literal(apply)),'owner')))
revoke=invoke('psych_revoke',*ownerargs,literal(assignment),'1','2')
assert run(revoke,'owner')['link_revision']==2
run(revoke,'owner',error='PT409')
assert run(invoke('psych_revoke',*ownerargs,literal(assignment),'2','2'),'owner')['status']=='revoked'
run(invoke('psych_candidate_context',literal(hash2)),'service_role',error='PT404')
# HUNT gate is independently disabled and protects even direct PostgREST RPCs.
run('UPDATE talent_private.psych_dev_gate SET hunt_enabled=true;')
run(assign(second,'hunt',hunt,hash3),'service_role')
run('UPDATE talent_private.psych_dev_gate SET hunt_enabled=false;')
for sql,role in [(invoke('psych_get_history',*ownerargs,literal(second)),'owner'),(invoke('psych_get_assignment',*ownerargs,literal(second)),'owner'),(invoke('psych_candidate_context',literal(hash3)),'service_role'),(submit(hash3,str(uuid4()),0,responses,result),'service_role')]: run(sql,role,error='PT503')
run('UPDATE talent_private.psych_dev_gate SET hunt_enabled=true;')
# Competing rotations serialize by row and only one revision wins.
run(assign(third,'apply',apply,hash4),'service_role')
def rotate3(cap):
    sql=invoke('psych_rotate_capability',*ownerargs,literal(third),literal(cap),'0','0',literal(owner),literal(session))
    return subprocess.run(base+['-c','SET ROLE service_role; '+sql],env=env,text=True,capture_output=True,timeout=20)
with ThreadPoolExecutor(max_workers=2) as pool: races=list(pool.map(rotate3,('e'*64,'f'*64)))
assert sum(p.returncode==0 for p in races)==1 and sum('PT409' in p.stderr for p in races)==1
winning='e'*64 if races[0].returncode==0 else 'f'*64

# Submit and recruiter rotation race on both revisions. If submit wins,
# rotation rejects stale response_version; if rotation wins, old capability fails.
fourth='20000000-0000-4000-8000-000000000004'
run(assign(fourth,'apply',apply,'1'*64),'service_role')
def request_raw(sql, role):
    if role == 'owner':
        prefix=f"SET test.actor='{owner}'; SET test.session='{session}'; SET ROLE authenticated; "
    else:
        prefix='SET ROLE service_role; '
    return subprocess.run(base+['-c',prefix+sql],env=env,text=True,capture_output=True,timeout=20)
with ThreadPoolExecutor(max_workers=2) as pool:
    one=pool.submit(request_raw,submit('1'*64,str(uuid4()),0,responses,result),'service_role')
    two=pool.submit(request_raw,invoke('psych_rotate_capability',*ownerargs,literal(fourth),literal('2'*64),'0','0',literal(owner),literal(session)),'service_role')
    outcome=[one.result(),two.result()]
assert sum(x.returncode==0 for x in outcome)==1
assert ('PT404' in outcome[0].stderr or 'PT409' in outcome[1].stderr)

# Simulate an in-flight candidate update. Submission must fail promptly rather
# than attach a result while the source row is locked or moving.
held=subprocess.Popen(base+['-c',f"BEGIN; UPDATE public.talent_applications SET job_id=job_id WHERE id='{apply}'; SELECT pg_advisory_lock(889,8); SELECT pg_sleep(3); COMMIT;"],env=env,text=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
deadline=time.monotonic()+8
while time.monotonic()<deadline:
    if run("SELECT to_jsonb(EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=889 AND objid=8 AND granted));"): break
    time.sleep(.05)
else: raise AssertionError('Timed out waiting for source lock')
run(submit(winning,str(uuid4()),0,responses,result),'service_role',error='PT409')
_,err=held.communicate(timeout=10)
assert held.returncode==0,err
# A concurrent requisition closure or ownership transfer also cannot race a save.
held=subprocess.Popen(base+['-c',f"BEGIN; UPDATE public.talent_roles SET status=status WHERE id='{job}'; SELECT pg_advisory_lock(889,9); SELECT pg_sleep(3); COMMIT;"],env=env,text=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
deadline=time.monotonic()+8
while time.monotonic()<deadline:
    if run("SELECT to_jsonb(EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=889 AND objid=9 AND granted));"): break
    time.sleep(.05)
else: raise AssertionError('Timed out waiting for role lock')
run(submit(winning,str(uuid4()),0,responses,result),'service_role',error='PT409')
_,err=held.communicate(timeout=10)
assert held.returncode==0,err

# Candidate moved to another job or role deactivated fails closed.
run(f"UPDATE public.talent_applications SET job_id='{uuid4()}' WHERE id='{apply}';")
run(invoke('psych_candidate_context',literal(winning)),'service_role',error='PT404')
run(submit(winning,str(uuid4()),0,responses,result),'service_role',error='PT404')
run(f"UPDATE public.talent_applications SET job_id='{job}' WHERE id='{apply}'; UPDATE public.talent_roles SET status='Closed' WHERE id='{job}';")
run(submit(winning,str(uuid4()),0,responses,result),'service_role',error='PT404')
run(f"UPDATE public.talent_roles SET status='Active' WHERE id='{job}';")
# Reserve the final audit slots for completion/revocation; no partial rotation.
run(f"INSERT INTO talent_private.psych_events(assignment_id,action,actor_id) SELECT '{third}','reopened','{owner}' FROM generate_series(1,196);")
rev=run(invoke('psych_get_assignment',*ownerargs,literal(third)),'owner')['link_revision']
run(invoke('psych_rotate_capability',*ownerargs,literal(third),literal('9'*64),str(rev),'0',literal(owner),literal(session)),'service_role',error='PT429')
assert run(submit(winning,str(uuid4()),0,responses,result),'service_role')['response_version']==1
assert run(invoke('psych_revoke',*ownerargs,literal(third),str(rev),'1'),'owner')['status']=='revoked'
print('PASS: synthetic source-format validation, gates, isolation, capability fencing, submission/version history, races and audit-cap revocation')
