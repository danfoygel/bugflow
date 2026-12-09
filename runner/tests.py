"""Runs runner/'s Python tests, a process per test_*.py, all at once: python3 runner/tests.py.

The same tests as `python3 -m unittest discover runner`, run the same way, but in about the time of the slowest file
rather than of every file one after another. A line per file as it ends; a failing file's output in full. Exits 1 when
any failed."""
import glob
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))


def run(name):
    """One file's tests, as discover runs them: (name, passed, output, seconds)."""
    start = time.monotonic()
    proc = subprocess.run([sys.executable, "-m", "unittest", "discover", HERE, "-p", name],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return name, proc.returncode == 0, proc.stdout, time.monotonic() - start


def main():
    names = sorted(os.path.basename(path) for path in glob.glob(os.path.join(HERE, "test_*.py")))
    failed = []
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        for done in as_completed([pool.submit(run, name) for name in names]):
            name, passed, output, seconds = done.result()
            ran = re.findall(r"^Ran (\d+) tests?", output, re.M)
            print(f"{name}: {'ok' if passed else 'FAILED'}, {ran[-1] if ran else '?'} tests in {seconds:.1f}s",
                  flush=True)
            if not passed:
                failed.append((name, output))
    for name, output in failed:
        print(f"\n===== {name}\n{output.rstrip()}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
