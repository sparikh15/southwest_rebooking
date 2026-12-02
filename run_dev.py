"""Start the Python API (port 8000) and the Vite dev server (port 5173) together; Ctrl+C stops both.

Works on Windows, macOS and Linux. Run `npm install` in web/ once first.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
WINDOWS = os.name == "nt"


def start(cmd: list[str], cwd: Path) -> subprocess.Popen:
    if WINDOWS:
        return subprocess.Popen(cmd, cwd=cwd, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(cmd, cwd=cwd, start_new_session=True)


def stop(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if WINDOWS:  # npm runs through a .cmd shim; kill the whole tree
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=5)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def main() -> int:
    # Ctrl+C arrives as SIGINT; also stop cleanly on SIGTERM (and SIGBREAK on Windows).
    signal.signal(signal.SIGINT, _interrupt)
    signal.signal(signal.SIGTERM, _interrupt)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _interrupt)
    npm = shutil.which("npm")
    if not npm:
        print("npm was not found on PATH. Install Node.js, then run `npm install` in web/.")
        return 1
    if not (WEB / "node_modules").is_dir():
        print("web/node_modules is missing. Run `npm install` in web/ first.")
        return 1
    procs = [start([sys.executable, str(ROOT / "server.py")], ROOT),
             start([npm, "run", "dev"], WEB)]
    print("API on http://localhost:8000, page on http://localhost:5173. Ctrl+C stops both.")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
        print("One process exited; stopping the other.")
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        for p in procs:
            stop(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
