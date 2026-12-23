"""Run after HUNT SQL fixture on the network-disabled disposable database."""
import os
import subprocess
import time

NAME = "codex-hunt-review-db2"
ENV = {k: v for k, v in os.environ.items() if k not in {"DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"}}
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]


def docker(*args):
    return subprocess.run([*DOCKER, *args], env=ENV, text=True, capture_output=True, check=True).stdout.strip()


assert docker("inspect", "--format", "{{.HostConfig.NetworkMode}}", NAME) == "none"
PSQL = [*DOCKER, "exec", "-i", NAME, "psql", "-X", "-U", "postgres", "-d", "candidate_review_test", "-v", "ON_ERROR_STOP=1", "-qAt"]
PREFIX = """SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
"""
ARGS = "'00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003'"
url = "https://www.linkedin.com/in/fictional-concurrency/"
first_sql = PREFIX + f"BEGIN; SELECT public.save_hunt_candidate({ARGS},'{url}','Fictional Engineer'); SELECT pg_sleep(3); COMMIT;"
second_sql = PREFIX + f"SELECT public.save_hunt_candidate({ARGS},'{url}','Fictional Engineer');"


def concurrent(first_sql, second_sql):
    first = subprocess.Popen(PSQL, env=ENV, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        first.stdin.write(first_sql); first.stdin.close()
        for _ in range(50):
            active = docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-qAt", "-c",
                "SELECT count(*) FROM pg_stat_activity WHERE datname='candidate_review_test' AND query LIKE '%pg_sleep(3)%' AND wait_event='PgSleep'")
            if active == "1": break
            time.sleep(0.1)
        else: raise AssertionError("First transaction did not acquire its lock")
        second = subprocess.run(PSQL, env=ENV, input=second_sql, text=True, capture_output=True, timeout=15)
        first.wait(timeout=15)
        assert first.returncode == 0, first.stderr.read()
        return second
    finally:
        if first.poll() is None:
            first.terminate(); first.wait(timeout=10)


second = concurrent(first_sql, second_sql)
assert second.returncode == 0 and '"created": false' in second.stdout, second.stderr
rows = docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-qAt", "-c",
              f"SELECT id FROM public.talent_hunt_candidates WHERE source_url='{url}'")
assert len(rows.splitlines()) == 1
candidate = rows
first = PREFIX + f"BEGIN; SELECT public.change_hunt_stage({ARGS},'{candidate}','Hunted','Under Review','first recruiter'); SELECT pg_sleep(3); COMMIT;"
second = PREFIX + f"SELECT public.change_hunt_stage({ARGS},'{candidate}','Hunted','Rejected','second recruiter');"
result = concurrent(first, second)
assert result.returncode != 0 and "Candidate changed; reload." in result.stderr
state = docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-qAt", "-c",
    f"SELECT status || ':' || (SELECT count(*) FROM public.talent_hunt_events WHERE candidate_id='{candidate}') FROM public.talent_hunt_candidates WHERE id='{candidate}'")
assert state == "Under Review:1", state
# With four existing reservations, racing the same actor for the final slot
# must create exactly one reservation, even across separate database sessions.
docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-v", "ON_ERROR_STOP=1", "-qAt", "-c",
       "DELETE FROM talent_private.hunt_search_quota; INSERT INTO talent_private.hunt_search_quota(actor_id,reserved_at) SELECT '00000000-0000-4000-8000-000000000002'::uuid,clock_timestamp() FROM generate_series(1,4)")
first = PREFIX + f"BEGIN; SELECT public.consume_hunt_search_quota({ARGS}); SELECT pg_sleep(3); COMMIT;"
second = PREFIX + f"SELECT public.consume_hunt_search_quota({ARGS});"
result = concurrent(first, second)
assert result.returncode == 0 and 1 <= int(result.stdout.strip().splitlines()[-1]) <= 60, (result.stdout, result.stderr)
count = docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-qAt", "-c", "SELECT count(*) FROM talent_private.hunt_search_quota")
assert count == "5", count
# Independent actors racing for the final global slot serialize too.
docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-v", "ON_ERROR_STOP=1", "-qAt", "-c",
       "DELETE FROM talent_private.hunt_search_quota; INSERT INTO talent_private.hunt_search_quota(actor_id,reserved_at) SELECT gen_random_uuid(),clock_timestamp() FROM generate_series(1,29)")
second_actor = """SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000008',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000007',false);
"""
second_args = "'00000000-0000-4000-8000-000000000013','00000000-0000-4000-8000-000000000012'"
result = concurrent(PREFIX + f"BEGIN; SELECT public.consume_hunt_search_quota({ARGS}); SELECT pg_sleep(3); COMMIT;",
                    second_actor + f"SELECT public.consume_hunt_search_quota({second_args});")
assert result.returncode == 0 and 1 <= int(result.stdout.strip().splitlines()[-1]) <= 60, (result.stdout, result.stderr)
count = docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-qAt", "-c", "SELECT count(*) FROM talent_private.hunt_search_quota")
assert count == "30", count
docker("exec", NAME, "psql", "-U", "postgres", "-d", "candidate_review_test", "-qAt", "-c", "DELETE FROM talent_private.hunt_search_quota")
print("HUNT concurrent duplicate, stale-stage and shared-quota checks passed")
