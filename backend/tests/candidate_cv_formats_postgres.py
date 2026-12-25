"""Isolated fictional candidate-contact migration test. No live services.

Uses a cached PostgreSQL image in a freshly named, network-disabled container.
This is a focused fixture, not the independent verification runner.
"""
import json
import os
from pathlib import Path
import select
import subprocess
import time
from uuid import uuid4

root = Path(__file__).resolve().parents[2]
env = {k: v for k, v in os.environ.items() if k not in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-candidate-contact-' + uuid4().hex[:12]
psql = docker + ['exec','-i',name,'psql','-X','-qAt','-U','postgres','-v','ON_ERROR_STOP=1']
owner = '00000000-0000-4000-8000-000000000001'
other = '00000000-0000-4000-8000-000000000002'
client = '00000000-0000-4000-8000-000000000003'
job = '00000000-0000-4000-8000-000000000004'
token = '00000000-0000-4000-8000-000000000005'
old = '00000000-0000-4000-8000-000000000006'
new = '00000000-0000-4000-8000-000000000007'
race = '00000000-0000-4000-8000-000000000008'
contact_race = '00000000-0000-4000-8000-000000000009'
duplicate = '00000000-0000-4000-8000-000000000010'

def sql(statement, fail=False):
    p = subprocess.run(psql, input=statement, text=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    if bool(p.returncode) != fail:
        raise AssertionError('Unexpected SQL result: ' + p.stderr[-1000:])
    return p.stdout.strip()

def call(app, email, current='NULL', expected='NULL', currency='NULL', period='NULL', notice='NULL'):
    return (f"public.save_candidate_application_details('{token}','{app}','Fictional candidate','{email}',10,"
            f"'[{{\"question_id\":1,\"answer\":\"Fictional answer\"}}]'::jsonb,true,{current},{expected},{currency},{period},{notice})")

started = False
try:
    subprocess.run(docker + ['run','-d','--rm','--pull=never','--name',name,'--network','none',
        '-e','POSTGRES_HOST_AUTH_METHOD=trust','postgres:16'], env=env, stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect','--format','{{.HostConfig.NetworkMode}}',name],env=env,text=True).strip() != 'none':
        raise RuntimeError('Database must be network-disabled.')
    for _ in range(60):
        logs = subprocess.run(docker + ['logs',name],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True).stdout
        if ('PostgreSQL init process complete' in logs and subprocess.run(docker + ['exec',name,'pg_isready','-U','postgres'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0):
            break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not start.')
    sql(f"""
    CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
    CREATE SCHEMA auth; CREATE SCHEMA storage; CREATE SCHEMA talent_private;
    CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('test.actor',true),'')::uuid $$;
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    GRANT EXECUTE ON FUNCTION auth.uid() TO authenticated;
    CREATE TABLE public.talent_roles(id uuid PRIMARY KEY,client_id uuid,owner_id uuid,status text,screening_revision integer,
      screening_questionnaire jsonb,screening_approved_at timestamptz,screening_approved_by uuid);
    CREATE TABLE public.talent_application_links(token uuid PRIMARY KEY,job_id uuid,revoked_at timestamptz);
    CREATE TABLE storage.buckets(id text PRIMARY KEY,name text,public boolean,file_size_limit bigint,allowed_mime_types text[]);
    CREATE TABLE storage.objects(bucket_id text,name text);
    CREATE FUNCTION public.require_current_screening(public.talent_roles) RETURNS void LANGUAGE plpgsql AS $$ BEGIN RETURN; END $$;
    INSERT INTO public.talent_roles VALUES ('{job}','{client}','{owner}','Active',1,'{{"questions":[{{}}]}}',now(),'{owner}');
    INSERT INTO public.talent_application_links VALUES ('{token}','{job}',NULL);
    INSERT INTO storage.objects VALUES ('talent-candidate-cvs','{old}/cv.pdf'),('talent-candidate-cvs','{new}/cv.pdf'),('talent-candidate-cvs','{race}/cv.pdf');
    GRANT SELECT ON public.talent_roles TO authenticated;
    """)
    sql((root/'supabase/migrations/20261220000300_add_candidate_applications.sql').read_text())
    sql(f"SET ROLE service_role; SELECT public.save_candidate_application('{token}','{old}','Fictional','old@example.test',10,'[{{\"question_id\":1,\"answer\":\"Fictional answer\"}}]'::jsonb,true);")
    sql(f"""
    CREATE TABLE public.talent_hunt_candidates(id uuid,job_id uuid);
    CREATE TABLE public.talent_application_assessment_contexts(application_id uuid);
    INSERT INTO public.talent_application_assessment_contexts VALUES ('{old}');
    CREATE TABLE talent_private.bulk_assessment_fixtures(kind text,candidate_id uuid,job_id uuid,source_snapshot jsonb,context_snapshot jsonb);
    INSERT INTO talent_private.bulk_assessment_fixtures SELECT 'apply','{old}','{job}',to_jsonb(a),
      (SELECT to_jsonb(c) FROM public.talent_application_assessment_contexts c WHERE c.application_id='{old}')
      FROM public.talent_applications a WHERE id='{old}';
    CREATE FUNCTION talent_private.active_recruiter_session() RETURNS boolean LANGUAGE sql AS $$ SELECT true $$;
    CREATE FUNCTION talent_private.m9_applicant_read_allowed(uuid) RETURNS boolean LANGUAGE sql AS $$ SELECT true $$;
    GRANT EXECUTE ON FUNCTION talent_private.active_recruiter_session(),talent_private.m9_applicant_read_allowed(uuid) TO authenticated;
    """)
    sql((root/'supabase/migrations/20261224002700_candidate_application_details.sql').read_text())
    controls=(root/'supabase/migrations/20261223000200_hunt_candidates.sql').read_text().split('CREATE TABLE public.talent_hunt_candidates')[0]
    sql(controls)
    sql((root/'supabase/migrations/20261224002900_candidate_contact_fields.sql').read_text())
    sql((root/'supabase/migrations/20261224003100_candidate_cv_formats.sql').read_text())
    assert sql("SELECT file_size_limit=10485760 AND public=false AND 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'=ANY(allowed_mime_types) FROM storage.buckets WHERE id='talent-candidate-cvs';") == 't'
    word='00000000-0000-4000-8000-000000000020'
    sql(f"INSERT INTO storage.objects VALUES ('talent-candidate-cvs','{word}/cv.docx');")
    word_call=f"public.save_candidate_application_contact_file('{token}','{word}','Fictional','word@example.test',10485760,'[{{\"question_id\":1,\"answer\":\"Fictional answer\"}}]'::jsonb,true,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,'docx')"
    for role in ('anon','authenticated'):
        sql(f"SET ROLE {role}; SELECT {word_call};", fail=True)
    sql(f"SET ROLE service_role; SELECT {word_call.replace(chr(39)+'docx'+chr(39), chr(39)+'docm'+chr(39))};", fail=True)
    sql(f"SET ROLE service_role; SELECT {word_call.replace('10485760', '10485761')};", fail=True)
    sql(f"SET ROLE service_role; SELECT public.save_candidate_application_file('{token}','{word}','Fictional','word@example.test',1,'[]'::jsonb,true,'docx');", fail=True)
    assert sql(f"SET ROLE service_role; SELECT {word_call};") == 't'
    assert sql(f"SELECT cv_object_path || ':' || cv_size_bytes FROM public.talent_applications WHERE id='{word}';") == f'{word}/cv.docx:10485760'
    assert sql(f"SET ROLE service_role; SELECT {word_call};") == 't'
    sql(f"UPDATE public.talent_applications SET cv_object_path='{word}/other.docx' WHERE id='{word}';",fail=True)
    sql(f"UPDATE public.talent_applications SET cv_size_bytes=10485761 WHERE id='{word}';",fail=True)
    assert sql(f"SELECT talent_private.bulk_fixture_current('apply','{old}','{job}',to_jsonb(f)) FROM talent_private.bulk_assessment_fixtures f;") == 't'
    assert sql(f"SELECT mobile_number IS NULL AND current_location IS NULL AND linkedin_url IS NULL AND work_status IS NULL FROM public.talent_applications WHERE id='{old}';") == 't'
    contact = lambda app, email, mobile, location, linkedin, status: (f"public.save_candidate_application_contact('{token}','{app}','Fictional candidate','{email}',10,"
        f"'[{{\"question_id\":1,\"answer\":\"Fictional answer\"}}]'::jsonb,true,NULL,NULL,NULL,NULL,NULL,{mobile},{location},{linkedin},{status})")
    for role in ('anon','authenticated'):
        sql(f"SET ROLE {role}; SELECT {contact(new,'new@example.test', chr(39)+'12345'+chr(39),'NULL','NULL','NULL')};", fail=True)
    sql(f"SET ROLE service_role; SELECT {contact(new,'new@example.test', chr(39)+'1234'+chr(39),'NULL','NULL','NULL')};", fail=True)
    assert sql(f"SET ROLE service_role; SELECT {contact(new,'new@example.test', chr(39)+'12345'+chr(39),chr(39)+'Dubai'+chr(39),chr(39)+'https://www.linkedin.com/in/fictional/'+chr(39),chr(39)+'Available'+chr(39))};") == 't'
    assert sql(f"SET ROLE service_role; SELECT {contact(new,'new@example.test', chr(39)+'99999'+chr(39),chr(39)+'Elsewhere'+chr(39),'NULL','NULL')};") == 't'
    assert sql(f"SELECT mobile_number || ':' || current_location FROM public.talent_applications WHERE id='{new}';") == '12345:Dubai'
    sql(f"INSERT INTO storage.objects VALUES ('talent-candidate-cvs','{duplicate}/cv.pdf'),('talent-candidate-cvs','{contact_race}/cv.pdf');")
    assert sql(f"SET ROLE service_role; SELECT {contact(duplicate,'new@example.test',chr(39)+'99999'+chr(39),'NULL','NULL','NULL')};") == 'f'
    assert sql(f"SELECT count(*) FROM public.talent_applications WHERE id='{duplicate}';") == '0'
    assert sql(f"SELECT mobile_number || ':' || current_location FROM public.talent_applications WHERE id='{new}';") == '12345:Dubai'
    # Same-ID concurrent calls cannot replace the original submitted facts.
    proc = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    first = contact(contact_race,'contact-race@example.test',chr(39)+'11111'+chr(39),chr(39)+'Dubai'+chr(39),'NULL','NULL')
    proc.stdin.write(f"SET ROLE service_role; BEGIN; SELECT {first}; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;\n"); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 't' or proc.stdout.readline().strip() != 'locked':
        proc.kill(); raise AssertionError('Could not observe first contact insert.')
    second = contact(contact_race,'contact-race@example.test',chr(39)+'99999'+chr(39),chr(39)+'Elsewhere'+chr(39),'NULL','NULL')
    assert sql(f"SET ROLE service_role; SELECT {second};") == 't'
    if proc.wait(timeout=15): raise AssertionError('First contact insert failed.')
    assert sql(f"SELECT mobile_number || ':' || current_location FROM public.talent_applications WHERE id='{contact_race}';") == '11111:Dubai'
    page = json.loads(sql(f"SET test.actor='{owner}'; SET ROLE authenticated; SELECT public.m9_list_job_applications('{client}','{job}',25,0);"))
    assert next(a for a in page['applications'] if a['id'] == new)['linkedin_url'] == 'https://www.linkedin.com/in/fictional/'
    assert json.loads(sql(f"SET test.actor='{other}'; SET ROLE authenticated; SELECT public.m9_list_job_applications('{client}','{job}',25,0);")) == {'access':'unavailable'}
    sql(f"UPDATE public.talent_applications SET current_location=U&'foo\\202Ebar' WHERE id='{new}';", fail=True)
    sql(f"DELETE FROM public.talent_applications WHERE id='{new}';")
    assert sql(f"SELECT current_salary IS NULL AND expected_salary IS NULL AND notice_period_days IS NULL FROM public.talent_applications WHERE id='{old}';") == 't'
    sql(f"SET ROLE anon; SELECT {call(new,'new@example.test','1','2',chr(39)+'AED'+chr(39),chr(39)+'monthly'+chr(39),'30')};", fail=True)
    sql(f"SET ROLE authenticated; SELECT {call(new,'new@example.test','1','2',chr(39)+'AED'+chr(39),chr(39)+'monthly'+chr(39),'30')};", fail=True)
    assert sql(f"SET ROLE service_role; SELECT {call(new,'new@example.test','0.01','9999999999.99',chr(39)+'AED'+chr(39),chr(39)+'annual'+chr(39),'0')};") == 't'
    assert sql(f"SET ROLE service_role; SELECT {call(new,'new@example.test','1','2',chr(39)+'USD'+chr(39),chr(39)+'monthly'+chr(39),'12')};") == 't'
    assert sql(f"SELECT current_salary::text || ':' || expected_salary::text || ':' || salary_currency || ':' || notice_period_days FROM public.talent_applications WHERE id='{new}';") == '0.01:9999999999.99:AED:0'
    page = json.loads(sql(f"SET test.actor='{owner}'; SET ROLE authenticated; SELECT public.m9_list_job_applications('{client}','{job}',25,0);"))
    item = next(a for a in page['applications'] if a['id'] == new)
    assert item['current_salary'] == '0.01' and item['expected_salary'] == '9999999999.99'
    denied = json.loads(sql(f"SET test.actor='{other}'; SET ROLE authenticated; SELECT public.m9_list_job_applications('{client}','{job}',25,0);"))
    assert denied == {'access':'unavailable'}
    sql(f"SET ROLE service_role; SELECT {call(race,'race@example.test','1.001','NULL',chr(39)+'AED'+chr(39),chr(39)+'annual'+chr(39),'0')};", fail=True)
    # Hold the first insert open and ensure a concurrent replay cannot rewrite it.
    proc = subprocess.Popen(psql,text=True,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    first = call(race,'race@example.test','100','200',chr(39)+'AED'+chr(39),chr(39)+'annual'+chr(39),'30')
    proc.stdin.write(f"SET ROLE service_role; BEGIN; SELECT {first}; SELECT 'locked'; SELECT pg_sleep(2); COMMIT;\n"); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 't' or proc.stdout.readline().strip() != 'locked':
        proc.kill(); raise AssertionError('Could not observe first insert.')
    second = call(race,'race@example.test','1','2',chr(39)+'USD'+chr(39),chr(39)+'monthly'+chr(39),'0')
    assert sql(f"SET ROLE service_role; SELECT {second};") == 't'
    if proc.wait(timeout=15): raise AssertionError('First insert failed.')
    assert sql(f"SELECT current_salary::text || ':' || expected_salary::text || ':' || salary_currency FROM public.talent_applications WHERE id='{race}';") == '100.00:200.00:AED'
    print('PASS: CV format migration, ACLs, PDF compatibility, DOCX storage, replay and scoped read')
finally:
    if started:
        subprocess.run(docker + ['rm','-f',name],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
