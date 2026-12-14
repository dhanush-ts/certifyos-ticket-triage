"""Run the real triage CLI once and record each stdout line with its timestamp.

    python docs/tools/capture_demo.py        # calls the paid LLM; writes docs/tools/demo_capture.json
make_demo.py renders that JSON, so the GIF can be rebuilt without re-running the LLM.
Output goes to a scratch dir so outputs/results.* is never touched.
"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CAP = Path(__file__).parent / "demo_capture.json"


def capture_free():
    """Free, offline: pytest tail + eval.py output (eval report is redirected to a temp dir). Merged into the capture."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    run = lambda *a: subprocess.run([sys.executable, *a], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    pt = run("-m", "pytest", "-q").stdout.splitlines()
    ev = run("eval.py", "--out", str(Path(tempfile.mkdtemp(prefix="demo_eval_")) / "eval_report.md")).stdout.splitlines()
    cap = json.loads(CAP.read_text(encoding="utf-8"))
    cap["pytest"] = [l for l in pt if l.strip()]
    cap["eval_head"] = ev[:30]
    CAP.write_text(json.dumps(cap, indent=1), encoding="utf-8")
    print("pytest:", cap["pytest"][-1])


if "--free" in sys.argv:
    capture_free()
    sys.exit()
IDS = "T-1005,T-1001,T-1036,T-1017,T-1031"
out_dir = Path(tempfile.mkdtemp(prefix="demo_"))
cmd = [sys.executable, "run.py", "--input", "data/tickets.json", "--ids", IDS, "--output", str(out_dir / "results.json")]
env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
t0 = time.time()
p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
lines = []
for raw in p.stdout:
    text = raw.rstrip("\n").replace(str(out_dir), "outputs")  # keep local paths out of the capture
    lines.append({"t": round(time.time() - t0, 2), "text": text})
p.wait()

blob = json.dumps(lines)
secrets = [v for k, v in os.environ.items() if re.search(r"KEY|TOKEN|SECRET", k) and len(v) > 8]
env_file = ROOT / ".env"
if env_file.exists():
    for ln in env_file.read_text(encoding="utf-8").splitlines():
        if "=" in ln and not ln.startswith("#"):
            v = ln.split("=", 1)[1].strip().strip("\"'")
            if len(v) > 8: secrets.append(v)
assert not any(s in blob for s in secrets), "secret found in capture"
display_cmd = "python run.py --input data/tickets.json --ids " + IDS
(Path(__file__).parent / "demo_capture.json").write_text(
    json.dumps({"command": display_cmd, "exit_code": p.returncode, "lines": lines}, indent=1), encoding="utf-8")
print("exit", p.returncode, "lines", len(lines), "scratch", out_dir)
