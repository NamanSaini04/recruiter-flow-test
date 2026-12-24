"""Fictional HUNT authorization against a network-disabled database.

This standalone integration check does not use the local verification runner,
real Supabase Auth/PostgREST, external services, or real candidate information.
Requires the locally cached postgres:16 image and the managed Docker socket.
"""
from pathlib import Path
import os
import select
import subprocess
import time
from uuid import uuid4

ROOT = Path(os.environ.get('MODULE9_TEST_REPO_ROOT', str(Path(__file__).resolve().parents[2])))
env = {k: v for k, v in os.environ.items() if k not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-m9-hunt-' + uuid4().hex[:12]
psql = docker + ['exec', '-i', name, 'psql', '-X', '-qAt', '-U', 'postgres', '-d', 'candidate_review_test', '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose']

owner = '00000000-0000-4000-8000-000000000002'
owner_session = '00000000-0000-4000-8000-000000000001'
other = '00000000-0000-4000-8000-000000000008'
other_session = '00000000-0000-4000-8000-000000000007'
admin = '30000000-0000-4000-8000-000000000001'
admin_session = '30000000-0000-4000-8000-000000000002'
client = '00000000-0000-4000-8000-000000000004'
job = '00000000-0000-4000-8000-000000000003'
application = '00000000-0000-4000-8000-000000000005'
assessment = '00000000-0000-4000-8000-000000000006'
grant = '30000000-0000-4000-8000-000000000003'
request = '30000000-0000-4000-8000-000000000004'


def sql(statement, check=True):
    return subprocess.run(psql, input=statement, text=True, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=check, timeout=30)


def actor(uid, sid, statement, aal='aal1'):
    return (f"SET test.actor='{uid}'; SET test.session='{sid}'; SET test.aal='{aal}'; "
            f"SET ROLE authenticated; {statement}")


def denied(statement, code):
    result = sql(statement, check=False)
    if result.returncode == 0 or code not in result.stderr:
        raise AssertionError(f'Expected denial {code}; return code {result.returncode}.')


def held(statement):
    proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc.stdin.write(statement + '\n'); proc.stdin.close()
    ready, _, _ = select.select([proc.stdout], [], [], 15)
    if not ready or proc.stdout.readline().strip() != 'locked':
        proc.kill()
        raise AssertionError('Could not observe in-flight review transaction.')
    return proc


started = False
try:
    subprocess.run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name, '--network', 'none',
                            '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16'], env=env,
                   stdout=subprocess.DEVNULL, check=True)
    started = True
    if subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name],
                               env=env, text=True).strip() != 'none':
        raise RuntimeError('Test container is not network-disabled.')
    for _ in range(60):
        if subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            created = subprocess.run(docker + ['exec', name, 'createdb', '-U', 'postgres', 'candidate_review_test'],
                                     env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if created.returncode == 0:
                break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not start.')
    sql((ROOT / 'scripts/sql/candidate_review_test_setup.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261223000100_candidate_review.sql').read_text())
    sql((ROOT / 'supabase/migrations/20261223000200_hunt_candidates.sql').read_text())
    sql(f"""
    GRANT USAGE ON SCHEMA auth,talent_private TO authenticated;
    CREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);
    CREATE TYPE auth.aal_level AS ENUM ('aal1','aal2');
    CREATE TYPE auth.factor_status AS ENUM ('unverified','verified');
    ALTER TABLE auth.sessions ADD COLUMN aal auth.aal_level, ADD COLUMN factor_id uuid;
    CREATE TABLE auth.mfa_factors(id uuid PRIMARY KEY,user_id uuid NOT NULL,status auth.factor_status NOT NULL);
    CREATE OR REPLACE FUNCTION auth.jwt() RETURNS jsonb LANGUAGE sql STABLE AS $$
     SELECT jsonb_build_object('role','authenticated','sub',current_setting('test.actor',true),
       'session_id',current_setting('test.session',true),'aal',current_setting('test.aal',true)) $$;
    INSERT INTO auth.users(id,email_confirmed_at) VALUES ('{owner}',now()),('{other}',now()),('{admin}',now());
    INSERT INTO auth.sessions(id,user_id,aal,factor_id) VALUES ('{admin_session}','{admin}','aal2','30000000-0000-4000-8000-000000000005');
    INSERT INTO auth.mfa_factors VALUES ('30000000-0000-4000-8000-000000000005','{admin}','verified');
    CREATE TABLE talent_private.shortlist_releases(job_id uuid,client_id uuid,version integer,PRIMARY KEY(job_id,version));
    """)
    for filename in ('20261224000800_module9_access_foundation.sql',
                     '20261224001100_module9_apply_review_guard.sql',
                     '20261224001200_recruiter_account_status_guard.sql',
                     '20261224001300_module9_admin_session_mfa.sql',
                     '20261224001400_module9_hunt_guard.sql'):
        sql((ROOT / 'supabase/migrations' / filename).read_text())
    migration = Path(os.environ.get('MODULE9_TEST_CUTOVER_SQL', str(ROOT / 'supabase/migrations/20261224001800_module9_review_hunt_cutover.sql')))
    candidate = '30000000-0000-4000-8000-000000000011'
    sql(f"INSERT INTO public.talent_hunt_candidates(id,job_id,source_url,source_title,source_provider,created_by) VALUES ('{candidate}','{job}','https://www.linkedin.com/in/fictional-hunt/','Fictional engineer','recruiter_submitted','{owner}');")
    applies = [f"public.get_candidate_review('{client}','{job}','{application}',0)",
               f"public.change_candidate_stage('{client}','{job}','{application}','Applied','Screening','Fictional review')",
               f"public.override_candidate_score('{client}','{job}','{application}','{assessment}','Python',80,NULL,75,'Fictional review')"]
    hunts = [f"public.consume_hunt_search_quota('{client}','{job}')",
             f"public.list_hunt_candidates('{client}','{job}',0)",
             f"public.save_hunt_candidate('{client}','{job}','https://www.linkedin.com/in/fictional-new/','Fictional engineer')",
             f"public.get_hunt_history('{client}','{job}','{candidate}',0)",
             f"public.change_hunt_stage('{client}','{job}','{candidate}','Hunted','Under Review','Fictional review')",
             f"public.link_hunt_application('{client}','{job}','{candidate}',NULL,0,'{application}','Fictional confirmation',true)"]
    # Old default-off owner behavior works, and a failed migration rolls back.
    sql(actor(owner, owner_session, 'BEGIN; ' + ' '.join(f'SELECT {x};' for x in applies+hunts) + ' ROLLBACK;'))
    # A pre-existing enabled guard stays enforced and enabled after backfill,
    # while the other false guard remains unknown; roll this test back.
    sql("BEGIN; UPDATE talent_private.m9_hunt_rpc_gate SET enabled=true; " + migration.read_text() + " DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM talent_private.m9_hunt_rpc_gate WHERE enabled AND access_enabled AND cutover='enforced') OR NOT EXISTS(SELECT 1 FROM talent_private.m9_apply_review_gate WHERE enabled AND NOT access_enabled AND cutover='unknown') OR NOT EXISTS(SELECT 1 FROM talent_private.m9_guard_cutover_events WHERE gate_name='hunt_rpc' AND previous_enabled IS TRUE AND previous_cutover IS NULL) OR NOT EXISTS(SELECT 1 FROM talent_private.m9_guard_cutover_events WHERE gate_name='apply_review' AND previous_enabled IS FALSE AND previous_cutover IS NULL) THEN RAISE EXCEPTION 'Backfill mismatch'; END IF; END $$; ROLLBACK;")
    denied('BEGIN; ' + migration.read_text() + ' SELECT 1/0; COMMIT;', '22012')
    assert sql("SELECT count(*) FROM information_schema.columns WHERE table_schema='talent_private' AND table_name='m9_apply_review_gate' AND column_name='cutover';").stdout.strip() == '0'
    # Simulate an old function already invoked but descheduled before SELECT.
    # Its body is the actual prior body with a synthetic advisory wait inserted.
    for source, fname in (('20261224001100_module9_apply_review_guard.sql','m9_guard_apply_review'),
                          ('20261224001400_module9_hunt_guard.sql','m9_guard_hunt_rpc')):
        prior = (ROOT / 'supabase/migrations' / source).read_text()
        start = prior.index('CREATE FUNCTION talent_private.'+fname)
        end = prior.index('END $$;', start) + len('END $$;')
        prior = prior[start:end].replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION', 1)
        prior = prior.replace('BEGIN\n SELECT', "BEGIN\n RAISE NOTICE 'PINNED_OLD_BODY'; PERFORM pg_advisory_xact_lock(634219);\n SELECT", 1)
        sql(prior)
    sql(f"SELECT talent_private.m9_bootstrap_admin('{admin}'); UPDATE talent_private.m9_access_gate SET enabled=true;")
    # A separately owned fictional job has a valid recruiter grant. Its pinned
    # legacy bodies will show why a complete drain is mandatory for strict 503.
    other_job = '30000000-0000-4000-8000-000000000012'
    other_application = '30000000-0000-4000-8000-000000000013'
    sql(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{other_job}','{client}','{other}','Active'); INSERT INTO public.talent_applications(id,job_id) VALUES('{other_application}','{other_job}');")
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('30000000-0000-4000-8000-000000000014','30000000-0000-4000-8000-000000000015','{other}','{client}','{other_job}','recruiter',NULL);", 'aal2'))
    granted_apply = f"public.get_candidate_review('{client}','{other_job}','{other_application}',0)"
    granted_hunt = f"public.list_hunt_candidates('{client}','{other_job}',0)"
    holder = held("BEGIN; DO $$ BEGIN PERFORM pg_advisory_xact_lock(634219); END $$; SELECT 'locked'; SELECT pg_sleep(10); COMMIT;")
    waiters = []
    for index, (uid, sid, expression, should_succeed) in enumerate(((owner, owner_session, applies[0], False),
                                                                       (owner, owner_session, hunts[1], False),
                                                                       (other, other_session, granted_apply, True),
                                                                       (other, other_session, granted_hunt, True))):
        proc = subprocess.Popen(psql, text=True, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        proc.stdin.write(f"SET application_name='m9_cutover_waiter_{index}'; " + actor(uid, sid, f'SELECT {expression};') + '\n')
        proc.stdin.close(); waiters.append((proc, should_succeed))
    for _ in range(50):
        waiting = sql("SELECT count(*) FROM pg_stat_activity WHERE application_name LIKE 'm9_cutover_waiter_%' AND wait_event='advisory';").stdout.strip()
        if waiting == '4': break
        time.sleep(.1)
    else: raise AssertionError('Old guard invocations did not reach the test fence.')
    sql('BEGIN; ' + migration.read_text() + ' COMMIT;')
    # Both unknown states reject all nine new-body calls, even when roles work.
    for expression in applies+hunts:
        denied(actor(owner, owner_session, f'SELECT {expression};'), 'PT503')
    assert holder.wait(timeout=15)==0, holder.stderr.read()
    for expression in (granted_apply, granted_hunt):
        denied(actor(other, other_session, f'SELECT {expression};'), 'PT503')
    for proc, should_succeed in waiters:
        code = proc.wait(timeout=15)
        error = proc.stderr.read()
        assert 'PINNED_OLD_BODY' in error, 'Expected old guard body to remain pinned'
        if should_succeed:
            assert code == 0, 'Pinned granted owner did not demonstrate the drain requirement'
        else:
            assert code != 0 and 'PT404' in error, 'Pinned guard did not enforce recruiter grant'
    assert sql("SELECT bool_and(enabled AND NOT access_enabled AND cutover='unknown') FROM (SELECT enabled,access_enabled,cutover FROM talent_private.m9_apply_review_gate UNION ALL SELECT enabled,access_enabled,cutover FROM talent_private.m9_hunt_rpc_gate) g;").stdout.strip()=='t'
    # The two new audit records make the unknown migration state visible.
    assert sql("SELECT count(*) FROM talent_private.m9_guard_cutover_events WHERE previous_cutover IS NULL AND new_cutover='unknown';").stdout.strip()=='2'
    for table in ('m9_apply_review_gate','m9_hunt_rpc_gate','m9_guard_cutover_events'):
        for role in ('anon','authenticated','service_role'):
            sql(f"DO $$ BEGIN IF has_table_privilege('{role}','talent_private.{table}','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN RAISE EXCEPTION 'cutover table privilege'; END IF; END $$;")
    for role in ('anon','authenticated','service_role'):
        sql(f"DO $$ BEGIN IF has_sequence_privilege('{role}','talent_private.m9_guard_cutover_events_id_seq','USAGE,SELECT,UPDATE') THEN RAISE EXCEPTION 'cutover sequence privilege'; END IF; END $$;")
    signatures = ['get_candidate_review(uuid,uuid,uuid,integer)',
                  'change_candidate_stage(uuid,uuid,uuid,text,text,text)',
                  'override_candidate_score(uuid,uuid,uuid,uuid,text,integer,bigint,integer,text)',
                  'consume_hunt_search_quota(uuid,uuid)', 'list_hunt_candidates(uuid,uuid,integer)',
                  'save_hunt_candidate(uuid,uuid,text,text)', 'get_hunt_history(uuid,uuid,uuid,integer)',
                  'change_hunt_stage(uuid,uuid,uuid,text,text,text)',
                  'link_hunt_application(uuid,uuid,uuid,uuid,bigint,uuid,text,boolean)']
    for sig in signatures:
        sql(f"DO $$ BEGIN IF NOT has_function_privilege('authenticated','public.{sig}','EXECUTE') OR has_function_privilege('anon','public.{sig}','EXECUTE') OR has_function_privilege('service_role','public.{sig}','EXECUTE') OR has_function_privilege('authenticated','talent_private.{sig}','EXECUTE') OR has_function_privilege('service_role','talent_private.{sig}','EXECUTE') OR has_function_privilege('anon','talent_private.{sig}','EXECUTE') THEN RAISE EXCEPTION 'RPC privilege mismatch'; END IF; END $$;")
    for gate in ('apply_review','hunt_rpc'):
        for signature in (f'm9_{gate}_initialize_fresh(text)', f'm9_{gate}_initialize_restricted()', f'm9_{gate}_activate()', f'm9_{gate}_pause()'):
            sql(f"DO $$ BEGIN IF has_function_privilege('authenticated','talent_private.{signature}','EXECUTE') OR has_function_privilege('service_role','talent_private.{signature}','EXECUTE') THEN RAISE EXCEPTION 'cutover function privilege'; END IF; END $$;")
    # Unknown may be resolved conservatively, and aborted decisions leave
    # both gate state and the private audit untouched.
    before = sql("SELECT count(*) FROM talent_private.m9_guard_cutover_events;").stdout.strip()
    sql("BEGIN; SELECT talent_private.m9_hunt_rpc_initialize_restricted(); DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM talent_private.m9_hunt_rpc_gate WHERE cutover='enforced' AND enabled AND NOT access_enabled) THEN RAISE EXCEPTION 'restricted initialization mismatch'; END IF; END $$; ROLLBACK;")
    sql("BEGIN; SELECT talent_private.m9_apply_review_initialize_fresh('fictional-clean-local-db'); ROLLBACK;")
    assert sql("SELECT count(*) FROM talent_private.m9_guard_cutover_events;").stdout.strip()==before
    assert sql("SELECT bool_and(cutover='unknown') FROM (SELECT cutover FROM talent_private.m9_apply_review_gate UNION ALL SELECT cutover FROM talent_private.m9_hunt_rpc_gate) g;").stdout.strip()=='t'
    # Trusted external fresh provenance enables only a legacy-off branch; the
    # reference is an operator claim, not evidence verified by the database.
    denied("SELECT talent_private.m9_apply_review_initialize_fresh('');", 'P0001')
    sql("SELECT talent_private.m9_apply_review_initialize_fresh('fictional-clean-local-db');")
    sql(actor(owner, owner_session, 'BEGIN; ' + ' '.join(f'SELECT {x};' for x in applies) + ' ROLLBACK;'))
    denied('UPDATE talent_private.m9_apply_review_gate SET enabled=false;', 'P0001')
    # Pausing legacy is an irreversible fail-closed cutover, not a no-op.
    sql('SELECT talent_private.m9_apply_review_pause();')
    denied(actor(owner, owner_session, f'SELECT {applies[0]};'), 'PT503')
    denied("SELECT talent_private.m9_apply_review_initialize_fresh('second-claim');", 'P0001')
    # Unknown pause also latches; changing either old bit cannot bypass it.
    sql('SELECT talent_private.m9_hunt_rpc_pause();')
    denied(actor(owner, owner_session, f'SELECT {hunts[1]};'), 'PT503')
    for table in ('m9_apply_review_gate','m9_hunt_rpc_gate'):
        denied(f'UPDATE talent_private.{table} SET enabled=false;', 'P0001')
        assert sql(f"SELECT enabled AND NOT access_enabled AND cutover='enforced' FROM talent_private.{table};").stdout.strip()=='t'
        denied(f"UPDATE talent_private.{table} SET cutover='legacy',provenance='fictional-claim',enabled=false;", 'P0001')
        denied(f'DELETE FROM talent_private.{table};', 'P0001')
        denied(f'TRUNCATE talent_private.{table};', 'P0001')
    denied('DELETE FROM talent_private.m9_guard_cutover_events;', 'P0001')
    denied('TRUNCATE talent_private.m9_guard_cutover_events;', 'P0001')
    sql('SELECT talent_private.m9_apply_review_activate(); SELECT talent_private.m9_hunt_rpc_activate();')
    for expression in applies+hunts:
        denied(actor(owner, owner_session, f'SELECT {expression};'), 'PT404')
    sql('SELECT talent_private.m9_apply_review_pause(); SELECT talent_private.m9_hunt_rpc_pause();')
    denied(actor(owner, owner_session, f'SELECT {applies[0]};'), 'PT503')
    denied(actor(owner, owner_session, f'SELECT {hunts[1]};'), 'PT503')
    sql('SELECT talent_private.m9_apply_review_activate(); SELECT talent_private.m9_hunt_rpc_activate();')
    sql(actor(admin, admin_session, f"SELECT public.m9_access_grant('{grant}','{request}','{owner}','{client}','{job}','recruiter',NULL);", 'aal2'))
    sql(actor(owner, owner_session, 'BEGIN; ' + ' '.join(f'SELECT {x};' for x in applies+hunts) + ' ROLLBACK;'))
    denied(actor(owner, owner_session, f"SELECT public.list_hunt_candidates('{other}','{job}',0);"), 'PT404')
    sql('UPDATE talent_private.m9_access_gate SET enabled=false;')
    denied(actor(owner, owner_session, f'SELECT {applies[0]};'), 'PT503')
    denied(actor(owner, owner_session, f'SELECT {hunts[1]};'), 'PT503')
    sql('UPDATE talent_private.m9_access_gate SET enabled=true;')
    assert int(sql("SELECT count(*) FROM talent_private.m9_guard_cutover_events WHERE gate_name='apply_review' AND previous_cutover='unknown' AND new_cutover='legacy' AND provenance='fictional-clean-local-db';").stdout.strip()) == 1
    # A gate pause cannot overtake an in-flight authorized read.
    reader = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {applies[0]}; END$$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    start=time.monotonic(); sql('SELECT talent_private.m9_apply_review_pause();')
    assert time.monotonic()-start>1, 'pause did not wait for read'
    assert reader.wait(timeout=10)==0, reader.stderr.read()
    denied(actor(owner, owner_session, f'SELECT {applies[0]};'), 'PT503')
    sql('SELECT talent_private.m9_apply_review_activate();')
    # Same-job guarded paths share the original job advisory lock.
    first = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {hunts[1]}; END$$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    start=time.monotonic(); sql(actor(owner, owner_session, f'SELECT {applies[0]};'))
    assert time.monotonic()-start>1, 'APPLY did not wait for HUNT'
    assert first.wait(timeout=10)==0, first.stderr.read()
    # Revocation serializes with an in-flight guarded read.
    reader = held(actor(owner, owner_session, f"BEGIN; DO $$BEGIN PERFORM {applies[0]}; END$$; SELECT 'locked'; SELECT pg_sleep(3); COMMIT;"))
    start=time.monotonic()
    sql(actor(admin, admin_session, f"SELECT public.m9_access_revoke('{grant}','{client}','{job}',1,'{str(uuid4())}');", 'aal2'))
    assert time.monotonic()-start>1, 'revoke did not wait for read'
    assert reader.wait(timeout=10)==0, reader.stderr.read()
    for expression in applies+hunts: denied(actor(owner, owner_session, f'SELECT {expression};'), 'PT404')
    print('PASS: unknown cutover, pinned legacy guards, sticky gates, ACL, tenant isolation and concurrency')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
