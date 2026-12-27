"""Check queue job timeouts, completed-job handling, and Windows tree cleanup."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
QUEUE = ROOT / "tools" / "render_queue.py"


def run(*args):
    return subprocess.run([sys.executable, str(QUEUE), *map(str, args)],
                          cwd=ROOT, capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory(prefix="render-queue-timeout-") as temp:
        root = Path(temp)
        success_scene = root / "success.py"
        success_scene.write_text("\n".join((
            "import json, pathlib, sys",
            "output = pathlib.Path(sys.argv[1])",
            "output.write_bytes(b'PF\\n1 1\\n-1.0\\n' + bytes(12))",
            "pathlib.Path(str(output) + '.json').write_text(json.dumps({'width': 1, 'height': 1}))",
            "print('completed fake render', flush=True)",
            "")), encoding="utf-8")
        child_scene = root / "child.py"
        child_scene.write_text("\n".join((
            "import pathlib, sys, time",
            "time.sleep(1.5)",
            "pathlib.Path(sys.argv[1]).write_text('child survived timeout')",
            "")), encoding="utf-8")
        marker = root / "child-marker.txt"
        timeout_scene = root / "timeout.py"
        timeout_scene.write_text("\n".join((
            "import pathlib, subprocess, sys, time",
            "output = pathlib.Path(sys.argv[1])",
            "output.write_bytes(b'partial renderer output')",
            f"subprocess.Popen([sys.executable, {str(child_scene)!r}, {str(marker)!r}])",
            "print('started fake render and child', flush=True)",
            "time.sleep(30)",
            "")), encoding="utf-8")

        manifest = root / "jobs.json"
        report = root / "report.json"
        manifest.write_text(json.dumps({"version": 1, "jobs": [
            {"id": "success", "backend": "cpu", "scene": str(success_scene),
             "output": str(root / "success.pfm"), "spp": 1, "seed": 1, "depth": 1},
            {"id": "timeout", "backend": "dxr", "scene": str(timeout_scene),
             "output": str(root / "partial.pfm"), "spp": 1, "seed": 2, "depth": 1,
             "timeout_seconds": 0.5},
            {"id": "success-after-timeout", "backend": "cpu", "scene": str(success_scene),
             "output": str(root / "success-after-timeout.pfm"), "spp": 1, "seed": 3, "depth": 1},
        ]}), encoding="utf-8")
        result = run(manifest, "--report", report, "--cpu-exe", sys.executable,
                     "--dxr-exe", sys.executable)
        assert result.returncode == 1, (result.stdout, result.stderr)
        data = json.loads(report.read_text(encoding="utf-8"))
        assert data["status"] == "failed"
        assert data["jobs"][0]["status"] == "completed"
        assert data["jobs"][0]["timeout_seconds"] is None
        timed_out = data["jobs"][1]
        assert timed_out["status"] == "timed_out", timed_out
        assert timed_out["timeout_seconds"] == 0.5
        assert "started fake render and child" in timed_out["stdout_tail"]
        assert data["jobs"][2]["status"] == "completed", data["jobs"][2]
        assert (root / "partial.pfm").read_bytes() == b"partial renderer output"

        time.sleep(1.8)
        assert not marker.exists(), "child process survived the queue timeout"
        resume = run(manifest, "--report", report, "--resume", "--cpu-exe", sys.executable,
                     "--dxr-exe", sys.executable)
        assert resume.returncode == 2 and "partial or unverified output" in resume.stderr
        assert json.loads(report.read_text(encoding="utf-8"))["jobs"][0]["status"] == "completed"

        invalid_manifest = root / "invalid.json"
        invalid_manifest.write_text(json.dumps({"version": 1, "jobs": [{
            "id": "invalid", "backend": "cpu", "scene": str(success_scene),
            "output": str(root / "invalid.pfm"), "spp": 1, "seed": 1, "depth": 1,
            "timeout_seconds": 0,
        }]}), encoding="utf-8")
        invalid = run(invalid_manifest, "--report", root / "invalid-report.json",
                      "--cpu-exe", sys.executable, "--dxr-exe", sys.executable, "--dry-run")
        assert invalid.returncode == 2 and "positive finite number" in invalid.stderr
    print("render_queue timeout CLI passed: success, timeout tree cleanup, and partial-output resume protection")


if __name__ == "__main__":
    main()
