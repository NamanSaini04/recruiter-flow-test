"""Run only against the network-disabled disposable APPLY migration fixture."""
import os
import subprocess
import time

NAME = os.getenv("APPLY_TEST_CONTAINER", "codex-apply-assessment-db")
ENV = {k: v for k, v in os.environ.items() if k not in {"DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"}}
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]


def docker(*args):
    return subprocess.run([*DOCKER, *args], env=ENV, text=True, capture_output=True, check=True).stdout.strip()


assert docker("inspect", "--format", "{{.HostConfig.NetworkMode}}", NAME) == "none"
PSQL = [*DOCKER, "exec", "-i", NAME, "psql", "-X", "-U", "postgres", "-d", "assessment_generation_test", "-v", "ON_ERROR_STOP=1", "-qAt"]
setup = """
TRUNCATE talent_private.assessment_generation_quota;
INSERT INTO public.talent_applications(id,job_id,screening_revision) VALUES
 ('00000000-0000-4000-8000-000000000015','00000000-0000-4000-8000-000000000003',1),
 ('00000000-0000-4000-8000-000000000016','00000000-0000-4000-8000-000000000003',1),
 ('00000000-0000-4000-8000-000000000017','00000000-0000-4000-8000-000000000003',1),
 ('00000000-0000-4000-8000-000000000018','00000000-0000-4000-8000-000000000003',1),
 ('00000000-0000-4000-8000-000000000019','00000000-0000-4000-8000-000000000003',1),
 ('00000000-0000-4000-8000-000000000020','00000000-0000-4000-8000-000000000003',1);
INSERT INTO public.talent_application_assessment_contexts(application_id,competency_revision,screening_revision,competency_framework,screening_questionnaire)
 SELECT x.id,c.competency_revision,c.screening_revision,c.competency_framework,c.screening_questionnaire
 FROM public.talent_application_assessment_contexts c CROSS JOIN (VALUES
 ('00000000-0000-4000-8000-000000000015'::uuid),('00000000-0000-4000-8000-000000000016'::uuid),
 ('00000000-0000-4000-8000-000000000017'::uuid),('00000000-0000-4000-8000-000000000018'::uuid),
 ('00000000-0000-4000-8000-000000000019'::uuid),('00000000-0000-4000-8000-000000000020'::uuid)) x(id)
 WHERE c.application_id='00000000-0000-4000-8000-000000000005';
"""
subprocess.run(PSQL, input=setup, env=ENV, text=True, capture_output=True, check=True)
prefix = r"""\set VERBOSITY verbose
SET ROLE authenticated;
SELECT set_config('test.actor','00000000-0000-4000-8000-000000000002',false);
SELECT set_config('test.session','00000000-0000-4000-8000-000000000001',false);
"""


def sql(app, req):
    return prefix + ("SELECT public.reserve_recruiter_application_assessment("
        "'00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000003',"
        f"'{app}','{req}',1,1);")


def race(app, first_id, second_id, second_app=None, require_advisory_wait=False):
    first_sql = sql(app, first_id).replace("SELECT public.reserve", "BEGIN; SELECT public.reserve") + "SELECT pg_sleep(5); COMMIT;"
    first = subprocess.Popen(PSQL, env=ENV, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        first.stdin.write(first_sql)
        first.stdin.close()
        for _ in range(60):
            active = docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
                "SELECT count(*) FROM pg_stat_activity WHERE datname='assessment_generation_test' AND query LIKE '%pg_sleep(5)%' AND wait_event='PgSleep'")
            if active == "1":
                break
            time.sleep(0.1)
        else:
            raise AssertionError("First transaction did not hold its reservation")
        if require_advisory_wait:
            second_proc = subprocess.Popen(PSQL, env=ENV, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                second_proc.stdin.write(sql(second_app or app, second_id))
                second_proc.stdin.close()
                second_proc.stdin = None
                for _ in range(30):
                    waiting = docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
                        "SELECT count(*) FROM pg_stat_activity WHERE datname='assessment_generation_test' AND wait_event='advisory' AND query LIKE '%reserve_recruiter_application_assessment%'")
                    if waiting == "1":
                        break
                    if first.poll() is not None:
                        raise AssertionError("Second transaction did not reach the shared quota lock before first committed")
                    time.sleep(0.1)
                else:
                    raise AssertionError("Second transaction did not wait on the shared quota lock")
                out, err = second_proc.communicate(timeout=15)
                second = subprocess.CompletedProcess(PSQL, second_proc.returncode, out, err)
            finally:
                if second_proc.poll() is None:
                    second_proc.terminate()
                    second_proc.wait(timeout=10)
        else:
            second = subprocess.run(PSQL, input=sql(second_app or app, second_id), env=ENV, text=True, capture_output=True, timeout=15)
        first.wait(timeout=15)
        assert first.returncode == 0, first.stderr.read()
        return second
    finally:
        if first.poll() is None:
            first.terminate()
            first.wait(timeout=10)


app = "00000000-0000-4000-8000-000000000015"
same = "00000000-0000-4000-8000-000000000025"
result = race(app, same, same)
assert result.returncode == 0 and '"state": "pending"' in result.stdout, result.stderr
app = "00000000-0000-4000-8000-000000000016"
result = race(app, "00000000-0000-4000-8000-000000000026", "00000000-0000-4000-8000-000000000027")
assert result.returncode != 0 and "Assessment generation already in progress." in result.stderr, result.stderr
assert docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
    "SELECT count(*) FROM talent_private.assessment_generation_quota") == "2"
# Separate application locks permit both transactions to inspect the same
# still-uncommitted request UUID. The losing insert must roll back its quota
# reservation and return the explicit conflict, not raw unique_violation.
docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
       "TRUNCATE talent_private.assessment_generation_quota")
shared = "00000000-0000-4000-8000-000000000028"
result = race("00000000-0000-4000-8000-000000000017", shared, shared,
              second_app="00000000-0000-4000-8000-000000000018", require_advisory_wait=True)
assert result.returncode != 0 and "PT409" in result.stderr and "Assessment request identifier conflict." in result.stderr, result.stderr
assert docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
              "SELECT count(*) FROM talent_private.assessment_generation_quota") == "1"
assert docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
              f"SELECT count(*) FROM talent_private.apply_assessment_requests WHERE request_id='{shared}'") == "1"
# Conflict must win over PT429 even when the winner uses the last actor slot.
docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
       "TRUNCATE talent_private.assessment_generation_quota; INSERT INTO talent_private.assessment_generation_quota(actor_id,reserved_at) SELECT '00000000-0000-4000-8000-000000000002'::uuid,clock_timestamp() FROM generate_series(1,2)")
shared = "00000000-0000-4000-8000-000000000029"
result = race("00000000-0000-4000-8000-000000000019", shared, shared,
              second_app="00000000-0000-4000-8000-000000000020", require_advisory_wait=True)
assert result.returncode != 0 and "PT409" in result.stderr and "Assessment request identifier conflict." in result.stderr, result.stderr
assert docker("exec", NAME, "psql", "-U", "postgres", "-d", "assessment_generation_test", "-qAt", "-c",
              "SELECT count(*) FROM talent_private.assessment_generation_quota") == "3"
print("APPLY concurrent same-key, competing-request and cross-application conflict checks passed")
