#!/usr/bin/env python3
"""Every test, side by side: the layout tests in each browser at once, and the rest in two halves.

    python tools/testall.py

One after the other they take over half an hour, nearly all of it waiting for browsers. A test that fails is
run once more on its own at the end, as a busy computer can be late for a test that watches the clock: one
that passes then is listed as "only passed alone", never hidden.
"""

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAYOUT = "tests/test_layout.py"


def halves() -> list[list[str]]:
    files = sorted((f for f in (ROOT / "tests").glob("test_*.py") if f.name != Path(LAYOUT).name), key=lambda f: -f.stat().st_size)
    return [[f"tests/{f.name}" for f in files[i::2]] for i in range(2)]


def main() -> int:
    env = {**os.environ, "CODETTA_LAYOUT_TESTS": "1", "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}"}
    pytest = [sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=short", "-p", "no:cacheprovider"]
    jobs = {b: [LAYOUT, "-k", b] for b in ("chromium", "webkit", "firefox")}
    jobs |= {f"rest {i}": files for i, files in enumerate(halves(), 1)}
    start, logs, running, failed, bad = time.monotonic(), Path(tempfile.mkdtemp(prefix="codetta-tests-")), {}, [], False
    for name, args in jobs.items():
        out = open(logs / f"{name.replace(' ', '-')}.log", "w+")  # noqa: SIM115 - closed below
        running[name] = (subprocess.Popen([*pytest, *args], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT), out)
    while running:
        for name, (proc, out) in list(running.items()):
            if proc.poll() is None:
                continue
            del running[name]
            out.seek(0)
            text = out.read()
            out.close()
            found = re.findall(r"^(?:FAILED|ERROR) (tests/\S+?::\S+)", text, re.M)
            failed += found
            bad = bad or (proc.returncode != 0 and not found)  # it broke before it could name a test
            print(f"{name:10} {time.monotonic() - start:5.0f} s  {text.strip().splitlines()[-1] if text.strip() else 'said nothing'}", flush=True)
        time.sleep(0.5)
    still = []
    for test in dict.fromkeys(failed):
        again = subprocess.run([*pytest, test], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
        if again.returncode:
            still.append(test)
            print(again.stdout[-3000:])
        else:
            print(f"only passed alone: {test}")
    print(f"{'FAILED: ' + ', '.join(still) if still else 'BROKE: see the logs' if bad else 'All passed'} in {(time.monotonic() - start) / 60:.1f} min. Logs: {logs}")
    return 1 if still or bad else 0


if __name__ == "__main__":
    sys.exit(main())
