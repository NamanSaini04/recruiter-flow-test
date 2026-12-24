"""The source-provisioning utility must not disclose content into the repo."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "provision_psychometric_source.py"


def test_provision_rejects_repository_destination_before_reading_document():
    result = subprocess.run([sys.executable, str(SCRIPT), "/does-not-exist.docx", str(ROOT / "untracked-private-source.json")], capture_output=True, text=True)
    assert result.returncode != 0
    assert "must not be written inside the public repository" in result.stderr
    assert not (ROOT / "untracked-private-source.json").exists()


def test_provision_rejects_nonprivate_output_directory(tmp_path):
    tmp_path.chmod(0o755)
    target = tmp_path / "private.json"
    result = subprocess.run([sys.executable, str(SCRIPT), "/does-not-exist.docx", str(target)], capture_output=True, text=True)
    assert result.returncode != 0
    assert "private (mode 0700)" in result.stderr
    assert not target.exists()
