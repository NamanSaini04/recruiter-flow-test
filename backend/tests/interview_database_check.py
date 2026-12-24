"""Fictional direct-RPC tests in an explicitly named, network-disabled DB.

See INTERVIEW_DATABASE_TESTING.md. This script never uses a live Supabase URL.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
import subprocess
import sys
import time
from uuid import uuid4

if len(sys.argv) != 2 or not sys.argv[1].startswith('codex-interview-'):
    raise SystemExit('Require a uniquely named disposable codex-interview-* container.')
container = sys.argv[1]
env = dict(os.environ)
for key in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH'):
    env.pop(key, None)
docker = ['docker','--host=unix:///var/run/docker.sock']
if subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',container],env=env,text=True).strip() != 'none':
    raise SystemExit('Container must have networking disabled.')
base = docker+['exec','-i',container,'psql','-X','-qAt','-U','postgres','-d','bulk_assessment_test','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose']
owner='00000000-0000-4000-8000-000000000002'
session='00000000-0000-4000-8000-000000000001'
client='00000000-0000-4000-8000-000000000004'
job='00000000-0000-4000-8000-000000000003'
apply='00000000-0000-4000-8000-000000000101'
hunt='00000000-0000-4000-8000-000000000102'
question='30000000-0000-4000-8000-000000000001'
interview='40000000-0000-4000-8000-000000000001'
framework={'competencies':[{'name':'SQL','description':'Fictional SQL competency','weight':100}]}
guide=[{'id':question,'competency_name':'SQL','question':'Describe a fictional SQL exercise.'}]
answers=[{'question_id':question,'answer':'I described a fictional query.'}]
evals=[{'competency_name':'SQL','rating':70,'evidence':'A fictional query was explained.','note':'Human observation.'}]

def run(sql, role=None, error=None, raw=False):
    prefix = ''
    if role == 'owner':
        prefix = f"SET test.actor='{owner}'; SET test.session='{session}'; SET ROLE authenticated; "
    elif role == 'other':
        prefix = "SET test.actor='00000000-0000-4000-8000-000000000008'; SET test.session='00000000-0000-4000-8000-000000000007'; SET ROLE authenticated; "
    elif role == 'expired':
        prefix = f"SET test.actor='{owner}'; SET test.session='00000000-0000-4000-8000-000000000007'; SET ROLE authenticated; "
    elif role:
        prefix = f'SET ROLE {role}; '
    p = subprocess.run(base+['-c',prefix+sql],env=env,text=True,capture_output=True,timeout=20)
    if error is not None:
        assert p.returncode != 0 and error in p.stderr, (error,p.stderr[-700:])
        return None
    assert p.returncode == 0, p.stderr[-1000:]
    if raw: return p.stdout.strip()
    return json.loads(p.stdout.strip()) if p.stdout.strip() else None

def lit(x): return "'" + str(x).replace("'", "''") + "'"
def js(x): return lit(json.dumps(x,ensure_ascii=False,separators=(',',':'))) + '::jsonb'
def invoke(name,*args): return 'SELECT public.'+name+'('+','.join(args)+');'
def create(i=interview,kind='apply',candidate=apply,questions=guide,revision=1,name='Fictional interviewer',scheduled='2026-12-30T10:00:00Z'):
    return invoke('create_interview',lit(client),lit(job),lit(i),lit(kind),lit(candidate),str(revision),lit(scheduled), '60',lit(name),js(questions))
def update(i,rev,req,status='completed',ans=answers,evaluations=evals,notes='Fictional notes'):
    return invoke('update_interview',lit(client),lit(job),lit(i),str(rev),lit(req),lit(status),lit('2026-12-30T10:00:00Z'),'60',lit('Fictional interviewer'),lit(notes),js(ans),js(evaluations))
def history(i, offset=0): return invoke('get_interview_history',lit(client),lit(job),lit(i),str(offset))
def get(i): return invoke('get_interview',lit(client),lit(job),lit(i))
def listing(kind='apply',candidate=apply,offset=0): return invoke('list_interviews',lit(client),lit(job),lit(kind),lit(candidate),str(offset))

# Synthetic prerequisites intentionally contain no real candidate content.
run(f"UPDATE public.talent_roles SET competency_framework={js(framework)} WHERE id='{job}'; "
    f"INSERT INTO public.talent_applications(id,job_id,screening_revision,answers) VALUES('{apply}','{job}',1,'[]'); "
    f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_title) VALUES('{hunt}','{job}','Fictional profile');")
run(create(),'owner',error='PT503')
priv=run("SELECT jsonb_build_object('read',has_table_privilege('authenticated','talent_private.interviews','SELECT'), 'write',has_table_privilege('authenticated','talent_private.interview_versions','UPDATE'), 'anon',has_function_privilege('anon','public.create_interview(uuid,uuid,uuid,text,uuid,integer,text,integer,text,jsonb)','EXECUTE'), 'service',has_function_privilege('service_role','public.update_interview(uuid,uuid,uuid,integer,uuid,text,text,integer,text,text,jsonb,jsonb)','EXECUTE')); ")
assert priv=={'read':False,'write':False,'anon':False,'service':False}
run('UPDATE talent_private.interview_dev_gate SET enabled=true;')
run(create(),'other',error='PT404')
run(create(),'expired',error='PT401')
run(f"UPDATE auth.sessions SET not_after=clock_timestamp()-interval '1 second' WHERE id='{session}';")
run(create(),'owner',error='PT401')
run(f"UPDATE auth.sessions SET not_after=NULL WHERE id='{session}';")
run(create(),'anon',error='42501')
run(create(),'service_role',error='42501')
run(create(revision=0),'owner',error='PT409')
for bad_time in ('2026-12-30T10:00:00', '2026-12-30T10:00:00-00:00', '2026-12-30T10:00:00+14:01', '2026-12-30T10:00:00.1234567Z', '2026-02-30T10:00:00Z', 'infinity'):
    run(create(scheduled=bad_time),'owner',error='PT422')
run(f"UPDATE public.talent_roles SET competency_approved_at=NULL WHERE id='{job}';")
run(create(),'owner',error='PT409')
run(f"UPDATE public.talent_roles SET competency_approved_at=now() WHERE id='{job}';")
run(create(name='\u202e'),'owner',error='PT422')
for invalid in ([],[{'id':question,'competency_name':'Other','question':'Fictional'}],[{**guide[0],'question':'\u200b'}],guide+guide):
    run(create(questions=invalid),'owner',error='PT422')
row=run(create(),'owner')
assert row['revision']==1 and row['status']=='scheduled' and row['framework']==framework and row['questions']==guide
assert row['framework_revision']==1 and row['framework_approved_by']==owner and row['framework_approved_at'] and row['answers']==[] and row['evaluations']==[]
assert row['created_by']==owner and row['updated_by']==owner
assert run(create(),'owner')==row
assert run(create(scheduled='2026-12-30T15:30:00+05:30'),'owner')==row
run(create(name='Different fictional name'),'owner',error='PT409')
run(get(interview),'other',error='PT404')
run(history(interview),'other',error='PT404')
assert run(listing(),'owner')['interviews']==[row]
run(listing(offset=1000001),'owner',error='PT422')

# HUNT is doubly gated even for direct authenticated RPCs.
hunt_interview=str(uuid4())
run(create(hunt_interview,'hunt',hunt),'owner',error='PT503')
run('UPDATE talent_private.interview_dev_gate SET hunt_enabled=true;')
run(create(hunt_interview,'hunt',hunt),'owner',error='PT503')
run('UPDATE talent_private.assessment_dev_gate SET enabled=true;')
assert run(create(hunt_interview,'hunt',hunt),'owner')['candidate_kind']=='hunt'
run('UPDATE talent_private.interview_dev_gate SET hunt_enabled=false;')
for sql in (get(hunt_interview),history(hunt_interview),listing('hunt',hunt),update(hunt_interview,1,str(uuid4()))): run(sql,'owner',error='PT503')
run('UPDATE talent_private.interview_dev_gate SET hunt_enabled=true;')

# No unsupported fields, identities or unsupported/missing evidence for scores.
req=str(uuid4())
for bad in ([{**evals[0],'evidence':''}], [{**evals[0],'rating':True}], [{**evals[0],'rating':4.5}], [{**evals[0],'competency_name':'Other'}], [{**evals[0],'extra':'bad'}]):
    run(update(interview,1,req,evaluations=bad),'owner',error='PT422')
for bad in ([{**answers[0],'question_id':str(uuid4())}],answers+answers,[{**answers[0],'answer':'\u200b'}]):
    run(update(interview,1,req,ans=bad),'owner',error='PT422')
saved=run(update(interview,1,req),'owner')
assert saved['revision']==2 and saved['status']=='completed' and saved['answers']==answers and saved['evaluations']==evals
assert saved['questions']==guide and saved['framework']==framework and saved['created_by']==owner and saved['updated_by']==owner
assert run(update(interview,1,req),'owner')==saved
run(update(interview,1,req,notes='changed fictional notes'),'owner',error='PT409')
run(update(interview,1,str(uuid4())),'owner',error='PT409')
run(update(interview,2,str(uuid4()),status='scheduled'),'owner',error='PT409')
new=run(update(interview,2,str(uuid4()),notes='Fictional correction'),'owner')
assert new['revision']==3 and new['notes']=='Fictional correction'
page=run(history(interview),'owner')
assert page['interview']==new and [x['revision'] for x in page['versions']]==[3,2,1] and not page['has_more']
assert all(x['actor_id']==owner and x['record']['revision']==x['revision'] for x in page['versions'])
assert page['versions'][1]['record']==saved and page['versions'][2]['record']==row
assert run(create(),'owner')==new
run(update(hunt_interview,1,req),'owner',error='PT409')
# Source framework updates never rewrite captured interviews; new stale creation fails.
run(f"UPDATE public.talent_roles SET competency_revision=2,competency_approved_at=NULL WHERE id='{job}';")
assert run(get(interview),'owner')['framework']==framework
run(create(str(uuid4())),'owner',error='PT409')
run(f"UPDATE public.talent_roles SET competency_revision=1,competency_approved_at=now() WHERE id='{job}';")

# Concurrent updates of the same revision allow exactly one commit.
def race_update(_):
    try:
        return run(update(interview,3,str(uuid4()),notes='Fictional concurrent correction'),'owner')
    except AssertionError as exc:
        if 'PT409' in str(exc): return None
        raise
with ThreadPoolExecutor(max_workers=2) as pool:
    races=list(pool.map(race_update,range(2)))
assert sum(x is not None for x in races)==1 and run(get(interview),'owner')['revision']==4

# A history transaction pins the record revision until its version query ends.
def holder(sql,key):
    proc=subprocess.Popen(base+['-c',f"BEGIN; SET test.actor='{owner}'; SET test.session='{session}'; SET ROLE authenticated; {sql} SELECT pg_advisory_lock(786,{key}); SELECT pg_sleep(3); COMMIT;"],env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        if run(f"SELECT to_jsonb(EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=786 AND objid={key} AND granted));"): return proc
        if proc.poll() is not None: raise AssertionError('Synthetic transaction did not start')
        time.sleep(.05)
    proc.terminate(); raise AssertionError('Synthetic transaction timeout')
held=holder(history(interview),1)
t0=time.monotonic(); after=run(update(interview,4,str(uuid4()),notes='After history read'),'owner')
elapsed=time.monotonic()-t0
stdout,stderr=held.communicate(timeout=8)
assert held.returncode==0 and elapsed>1 and after['revision']==5, stderr[-500:]
old_history=json.loads(next(line for line in stdout.splitlines() if line.startswith('{')))
assert old_history['interview']['revision']==4 and old_history['versions'][0]['revision']==4

# Contended candidate changes fail fast, without partial creation.
held=subprocess.Popen(base+['-c',f"BEGIN; UPDATE public.talent_applications SET job_id=job_id WHERE id='{apply}'; SELECT pg_advisory_lock(786,2); SELECT pg_sleep(3); COMMIT;"],env=env,text=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
deadline=time.monotonic()+8
while time.monotonic()<deadline:
    if run("SELECT to_jsonb(EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=786 AND objid=2 AND granted));"): break
    if held.poll() is not None: raise AssertionError('Candidate lock failed')
    time.sleep(.05)
else: raise AssertionError('Candidate lock timeout')
run(create(str(uuid4())),'owner',error='PT409')
_,stderr=held.communicate(timeout=8); assert held.returncode==0,stderr[-500:]

# Completed interviews accept corrections only. A scheduled interview can be
# cancelled, after which it is terminal and cannot be reopened.
run(update(interview,5,str(uuid4()),status='cancelled'),'owner',error='PT409')
cancel_id=str(uuid4())
run(create(cancel_id),'owner')
cancelled=run(update(cancel_id,1,str(uuid4()),status='cancelled',ans=[],evaluations=[]),'owner')
assert cancelled['status']=='cancelled' and cancelled['revision']==2
run(update(cancel_id,2,str(uuid4()),status='completed'),'owner',error='PT409')
run(f"UPDATE public.talent_applications SET job_id='{uuid4()}' WHERE id='{apply}';")
run(get(interview),'owner',error='PT404')
run(f"UPDATE public.talent_applications SET job_id='{job}' WHERE id='{apply}'; UPDATE public.talent_roles SET status='Closed' WHERE id='{job}';")
run(get(interview),'owner',error='PT404')
print('PASS: fictional interview gates, ownership, framework/guide, evidence validation, idempotency, immutable history, cancellation and concurrent updates')
