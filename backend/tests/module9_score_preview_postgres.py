"""Synthetic Module 9 authorization tests; not the local verification runner.

Uses a cached postgres:16 image in a new network-disabled disposable container.
This is not the full Supabase migration chain, Auth, MFA or PostgREST.
"""
from pathlib import Path
import os
import select
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
env = {k: v for k, v in os.environ.items() if k not in
       ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-m9-score-preview-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1']

setup = r"""
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN;
CREATE SCHEMA auth; CREATE SCHEMA talent_private;
GRANT USAGE ON SCHEMA public,auth,talent_private TO authenticated;
CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
CREATE TABLE auth.sessions(id uuid PRIMARY KEY,user_id uuid NOT NULL,not_after timestamptz);
CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status text NOT NULL);
CREATE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$ SELECT coalesce(nullif(current_setting('test.claims',true),''),'{}')::jsonb $$;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT (auth.jwt()->>'sub')::uuid $$;
CREATE TABLE public.talent_clients(id uuid PRIMARY KEY,owner_id uuid);
CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid NOT NULL,owner_id uuid,status text DEFAULT 'Active');
CREATE TABLE public.talent_hunt_candidates(id uuid PRIMARY KEY,job_id uuid);
CREATE TABLE public.talent_applications(id uuid PRIMARY KEY,job_id uuid,candidate_name text DEFAULT 'Fictional candidate',candidate_email text DEFAULT 'fictional@example.test',cv_size_bytes integer DEFAULT 10,answers jsonb DEFAULT '[]'::jsonb,screening_revision integer DEFAULT 1,status text DEFAULT 'Applied',submitted_at timestamptz DEFAULT now());
ALTER TABLE public.talent_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.talent_applications ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.talent_roles,public.talent_applications TO authenticated;
CREATE POLICY role_read ON public.talent_roles FOR SELECT TO authenticated USING(owner_id=auth.uid());
CREATE POLICY application_owner_read ON public.talent_applications FOR SELECT TO authenticated USING
 (EXISTS(SELECT 1 FROM public.talent_roles r WHERE r.id=talent_applications.job_id AND r.owner_id=auth.uid()));
CREATE TABLE talent_private.interviews(id uuid PRIMARY KEY,status text,job_id uuid,client_id uuid,owner_id uuid,candidate_kind text,candidate_id uuid);
CREATE TABLE talent_private.manager_access(id uuid PRIMARY KEY,job_id uuid,client_id uuid,owner_id uuid);
CREATE TABLE talent_private.manager_feedback(invitation_id uuid,request_id uuid,candidate_kind text,candidate_id uuid);
CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,snapshot jsonb,PRIMARY KEY(job_id,version));
CREATE FUNCTION talent_private.lock_candidate_review_actor() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE actor uuid; sid uuid;
BEGIN
 IF auth.jwt()->>'role' IS DISTINCT FROM 'authenticated' THEN RAISE SQLSTATE 'PT401'; END IF;
 actor:=auth.uid(); sid:=(auth.jwt()->>'session_id')::uuid;
 PERFORM 1 FROM auth.sessions WHERE id=sid AND user_id=actor AND (not_after IS NULL OR not_after>statement_timestamp()) FOR SHARE;
 IF NOT FOUND THEN RAISE SQLSTATE 'PT401'; END IF;
 RETURN actor;
END $$;
REVOKE ALL ON FUNCTION talent_private.lock_candidate_review_actor() FROM PUBLIC,anon,authenticated,service_role;
"""

admin_claim = '{"sub":"10000000-0000-4000-8000-000000000001","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000001","aal":"aal2"}'
subject_claim = '{"sub":"10000000-0000-4000-8000-000000000003","role":"authenticated","session_id":"20000000-0000-4000-8000-000000000003","aal":"aal1"}'
client = '50000000-0000-4000-8000-000000000001'
job = '40000000-0000-4000-8000-000000000001'
subject = '10000000-0000-4000-8000-000000000003'


def sql(text, *, check=True):
    return subprocess.run(psql, input=text, text=True, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=check, timeout=30)


def actor(claims, statement):
    return f"SET test.claims='{claims}'; SET ROLE authenticated; {statement}"


def grant(gid, rid, role='recruiter'):
    return (f"SELECT public.m9_access_grant('{gid}','{rid}','{subject}','{client}',"
            f"'{job}','{role}',NULL);")


def held(statement):
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + '\n'); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill(); raise AssertionError('Could not observe held transaction.')
    return proc



