"""Optional fictional concurrency checks, only against a network-disabled Docker fixture.

Prepare the disposable assessment_generation_test fixture and shortlist migration,
then explicitly set SHORTLIST_TEST_CONTAINER to a uniquely named
`codex-shortlist-*` container. Never point this script at an existing service.
"""
import json
import os
import re
import subprocess
import time

NAME = os.environ.get("SHORTLIST_TEST_CONTAINER", "")
if not re.fullmatch(r"codex-shortlist-[a-z0-9-]+", NAME):
    raise SystemExit("A uniquely named codex-shortlist-* disposable container is required.")
env = {k: v for k, v in os.environ.items() if k not in {
    "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"}}
docker = ["docker", "--host=unix:///var/run/docker.sock"]
network = subprocess.check_output(docker + ["inspect", "--format", "{{.HostConfig.NetworkMode}}", NAME], env=env, text=True).strip()
if network != "none":
    raise SystemExit("The disposable container must use network mode none.")
base = docker + ["exec", "-i", NAME, "psql", "-X", "-U", "postgres", "-d", "assessment_generation_test", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose", "-qAt"]

def run(sql):
    return subprocess.run(base, input=sql, text=True, env=env, capture_output=True, check=True).stdout.strip()

def start(tag, sql):
    proc = subprocess.Popen(base, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    proc.stdin.write("SET application_name='" + tag + "';\n" + sql)
    proc.stdin.close()
    proc.stdin = None
    return proc

def finish(proc):
    out, err = proc.communicate(timeout=30)
    return proc.returncode, out.strip(), err.strip()

def wait_for(tag, condition):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        result = run("SELECT count(*) FROM pg_stat_activity WHERE application_name='" + tag + "' AND " + condition + ";")
        if result == "1":
            return
        time.sleep(0.1)
    raise AssertionError("Expected session did not reach " + condition + ": " + tag)

def owner(sql):
    return "SET test.actor='00000000-0000-4000-8000-000000000002'; SET test.session='00000000-0000-4000-8000-000000000001'; SET ROLE authenticated; " + sql

def assert_conflict(result):
    code, _, err = result
    if code == 0 or "PT409" not in err:
        raise AssertionError("Expected a safe PT409 conflict: " + repr(result))

client = "00000000-0000-4000-8000-000000000004"
job = "00000000-0000-4000-8000-000000000003"
app = "00000000-0000-4000-8000-000000000005"
hunt = "20000000-0000-4000-8000-000000000001"
items = json.dumps([{"kind":"apply","id":app,"note":"fictional"},{"kind":"hunt","id":hunt,"note":"fictional"}], separators=(",", ":"))
if run("SELECT current_database();") != "assessment_generation_test":
    raise SystemExit("Unexpected database.")
if run("SELECT marker FROM talent_private.shortlist_test_marker;") != "fictional-shortlist-fixture-v1":
    raise SystemExit("Missing fictional shortlist fixture marker.")
run("UPDATE talent_private.assessment_dev_gate SET enabled=true WHERE singleton;")
run(owner(f"SELECT public.save_shortlist_draft('{client}','{job}',4,'Fictional','{items}'::jsonb);"))

# A release and a save competing for the same draft serialize. The late save
# rejects its stale revision, and no audit/version row is partially created.
holder = start("shortlist_draft_holder", f"BEGIN; SELECT 1 FROM talent_private.shortlist_drafts WHERE job_id='{job}' FOR UPDATE; SELECT pg_sleep(7); COMMIT;")
wait_for("shortlist_draft_holder", "wait_event='PgSleep'")
release = start("shortlist_release_waiter", owner(f"SELECT public.release_shortlist('{client}','{job}',5,'30000000-0000-4000-8000-000000000001');"))
wait_for("shortlist_release_waiter", "wait_event_type='Lock'")
save = start("shortlist_save_waiter", owner(f"SELECT public.save_shortlist_draft('{client}','{job}',5,'Competing note','{items}'::jsonb);"))
wait_for("shortlist_save_waiter", "wait_event_type='Lock'")
assert finish(holder)[0] == 0
released = finish(release)
assert released[0] == 0, released
assert_conflict(finish(save))
assert run(f"SELECT count(*) FROM talent_private.shortlist_releases WHERE job_id='{job}' AND version=2;") == "1"
print("PASS: concurrent release and stale draft save serialize")

# Hold a source row while release attempts it: NOWAIT fails closed with a
# normal conflict, without waiting in a job/source lock inversion.
run(owner(f"SELECT public.save_shortlist_draft('{client}','{job}',6,'Fictional','{items}'::jsonb);"))
holder = start("shortlist_source_holder", f"BEGIN; SELECT 1 FROM public.talent_applications WHERE id='{app}' FOR UPDATE; SELECT pg_sleep(5); COMMIT;")
wait_for("shortlist_source_holder", "wait_event='PgSleep'")
blocked = start("shortlist_source_release", owner(f"SELECT public.release_shortlist('{client}','{job}',7,'30000000-0000-4000-8000-000000000002');"))
assert_conflict(finish(blocked))
assert finish(holder)[0] == 0
assert run("SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id='30000000-0000-4000-8000-000000000002';") == "0"
print("PASS: concurrent source update prevents release without deadlock")

# Exercise an actual held recruiter override, not just a synthetic row lock.
# The release must reject the newly committed score watermark and preserve the
# previous released version and its original evidence.
override = start("shortlist_override_holder", owner(f"BEGIN; SELECT public.override_candidate_score('{client}','{job}','{app}','20000000-0000-4000-8000-000000000004','SQL',NULL,NULL,71,'Fictional review'); SELECT pg_sleep(5); COMMIT;"))
wait_for("shortlist_override_holder", "wait_event='PgSleep'")
stale = start("shortlist_override_release", owner(f"SELECT public.release_shortlist('{client}','{job}',7,'30000000-0000-4000-8000-000000000003');"))
wait_for("shortlist_override_release", "wait_event_type='Lock'")
assert finish(override)[0] == 0
assert_conflict(finish(stale))
assert run("SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id='30000000-0000-4000-8000-000000000003';") == "0"
print("PASS: concurrent recruiter override makes release stale")

# Prepare separate jobs for cross-job request-ID races and cancellation races.
roles = [("30000000-0000-4000-8000-000000000011","30000000-0000-4000-8000-000000000021"),
         ("30000000-0000-4000-8000-000000000012","30000000-0000-4000-8000-000000000022"),
         ("30000000-0000-4000-8000-000000000013","30000000-0000-4000-8000-000000000023")]
for j, a in roles:
    run(f"INSERT INTO public.talent_roles(id,client_id,owner_id,status) VALUES('{j}','{client}','00000000-0000-4000-8000-000000000002','Active'); INSERT INTO public.talent_applications(id,job_id,screening_revision) VALUES('{a}','{j}',1);")
    one = json.dumps([{"kind":"apply","id":a,"note":"fictional"}], separators=(",", ":"))
    run(owner(f"SELECT public.save_shortlist_draft('{client}','{j}',0,'fictional','{one}'::jsonb);"))
request = "30000000-0000-4000-8000-000000000030"
first = start("shortlist_cross_1", owner(f"SELECT public.release_shortlist('{client}','{roles[0][0]}',1,'{request}');"))
second = start("shortlist_cross_2", owner(f"SELECT public.release_shortlist('{client}','{roles[1][0]}',1,'{request}');"))
results = [finish(first),finish(second)]
assert sum(x[0] == 0 for x in results) == 1, results
assert_conflict(next(x for x in results if x[0] != 0))
assert run(f"SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id='{request}';") == "1"
print("PASS: one request ID cannot release different jobs")

# Queue cancellation first behind the request-ID lock, then queue the delayed
# original release. Cancellation commits a durable fence before release wakes.
request = "30000000-0000-4000-8000-000000000031"
j = roles[2][0]
holder = start("shortlist_id_holder", f"BEGIN; SELECT pg_advisory_xact_lock(hashtextextended('{request}',84194502)); SELECT pg_sleep(7); COMMIT;")
wait_for("shortlist_id_holder", "wait_event='PgSleep'")
cancel = start("shortlist_cancel_waiter", owner(f"SELECT public.reconcile_shortlist_release('{client}','{j}',1,'{request}');"))
wait_for("shortlist_cancel_waiter", "wait_event_type='Lock'")
late = start("shortlist_late_release", owner(f"SELECT public.release_shortlist('{client}','{j}',1,'{request}');"))
wait_for("shortlist_late_release", "wait_event_type='Lock'")
assert finish(holder)[0] == 0
cancelled = finish(cancel)
assert cancelled[0] == 0 and json.loads(cancelled[1])["state"] == "cancelled", cancelled
assert_conflict(finish(late))
assert run(f"SELECT count(*) FROM talent_private.shortlist_releases WHERE request_id='{request}';") == "0"
assert run(f"SELECT count(*) FROM talent_private.shortlist_cancelled_requests WHERE request_id='{request}';") == "1"
print("PASS: reconciliation fences an earlier-delayed same-ID release")
