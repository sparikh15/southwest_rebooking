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

from config import load_settings

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
WINDOWS = os.name == "nt"


def start(cmd: list[str], cwd: Path, env: dict[str, str]) -> subprocess.Popen:
    """Each child gets its own process group so stop() can end it together with its children."""
    if WINDOWS:
        return subprocess.Popen(cmd, cwd=cwd, env=env, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(cmd, cwd=cwd, env=env, start_new_session=True)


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
    # PORT may be set only in .env; pass it on so the API and the Vite /api proxy agree.
    port = load_settings().port
    env = {**os.environ, "PORT": str(port)}
    procs = [start([sys.executable, str(ROOT / "server.py")], ROOT, env),
             start([npm, "run", "dev"], WEB, env)]
    print(f"API on http://localhost:{port}, page on http://localhost:5173. Ctrl+C stops both.")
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