weights_a = '{"cv":"30","questionnaire":"10","psychometric":"25","interview":"35"}'
weights_b = '{"cv":"40","questionnaire":"10","psychometric":"20","interview":"30"}'
weights_c = '{"cv":"20","questionnaire":"20","psychometric":"20","interview":"40"}'
job2 = '40000000-0000-4000-8000-000000000002'
job3 = '40000000-0000-4000-8000-000000000003'


def value(statement):
    import json
    return json.loads(sql(actor(admin_claim, statement)).stdout.strip())


def denied(statement, code, claims=admin_claim):
    result = sql('\\set VERBOSITY verbose\n' + actor(claims, statement), check=False)
    if result.returncode == 0 or code not in result.stderr:
        raise AssertionError('Expected fictional denial: ' + code + ', return=' + str(result.returncode) + ', error=' + result.stderr[:400])


def defaults(revision, rid, weights):
    return f"SELECT public.m9_stage_set_defaults({revision},'{rid}','{weights}'::jsonb);"


def set_job(job_id, revision, rid, weights):
    return f"SELECT public.m9_stage_set_job('{client}','{job_id}',{revision},'{rid}','{weights}'::jsonb);"


def get_job(job_id, revision='NULL'):
    return f"SELECT public.m9_stage_get_job('{client}','{job_id}',{revision});"



