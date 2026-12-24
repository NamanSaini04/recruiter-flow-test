"""Standalone fictional manager checks in a newly created network-disabled container.

This is an optional test, not the local verification runner. It requires a
cached postgres:16 image and the managed local Docker socket. No Supabase
project, remote Docker endpoint or real candidate data is used.
"""
from pathlib import Path
import os
import subprocess
import sys
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
env = {key: value for key, value in os.environ.items() if key not in (
    'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH')}
docker = ['docker', '--host=unix:///var/run/docker.sock']
name = 'codex-manager-workspace-' + uuid4().hex[:12]


def run(args, **kwargs):
    return subprocess.run(args, env=env, check=True, **kwargs)


setup = (ROOT / 'scripts/sql/apply_assessment_generation_test_setup.sql').read_text()
setup = '\n'.join(line for line in setup.splitlines()
                  if 'CREATE TABLE talent_private.assessment_generation_quota' not in line
                  and 'REVOKE ALL ON talent_private.assessment_generation_quota' not in line)
hunt = (ROOT / 'scripts/sql/hunt_assessment_test_setup.sql').read_text().replace('candidate_review_test', 'assessment_generation_test')
extra = """
CREATE TABLE talent_private.bulk_assessment_dev_gate(singleton boolean PRIMARY KEY,provenance_ready boolean NOT NULL DEFAULT false);
INSERT INTO talent_private.bulk_assessment_dev_gate(singleton) VALUES(true);
ALTER TABLE public.talent_applications ADD COLUMN candidate_name text NOT NULL DEFAULT 'Fictional Candidate';
"""
migrations = ROOT / 'supabase/migrations'
before = ['20261222000300_add_application_assessments.sql', '20261222000200_get_application_assessment_context.sql',
          '20261222000500_save_application_assessment.sql', '20261223000100_candidate_review.sql', '20261223000200_hunt_candidates.sql']
after = ['20261223000300_hunt_assessments.sql', '20261223000400_recruiter_apply_assessments.sql',
         '20261224000100_shortlist_management.sql', '20261224000300_shortlist_assessment_provenance.sql',
         '20261224000400_psychometric_assessments.sql', '20261224000500_interview_management.sql',
         '20261224000600_shortlist_capture.sql']
read = lambda paths: '\n'.join((migrations / path).read_text() for path in paths)
framework = (migrations / '20261218000700_add_competency_framework.sql').read_text().split('\n\nALTER TABLE')[0]
schema = '\n'.join([setup, extra, read(before), hunt, 'DROP FUNCTION public.valid_competency_framework(jsonb);', framework, read(after)])
schema += '\nCREATE TABLE auth.users(id uuid PRIMARY KEY,email_confirmed_at timestamptz,deleted_at timestamptz,banned_until timestamptz);\n' + (migrations / '20261224000700_manager_workspace.sql').read_text()
checks = (ROOT / 'backend/tests/manager_workspace_checks.sql').read_text()
started = False
try:
    run(docker + ['run', '-d', '--rm', '--pull=never', '--name', name, '--network', 'none',
                  '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:16'], stdout=subprocess.DEVNULL)
    started = True
    mode = subprocess.check_output(docker + ['inspect', '--format', '{{.HostConfig.NetworkMode}}', name], env=env, text=True).strip()
    if mode != 'none': raise RuntimeError('Test container must not have network access.')
    for attempt in range(60):
        ready = subprocess.run(docker + ['exec', name, 'pg_isready', '-U', 'postgres'], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ready.returncode == 0:
            created = subprocess.run(docker + ['exec', name, 'createdb', '-U', 'postgres', 'assessment_generation_test'], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if created.returncode == 0: break
        time.sleep(.5)
    else:
        raise RuntimeError('Disposable PostgreSQL did not become ready.')
    psql = docker + ['exec', '-i', name, 'psql', '-X', '-q', '-U', 'postgres', '-d', 'assessment_generation_test', '-v', 'ON_ERROR_STOP=1']
    run(psql, input=schema, text=True)
    run(psql, input=checks, text=True)
    run([sys.executable, str(ROOT / 'backend/tests/manager_workspace_concurrency.py'), name])
    run([sys.executable, str(ROOT / 'backend/tests/manager_workspace_backend_contract.py'), name])
    print('PASS: fictional manager authorization, invitations, feedback, snapshots, and races')
finally:
    if started:
        subprocess.run(docker + ['rm', '-f', name], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
