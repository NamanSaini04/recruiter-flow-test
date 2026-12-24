"""Synthetic PostgreSQL concurrency checks. Requires prior bulk SQL fixtures.

Run only against a uniquely named, network-disabled disposable container:
  python3 scripts/bulk_assessment_concurrency_test.py codex-bulk-<name>
"""
import concurrent.futures
import json
import os
import subprocess
import sys
import time

if len(sys.argv) != 2 or not sys.argv[1].startswith("codex-bulk-"):
    raise SystemExit("A uniquely named codex-bulk-* disposable container is required")
container = sys.argv[1]
env = os.environ.copy()
for name in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
    env.pop(name, None)
docker = ["docker", "--host=unix:///var/run/docker.sock"]
network = subprocess.check_output(docker + ["inspect", "--format", "{{.HostConfig.NetworkMode}}", container], env=env, text=True).strip()
if network != "none":
    raise SystemExit("Container must be network-disabled")
base = docker + ["exec", container, "psql", "-X", "-qAt", "-U", "postgres", "-d", "bulk_assessment_test", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=verbose", "-c"]
client = "00000000-0000-4000-8000-000000000004"
job = "00000000-0000-4000-8000-000000000003"
actor = "00000000-0000-4000-8000-000000000002"
session = "00000000-0000-4000-8000-000000000001"
auth = f"SET test.actor='{actor}'; SET test.session='{session}'; SET ROLE authenticated; "

def run(sql, *, allowed=False):
    result = subprocess.run(base + [sql], env=env, text=True, capture_output=True, timeout=20)
    if not allowed and result.returncode:
        raise RuntimeError("Synthetic SQL failed: " + result.stderr.strip())
    return result

def lock_session(body, key):
    proc = subprocess.Popen(base + [f"BEGIN; {body}; SELECT pg_advisory_lock(785,{key}); SELECT pg_sleep(4); COMMIT;"],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        result = run(f"SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND classid=785 AND objid={key} AND granted)")
        if result.stdout.strip() == "t":
            return proc
        if proc.poll() is not None:
            raise RuntimeError("Lock-holder exited: " + proc.stderr.read())
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("Synthetic lock-holder did not start")

def finish(proc):
    _, error = proc.communicate(timeout=10)
    if proc.returncode:
        raise RuntimeError("Lock-holder failed: " + error)

def selection(candidate):
    return json.dumps([{"kind": "hunt", "candidate_id": candidate}], separators=(",", ":"))

def create(batch, candidate):
    items = selection(candidate)
    return auth + f"SELECT public.create_bulk_assessment('{client}','{job}','{batch}','{items}'::jsonb);"

# Existing recruiter update holds a candidate lock; enqueue must fail fast and
# atomically rather than deadlock behind an opposing job/candidate lock order.
candidate = "00000000-0000-4000-8000-000000000103"
held = lock_session(f"UPDATE public.talent_hunt_candidates SET source_title=source_title WHERE id='{candidate}'", 1)
result = run(create("40000000-0000-4000-8000-000000000001", candidate), allowed=True)
if result.returncode == 0 or "PT409" not in result.stderr:
    raise RuntimeError("Candidate lock did not produce a retryable conflict")
finish(held)

# A delayed create and reconciliation serialize on their shared request ID;
# the latter must observe the committed job, never a false absent tombstone.
batch = "40000000-0000-4000-8000-000000000002"
candidate = "00000000-0000-4000-8000-000000000104"
held = lock_session(create(batch, candidate), 2)
result = run(auth + f"SELECT public.reconcile_bulk_assessment('{client}','{job}','{batch}');")
finish(held)
if json.loads(result.stdout.strip())["state"] != "pending":
    raise RuntimeError("Reconciliation failed to observe concurrent create")
run(auth + f"SELECT public.cancel_bulk_assessment('{client}','{job}','{batch}');")

# Two independent workers claim distinct work; the database enforces the
# two-item global cap even when claims occur at the same time.
batch = "40000000-0000-4000-8000-000000000003"
items = json.dumps([{"kind":"hunt","candidate_id":f"00000000-0000-4000-8000-{i:012d}"} for i in (105, 106, 107)], separators=(",", ":"))
run(auth + f"SELECT public.create_bulk_assessment('{client}','{job}','{batch}','{items}'::jsonb);")
def claim(worker):
    result = run(f"SET ROLE service_role; SELECT public.claim_bulk_assessment('{worker}');")
    return json.loads(result.stdout.strip())
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    claimed = list(pool.map(claim, ["50000000-0000-4000-8000-000000000001", "50000000-0000-4000-8000-000000000002"]))
if not all(claimed) or claimed[0]["item_id"] == claimed[1]["item_id"]:
    raise RuntimeError("Concurrent claims were not distinct")
third = run("SET ROLE service_role; SELECT public.claim_bulk_assessment('50000000-0000-4000-8000-000000000003');")
if third.stdout.strip():
    raise RuntimeError("Concurrent claims exceeded cap")

# Cancellation takes the item lock first; a competing dispatch must not cross
# the fence after cancellation has committed.
a = claimed[0]
held = lock_session(auth + f"SELECT public.cancel_bulk_assessment('{client}','{job}','{batch}')", 3)
result = run("SET ROLE service_role; " + f"SELECT public.dispatch_bulk_assessment('{a['item_id']}','{a['claim_token']}');", allowed=True)
finish(held)
if result.returncode == 0 or "PT409" not in result.stderr:
    raise RuntimeError("Dispatch succeeded after cancellation")
# Overlapping selections in opposite orders must return a conflict without a
# candidate-index deadlock or partially created second batch.
first_batch = "40000000-0000-4000-8000-000000000004"
second_batch = "40000000-0000-4000-8000-000000000005"
items = [{"kind":"hunt","candidate_id":f"00000000-0000-4000-8000-{i:012d}"} for i in (108, 109)]
forward = json.dumps(items, separators=(",", ":"))
backward = json.dumps(list(reversed(items)), separators=(",", ":"))
held = lock_session(auth + f"SELECT public.create_bulk_assessment('{client}','{job}','{first_batch}','{forward}'::jsonb)", 4)
result = run(auth + f"SELECT public.create_bulk_assessment('{client}','{job}','{second_batch}','{backward}'::jsonb)", allowed=True)
if result.returncode == 0 or "PT409" not in result.stderr:
    raise RuntimeError("Reverse-order overlap did not yield a conflict")
finish(held)
run(auth + f"SELECT public.cancel_bulk_assessment('{client}','{job}','{first_batch}');")
print("PASS: candidate lock conflict, concurrent create/reconcile, shared claims, cancellation/dispatch and reversed selections")
