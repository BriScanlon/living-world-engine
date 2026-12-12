"""What the installers' services run (#144): ``python -m helper.launch [helper options]``.

It runs the helper (``python -m helper``) as a child, from the install folder with the code on its path, so the code
folder can be swapped while nothing has it open. When the engine's code differs, the helper finishes its jobs and
exits with ``UPDATE`` (75); this then fetches the engine's package into ``app.new``, installs the packages again if
``requirements-helper.txt`` changed, swaps ``app.new`` in for ``app`` (the old one is kept until that worked) and
starts the helper again. A failure keeps the old code and is written to ``update-error.json``, which the helper
reports to the Machines page (and waits ``RETRY_S`` before trying again). Any other exit ends this with the child's
code, and the service restarts it as before.

Only the standard library: it must run whatever the packages' state.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

if __package__ in (None, ""):  # run by its path (the Windows task): the code folder holds the helper package
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

UPDATE = 75
RETRY_S = 3600


def layout() -> tuple[Path, Path] | None:
    """(install folder, code folder) if this runs from an installer's layout (``<prefix>/app/helper/launch.py``
    beside ``<prefix>/venv``), else None: a checkout is never updated in place."""
    app = Path(__file__).resolve().parent.parent
    prefix = app.parent
    if app.name == "app" and (prefix / "venv").is_dir():
        return prefix, app
    return None


def config_file() -> Path:
    if os.environ.get("LWE_HELPER_CONFIG"):
        return Path(os.environ["LWE_HELPER_CONFIG"])
    if os.name == "nt":
        return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "LivingWorldHelper" / "helper.json"
    return Path.home() / ".config" / "lwe-helper" / "helper.json"


def say(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "launch", msg, flush=True)


def update(prefix: Path, app: Path) -> str:
    """Swap in the engine's code; returns its version (from the download), raises on failure."""
    cfg = json.loads(config_file().read_text(encoding="utf-8"))
    engine = cfg["engine"].rstrip("/")
    new, old = prefix / "app.new", prefix / "app.old"
    for d in (new, old):
        if d.exists():
            shutil.rmtree(d)
    with urllib.request.urlopen(f"{engine}/api/agents/package.tar.gz", timeout=120) as r:
        version = r.headers.get("X-LWE-Code-Version", "?")
        tgz = prefix / "package.tar.gz"
        tgz.write_bytes(r.read())
    try:
        with tarfile.open(tgz) as tf:
            tf.extractall(new, filter="data")
    finally:
        tgz.unlink(missing_ok=True)
    wanted = ["requirements-helper.txt"]
    if cfg.get("battlemap_blender"):  # set up to run a battle-map worker (#159): its packages too
        wanted.append("battlemap/requirements.txt")
    for name in wanted:
        req_old, req_new = app / name, new / name
        if req_new.exists() and (not req_old.exists() or req_old.read_bytes() != req_new.read_bytes()):
            say("installing packages")
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r",
                            str(req_new)], check=True, timeout=1800)
    app.rename(old)
    try:
        new.rename(app)
    except OSError:
        old.rename(app)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return version


def main() -> int:
    where = layout()
    args = sys.argv[1:]
    if where is None:  # not an installed helper: just the helper, never updated
        from helper.run import main as run
        run(args)
        return 0
    prefix, app = where
    os.chdir(prefix)  # nothing keeps the code folder open
    err_file = prefix / "update-error.json"
    while True:
        env = {**os.environ, "PYTHONPATH": str(app), "LWE_HELPER_LAUNCHER": "1",
               "LWE_HELPER_UPDATE_ERROR": str(err_file)}
        code = subprocess.call([sys.executable, "-m", "helper", *args], cwd=prefix, env=env)
        if code != UPDATE:
            return code
        say("updating to the engine's code")
        try:
            version = update(prefix, app)
            err_file.unlink(missing_ok=True)
            say(f"updated to {version}")
        except Exception as e:  # noqa: BLE001 - keep the old code, say why, and carry on
            err_file.write_text(json.dumps({"error": f"{type(e).__name__}: {e}"[:500], "at": time.time()}),
                                encoding="utf-8")
            say(f"update failed, keeping the old code: {e}")


if __name__ == "__main__":
    sys.exit(main())
