"""Run after the candidate-review SQL fixtures in the isolated local container."""
import os
import subprocess
import time

NAME = "codex-candidate-review-db"
DATABASE = "candidate_review_test"
ENV = {k: v for k, v in os.environ.items() if k not in {
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"
}}
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]


def run(*args):
    return subprocess.run([*DOCKER, *args], env=ENV, text=True, capture_output=True, check=True).stdout.strip()


assert run("inspect", "--format", "{{.HostConfig.NetworkMode}}", NAME) == "none"
PSQL = [*DOCKER, "exec", "-i", NAME, "psql", "-X", "-U", "postgres", "-d", DATABASE, "-v", "ON_ERROR_STOP=1", "-qAt"]
PREFIX = """SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
"""
ARGS = "'00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003','00000000-0000-4000-8000-000000000005'"
first_sql = PREFIX + f"BEGIN; SELECT public.change_candidate_stage({ARGS},'Screening','Under Review','first reviewer'); SELECT pg_sleep(3); COMMIT;"
second_sql = PREFIX + f"SELECT public.change_candidate_stage({ARGS},'Screening','Rejected','second reviewer');"
first = subprocess.Popen(PSQL, env=ENV, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
try:
    first.stdin.write(first_sql); first.stdin.close()
    # Wait until the first transaction is holding its row lock and sleeping.
    for _ in range(50):
        active = run("exec", NAME, "psql", "-U", "postgres", "-d", DATABASE, "-qAt", "-c",
                     "SELECT count(*) FROM pg_stat_activity WHERE datname='candidate_review_test' AND query LIKE '%pg_sleep(3)%' AND wait_event='PgSleep'")
        if active == "1": break
        time.sleep(0.1)
    else: raise AssertionError("First test transaction did not reach its lock hold")
    second = subprocess.run(PSQL, env=ENV, input=second_sql, text=True, capture_output=True, timeout=15)
    first.wait(timeout=15)
    assert first.returncode == 0, first.stderr.read()
    assert second.returncode != 0 and "Application changed; reload." in second.stderr
    result = run("exec", NAME, "psql", "-U", "postgres", "-d", DATABASE, "-qAt", "-c",
        "SELECT status || ':' || (SELECT count(*) FROM public.talent_candidate_review_events WHERE reason IN ('first reviewer','second reviewer')) FROM public.talent_applications WHERE id='00000000-0000-4000-8000-000000000005'")
    assert result == "Under Review:1", result
    print("candidate review concurrent stale-stage test passed")
finally:
    if first.poll() is None:
        first.terminate(); first.wait(timeout=10)
