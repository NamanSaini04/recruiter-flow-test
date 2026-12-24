"""Run only inside the specifically named network-disabled synthetic container."""
import os
import subprocess
import sys
import time
from uuid import uuid4

name=sys.argv[1]
if not name.startswith('codex-shortlist-capture-'):
    raise SystemExit('Disposable capture container required.')
env={k:v for k,v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker=['docker','--host=unix:///var/run/docker.sock']
mode=subprocess.check_output(docker+['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip()
if mode!='none': raise SystemExit('Container must have networking disabled.')
base=docker+['exec','-i',name,'psql','-X','-qAt','-U','postgres','-d','assessment_generation_test','-v','ON_ERROR_STOP=1','-v','VERBOSITY=verbose']
owner="SET test.actor='00000000-0000-4000-8000-000000000002'; SET test.session='00000000-0000-4000-8000-000000000001'; SET ROLE authenticated; "
service="SET ROLE service_role; "
c='00000000-0000-4000-8000-000000000004'
j='00000000-0000-4000-8000-000000000003'
a='00000000-0000-4000-8000-000000000002'
s='00000000-0000-4000-8000-000000000001'
req='30000000-0000-4000-8000-000000000004'

def sql(statement, *, prefix='', fail=None):
    p=subprocess.run(base+['-c',prefix+statement],env=env,text=True,capture_output=True,timeout=15)
    if fail is not None:
        assert p.returncode and fail in p.stderr,(fail,p.stderr[-800:])
    else:
        assert p.returncode==0,p.stderr[-1200:]
    return p.stdout.strip()

assert sql("SELECT marker FROM talent_private.shortlist_capture_synthetic_marker WHERE singleton;") == 'fictional-capture-only-v1'

sql("UPDATE talent_private.interview_dev_gate SET enabled=true; UPDATE talent_private.psych_dev_gate SET enabled=true; "
    "UPDATE talent_private.interviews SET notes='',revision=1; "
    "UPDATE talent_private.psych_response_versions SET result='{\"fictional\":true}'; "
    "UPDATE public.talent_application_assessments SET assessment_result=(SELECT snapshot->'items'->0->'assessment'->'assessment_result' FROM talent_private.shortlist_releases WHERE version=2) WHERE id='20000000-0000-4000-8000-000000000002';")
sql(f"SELECT public.save_shortlist_draft('{c}','{j}',4,'', '[{{\"kind\":\"apply\",\"id\":\"00000000-0000-4000-8000-000000000005\",\"note\":\"\"}}]'::jsonb);",prefix=owner)
pre=f"public.shortlist_capture_preflight('{c}','{j}','{a}','{s}',5)"
att=f"public.shortlist_attest_capture('{c}','{j}','{a}','{s}','{req}',5,({pre})->'fingerprint')"
sql(f"SELECT {att};",prefix=service)
release=f"SELECT public.release_shortlist('{c}','{j}',5,'{req}');"

def held_lock(table, condition, checks):
    app='codex_capture_'+uuid4().hex
    stmt=f"BEGIN; SELECT 1 FROM {table} WHERE {condition} FOR UPDATE; SELECT pg_sleep(5); COMMIT;"
    proc=subprocess.Popen(docker+['exec','-e',f'PGAPPNAME={app}','-i',name,'psql','-X','-qAt','-U','postgres','-d','assessment_generation_test','-v','ON_ERROR_STOP=1','-c',stmt],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True)
    try:
        for _ in range(100):
            if proc.poll() is not None: raise AssertionError(proc.stderr.read())
            active=sql(f"SELECT count(*) FROM pg_stat_activity WHERE application_name='{app}' AND wait_event='PgSleep';")
            if active=='1': break
            time.sleep(.1)
        else: raise AssertionError('Could not confirm held lock.')
        for check in checks: check()
        _,err=proc.communicate(timeout=12)
        assert proc.returncode==0,err
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.communicate(timeout=10)

held_lock('public.talent_applications',"id='00000000-0000-4000-8000-000000000005'",[
    lambda:sql(release,prefix=owner,fail='PT409'),
    lambda:sql(f'SELECT {pre};',prefix=service,fail='PT409'),
])
held_lock('talent_private.psych_assignments',"id='50000000-0000-4000-8000-000000000002'",[
    lambda:sql(release,prefix=owner,fail='PT409'),
    lambda:sql(f'SELECT {pre};',prefix=service,fail='PT409'),
])
result=sql(release,prefix=owner)
assert '"version": 3' in result and '"interviews"' in result and '"psychometric"' in result
print('PASS: concurrent candidate/assignment locks reject capture without deadlock; reviewed retry succeeds')

# Race the same reviewed ID against cancellation. The UUID advisory lock must
# produce either a single release plus completed reconciliation, or a fenced
# cancellation plus release conflict; never both a release and a cancellation.
from concurrent.futures import ThreadPoolExecutor
import json
import threading

sql(f"SELECT public.save_shortlist_draft('{c}','{j}',6,'', '[{{\"kind\":\"apply\",\"id\":\"00000000-0000-4000-8000-000000000005\",\"note\":\"\"}}]'::jsonb);",prefix=owner)
req2='30000000-0000-4000-8000-000000000005'
pre2=f"public.shortlist_capture_preflight('{c}','{j}','{a}','{s}',7)"
sql(f"SELECT public.shortlist_attest_capture('{c}','{j}','{a}','{s}','{req2}',7,({pre2})->'fingerprint');",prefix=service)
barrier=threading.Barrier(2)
def raced(statement):
    barrier.wait(timeout=5)
    return subprocess.run(base+['-c',owner+statement],env=env,text=True,capture_output=True,timeout=20)
with ThreadPoolExecutor(max_workers=2) as pool:
    f_release=pool.submit(raced,f"SELECT public.release_shortlist('{c}','{j}',7,'{req2}');")
    f_cancel=pool.submit(raced,f"SELECT public.reconcile_shortlist_release('{c}','{j}',7,'{req2}');")
    out_release,out_cancel=f_release.result(),f_cancel.result()
assert out_cancel.returncode==0,out_cancel.stderr[-800:]
cancel=json.loads(out_cancel.stdout.strip())
if cancel['state']=='completed':
    assert out_release.returncode==0,out_release.stderr[-800:]
    assert json.loads(out_release.stdout)['release']==cancel['release']
elif cancel['state']=='cancelled':
    assert out_release.returncode!=0 and 'PT409' in out_release.stderr
else:
    raise AssertionError('Unexpected reconciliation state')
assert sql(f"SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id='{req2}';") == ('1' if cancel['state']=='completed' else '0')
assert sql(f"SELECT count(*) FROM talent_private.shortlist_cancelled_requests WHERE request_id='{req2}';") == ('0' if cancel['state']=='completed' else '1')
print('PASS: concurrent same-ID release and reconciliation remain mutually exclusive')