started = False
try:
    subprocess.run(docker + ['run','-d','--rm','--pull=never','--name',name,'--network','none','-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'], env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    assert subprocess.check_output(docker + ['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip() == 'none'
    for _ in range(60):
        if subprocess.run(docker+['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0: break
        time.sleep(.5)
    else: raise RuntimeError('Disposable PostgreSQL did not become ready.')
    sql(setup)
    sql((ROOT/'supabase/migrations/20261224000800_module9_access_foundation.sql').read_text())
    sql((ROOT/'supabase/migrations/20261224001000_module9_stage_settings.sql').read_text())
    sql("""CREATE TABLE talent_private.m9_apply_review_gate(singleton boolean PRIMARY KEY,cutover text,access_enabled boolean);
           CREATE TABLE talent_private.m9_hunt_rpc_gate(singleton boolean PRIMARY KEY,cutover text,access_enabled boolean);
           INSERT INTO talent_private.m9_apply_review_gate VALUES(true,'enforced',true);
           INSERT INTO talent_private.m9_hunt_rpc_gate VALUES(true,'enforced',true);""")
    sql((ROOT/'supabase/migrations/20261224001200_recruiter_account_status_guard.sql').read_text())
    guards = (ROOT/'supabase/migrations/20261224001800_module9_review_hunt_cutover.sql').read_text()
    sql('CREATE OR REPLACE FUNCTION talent_private.m9_guard_apply_review' + guards.split('CREATE OR REPLACE FUNCTION talent_private.m9_guard_apply_review',1)[1])
    sql((ROOT/'supabase/migrations/20261224002400_module9_applicant_read_guard.sql').read_text())
    sql((ROOT/'supabase/migrations/20261224002500_module9_score_availability_preview.sql').read_text())
    sql(f"""INSERT INTO auth.users(id,email_confirmed_at) VALUES
      ('10000000-0000-4000-8000-000000000001',now()),('{subject}',now()),('10000000-0000-4000-8000-000000000002',now());
      INSERT INTO auth.sessions(id,user_id) VALUES
      ('20000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000001'),
      ('20000000-0000-4000-8000-000000000003','{subject}'),
      ('20000000-0000-4000-8000-000000000002','10000000-0000-4000-8000-000000000002');
      INSERT INTO auth.mfa_factors VALUES('30000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000001','verified');
      SELECT talent_private.m9_bootstrap_admin('10000000-0000-4000-8000-000000000001');
      UPDATE talent_private.m9_access_gate SET enabled=true;
      INSERT INTO public.talent_clients(id,owner_id) VALUES('{client}','{subject}');
      INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{job}','{client}','{subject}','Active');
      INSERT INTO public.talent_applications(id,job_id) VALUES('80000000-0000-4000-8000-000000000001','{job}');
      INSERT INTO public.talent_hunt_candidates VALUES('80000000-0000-4000-8000-000000000002','{job}');
      INSERT INTO talent_private.shortlist_releases(job_id,client_id,version,snapshot) VALUES('{job}','{client}',1,'{{"fictional":true}}'::jsonb);""")
    grant_id = str(uuid4())
    sql(actor(admin_claim,grant(grant_id,str(uuid4()))))
    selection = '[{"kind":"apply","id":"80000000-0000-4000-8000-000000000001"},{"kind":"hunt","id":"80000000-0000-4000-8000-000000000002"}]'
    def preview(items=selection,c=client,j=job):
        return f"SELECT public.m9_score_availability_preview('{c}','{j}','{items}'::jsonb);"
    def preview_value():
        import json
        return json.loads(sql(actor(subject_claim,preview())).stdout.strip())
    assert sql("SELECT has_function_privilege('anon','public.m9_score_availability_preview(uuid,uuid,jsonb)','EXECUTE');").stdout.strip() == 'f'
    denied(preview(),'PT503',subject_claim)
    sql('UPDATE talent_private.m9_score_preview_gate SET enabled=true;')
    denied(preview(),'PT503',subject_claim)
    sql('UPDATE talent_private.m9_stage_gate SET enabled=true;')
    denied(preview(),'PT503',subject_claim)  # direct-RPC HUNT remains independently disabled
    sql('UPDATE talent_private.m9_score_preview_gate SET hunt_enabled=true;')
    denied('BEGIN ISOLATION LEVEL REPEATABLE READ; '+preview(),'PT503',subject_claim)
    denied(preview(),'PT404',admin_claim)
    denied(preview(),'PT404',admin_claim.replace('aal2','aal1'))
    assert sql(actor(subject_claim,"SELECT count(*) FROM public.talent_applications;")).stdout.strip() == '1'
    assert sql(actor(subject_claim,f"SELECT public.m9_list_job_applications('{client}','{job}',25,0)->>'access';")).stdout.strip() == 'available'
    unconfigured=preview_value()
    assert unconfigured['configured'] is False and unconfigured['settings'] is None
    assert len(unconfigured['candidates']) == 2
    denied(preview(c='50000000-0000-4000-8000-000000000002'),'PT404',subject_claim)
    denied(preview(items='[{"kind":"apply","id":"80000000-0000-4000-8000-000000000001"},{"kind":"hunt","id":"80000000-0000-4000-8000-000000000099"}]'),'PT404',subject_claim)
    denied(preview(items='[{"kind":"apply","id":"80000000-0000-4000-8000-000000000001"},{"kind":"apply","id":"80000000-0000-4000-8000-000000000001"}]'),'PT422',subject_claim)
    for invalid in ('{}', '[1,2]', '[null,null]', '[{"kind":"apply","id":"bad"},{}]'):
        denied(preview(items=invalid),'PT422',subject_claim)
    denied(preview(), 'PT404', subject_claim.replace(subject,'10000000-0000-4000-8000-000000000002').replace('20000000-0000-4000-8000-000000000003','20000000-0000-4000-8000-000000000002'))
    # A missing settings head needs the same job advisory lock as 010's
    # first-initialization operation. Check both transaction orderings.
    init_statement = set_job(job,0,str(uuid4()),weights_a).replace('SELECT public.', 'PERFORM public.')
    init_hold = "BEGIN; " + actor(admin_claim, "DO $$ BEGIN " + init_statement + " END $$;") + " SELECT 'locked'; SELECT pg_sleep(2); ROLLBACK;"
    p = held(init_hold); denied(preview(),'PT409',subject_claim); assert p.wait(timeout=10) == 0
    assert preview_value()['configured'] is False
    unconfigured_hold = f"BEGIN; " + actor(subject_claim, f"DO $$ BEGIN PERFORM public.m9_score_availability_preview('{client}','{job}','{selection}'::jsonb); END $$;") + " SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"
    p = held(unconfigured_hold)
    initializer = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    initializer.stdin.write(actor(admin_claim,set_job(job,0,str(uuid4()),weights_a))+'\n'); initializer.stdin.close()
    time.sleep(.2); assert initializer.poll() is None
    assert p.wait(timeout=10)==0 and initializer.wait(timeout=10)==0
    settings = preview_value()['settings']; incarnation = settings['incarnation_id']
    assert settings == {'incarnation_id':incarnation,'revision':1,'weights':__import__('json').loads(weights_a)}
    # Head update and a candidate mutation cannot produce a partially bound result.
    p = held(f"BEGIN; DO $$ BEGIN PERFORM 1 FROM talent_private.m9_stage_job_head WHERE live_job_id='{job}' FOR UPDATE; END $$; SELECT 'locked'; SELECT pg_sleep(2); ROLLBACK;")
    denied(preview(),'PT409',subject_claim); assert p.wait(timeout=10)==0
    p = held(f"BEGIN; DO $$ BEGIN PERFORM 1 FROM public.talent_applications WHERE id='80000000-0000-4000-8000-000000000001' FOR UPDATE; END $$; SELECT 'locked'; SELECT pg_sleep(2); ROLLBACK;")
    denied(preview(),'PT409',subject_claim); assert p.wait(timeout=10)==0
    p = held(f"BEGIN; DO $$ BEGIN PERFORM pg_advisory_xact_lock(hashtextextended('{job}',734115)); END $$; SELECT 'locked'; SELECT pg_sleep(2); ROLLBACK;")
    denied(preview(),'PT409',subject_claim); assert p.wait(timeout=10)==0
    sql(actor(admin_claim,set_job(job,1,str(uuid4()),weights_b)))
    assert preview_value()['settings'] == {'incarnation_id':incarnation,'revision':2,'weights':__import__('json').loads(weights_b)}
    # The snapshot and the role grant remain locked until the preview transaction
    # ends. A settings edit or revocation must wait, then later reads see the edit.
    preview_hold = f"BEGIN; " + actor(subject_claim, f"DO $$ BEGIN PERFORM public.m9_score_availability_preview('{client}','{job}','{selection}'::jsonb); END $$;") + " SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"
    p = held(preview_hold)
    update = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    update.stdin.write(actor(admin_claim,set_job(job,2,str(uuid4()),weights_c))+'\n'); update.stdin.close()
    time.sleep(.2); assert update.poll() is None
    assert p.wait(timeout=10) == 0 and update.wait(timeout=10) == 0
    assert preview_value()['settings'] == {'incarnation_id':incarnation,'revision':3,'weights':__import__('json').loads(weights_c)}
    p = held(preview_hold)
    revoker = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    revoke = f"SELECT public.m9_access_revoke('{grant_id}','{client}','{job}',1,'{uuid4()}');"
    revoker.stdin.write(actor(admin_claim,revoke)+'\n'); revoker.stdin.close()
    time.sleep(.2); assert revoker.poll() is None
    assert p.wait(timeout=10) == 0 and revoker.wait(timeout=10) == 0
    denied(preview(),'PT404',subject_claim)
    second_grant = str(uuid4())
    sql(actor(admin_claim,grant(second_grant,str(uuid4()))))
    # Revocation begins first and holds its grant row; the waiting read must
    # observe the revoked role once that transaction commits.
    revoke_first = f"BEGIN; " + actor(admin_claim, f"DO $$ BEGIN PERFORM public.m9_access_revoke('{second_grant}','{client}','{job}',1,'{uuid4()}'); END $$;") + " SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"
    p = held(revoke_first)
    denied(preview(),'PT404',subject_claim); assert p.wait(timeout=10) == 0
    sql(actor(admin_claim,grant(str(uuid4()),str(uuid4()))))
    # Bootstrap in progress cannot race the non-Admin decision; a preview
    # holding the actor lock similarly delays later bootstrap until it ends.
    boot_hold = f"BEGIN; DO $$ BEGIN PERFORM talent_private.m9_bootstrap_admin('{subject}'); END $$; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;"
    p = held(boot_hold); denied(preview(),'PT409',subject_claim); assert p.wait(timeout=10) == 0
    denied(preview(),'PT404',subject_claim)
    assert sql(actor(subject_claim,"SELECT count(*) FROM public.talent_applications;")).stdout.strip() == '0'
    assert sql(actor(subject_claim,f"SELECT public.m9_list_job_applications('{client}','{job}',25,0)->>'access';")).stdout.strip() == 'unavailable'
    sql("UPDATE talent_private.m9_apply_review_gate SET cutover='legacy';")
    assert sql(actor(subject_claim,"SELECT count(*) FROM public.talent_applications;")).stdout.strip() == '0'
    denied(preview(),'PT404',subject_claim)
    sql("UPDATE talent_private.m9_apply_review_gate SET cutover='enforced';")
    sql(f"SELECT talent_private.m9_revoke_admin('{subject}');")
    p = held(preview_hold)
    bootstrap = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    bootstrap.stdin.write(f"SELECT talent_private.m9_bootstrap_admin('{subject}');\n"); bootstrap.stdin.close()
    time.sleep(.2); assert bootstrap.poll() is None
    assert p.wait(timeout=10)==0 and bootstrap.wait(timeout=10)==0
    denied(preview(),'PT404',subject_claim)
    sql(f"SELECT talent_private.m9_revoke_admin('{subject}');")
    sql(f"UPDATE public.talent_clients SET owner_id='10000000-0000-4000-8000-000000000002' WHERE id='{client}';")
    denied(preview(),'PT404',subject_claim)
    sql(f"UPDATE public.talent_clients SET owner_id='{subject}' WHERE id='{client}';")
    sql("UPDATE talent_private.m9_apply_review_gate SET access_enabled=false;")
    assert sql(actor(subject_claim,"SELECT count(*) FROM public.talent_applications;")).stdout.strip() == '0'
    assert sql(actor(subject_claim,f"SELECT public.m9_list_job_applications('{client}','{job}',25,0)->>'access';")).stdout.strip() == 'unavailable'
    denied(preview(),'PT503',subject_claim)
    sql("UPDATE talent_private.m9_apply_review_gate SET access_enabled=true;")
    sql("UPDATE talent_private.m9_hunt_rpc_gate SET access_enabled=false;")
    denied(preview(),'PT503',subject_claim)
    sql("UPDATE talent_private.m9_hunt_rpc_gate SET access_enabled=true; UPDATE public.talent_roles SET owner_id='10000000-0000-4000-8000-000000000002';")
    denied(preview(),'PT404',subject_claim)
    assert sql("SELECT snapshot::text FROM talent_private.shortlist_releases WHERE version=1;").stdout.strip() == '{"fictional": true}'
    print('PASS: fictional applicant-guard and score-preview gates, scope, versions, frozen release and concurrency')
finally:
    if started:
        subprocess.run(docker+['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
