import json
from pathlib import Path
import subprocess

from harness import service


def test_local_roles(tmp_path):
    root = tmp_path / "src"
    home = tmp_path / "private"
    home.mkdir()
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=a@b", "commit",
                    "--allow-empty", "-qm", "empty"], cwd=root, check=True)
    examples = Path(__file__).resolve().parents[1] / "examples"
    spec = json.loads((examples/"job.json").read_text())
    service.submit(home, root, spec)
    for _ in spec["steps"]:
        result = service.serve(home, examples/"roles.json", once=True)
        assert result["status"] == "pass", result
    assert result["job_status"] == "pass"
