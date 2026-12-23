"""Synthetic HUNT races; requires the isolated SQL fixtures and network-disabled Docker."""
import os
import subprocess
import time

name = os.environ.get('HUNT_TEST_CONTAINER', 'codex-hunt-assessment-test')
env = {k: v for k, v in os.environ.items() if k not in {'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'}}
docker = ['docker', '--host=unix:///var/run/docker.sock']

def run(*args):
    return subprocess.run([*docker, *args], check=True, text=True, capture_output=True, env=env).stdout.strip()

assert run('inspect', '--format', '{{.HostConfig.NetworkMode}}', name) == 'none'
psql = [*docker, 'exec', '-i', name, 'psql', '-X', '-U', 'postgres', '-d', 'candidate_review_test', '-v', 'ON_ERROR_STOP=1', '-qAt']
def query(sql):
    return subprocess.run(psql, input=sql, text=True, capture_output=True, check=True, env=env).stdout.strip()

actor = "00000000-0000-4000-8000-000000000002"
session = "00000000-0000-4000-8000-000000000001"
client = "00000000-0000-4000-8000-000000000004"
job = "00000000-0000-4000-8000-000000000003"
prefix = f"SET ROLE authenticated; SELECT set_config('test.actor','{actor}',false); SELECT set_config('test.session','{session}',false);"
candidate = query("SELECT id FROM public.talent_hunt_candidates WHERE source_url='https://www.linkedin.com/in/hunt-assessment-fixture/'")
assert len(candidate) == 36
query("DELETE FROM talent_private.assessment_generation_quota; UPDATE public.talent_hunt_assessment_requests SET state='failed' WHERE state='pending';")

def race(first_sql, second_sql):
    first = subprocess.Popen(psql, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        first.stdin.write(first_sql); first.stdin.close()
        for _ in range(50):
            waiting = query("SELECT count(*) FROM pg_stat_activity WHERE datname='candidate_review_test' AND query LIKE '%pg_sleep(3)%' AND wait_event='PgSleep'")
            if waiting == '1': break
            time.sleep(.1)
        else: raise AssertionError('first transaction did not acquire its locks')
        second = subprocess.run(psql, input=second_sql, env=env, text=True, capture_output=True, timeout=15)
        first.wait(timeout=15)
        assert first.returncode == 0, first.stderr.read()
        return second
    finally:
        if first.poll() is None:
            first.terminate(); first.wait(timeout=10)

request = '10000000-0000-4000-8000-000000000010'
call = f"SELECT public.reserve_hunt_assessment('{client}','{job}','{candidate}','{request}','Race fictional evidence',true,true);"
result = race(prefix+'BEGIN; '+call+' SELECT pg_sleep(3); COMMIT;', prefix+call)
assert result.returncode == 0 and '"state": "pending"' in result.stdout, (result.stdout, result.stderr)
assert query('SELECT count(*) FROM talent_private.assessment_generation_quota') == '1'
assert query(f"SELECT count(*) FROM public.talent_hunt_assessment_requests WHERE id='{request}'") == '1'

assessment = query(f"SELECT id FROM public.talent_hunt_assessments WHERE candidate_id='{candidate}' ORDER BY version DESC LIMIT 1")
first = f"SELECT public.override_hunt_competency_score('{client}','{job}','{candidate}','{assessment}','SQL',60,NULL,75,'First reviewer');"
second = f"SELECT public.override_hunt_competency_score('{client}','{job}','{candidate}','{assessment}','SQL',60,NULL,70,'Second reviewer');"
result = race(prefix+'BEGIN; '+first+' SELECT pg_sleep(3); COMMIT;', prefix+second)
assert result.returncode != 0 and 'Score changed; reload.' in result.stderr, result.stderr
assert query(f"SELECT count(*) FROM public.talent_hunt_assessment_overrides WHERE assessment_id='{assessment}' AND competency_name='SQL'") == '1'
print('PASS HUNT concurrent same-request reservation and stale override')
