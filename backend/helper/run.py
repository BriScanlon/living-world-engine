"""The helper's loop: join once, then lease jobs, build them, send them back (see ``helper/__init__.py``)."""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import platform
import shutil
import socket
import sys
import tarfile
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

import httpx

log = logging.getLogger("helper")

KEY_HEADER = "X-LWE-Agent-Key"
CODE_HEADER = "X-LWE-Code-Version"  # the engine's code, on every lease answer (#144)
UPDATE_EXIT = 75  # helper.launch: "fetch the engine's code and start me again"
UPDATE_RETRY_S = 3600.0  # after a failed update, wait this long before trying again
IDLE_S = 15.0  # nothing to do: ask again after this long
RENEW_S = 30.0  # a job in hand is reported on this often (the engine gives it away after agents.LEASE_S)


def config_path() -> Path:
    if os.environ.get("LWE_HELPER_CONFIG"):  # set by the installers' services
        return Path(os.environ["LWE_HELPER_CONFIG"])
    if os.name == "nt":
        base = Path(os.environ.get("PROGRAMDATA") or Path.home())
        return base / "LivingWorldHelper" / "helper.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lwe-helper" / "helper.json"


def work_dir() -> Path:
    return config_path().parent / "work"


_code: str | None = None


def versions() -> dict[str, Any]:
    """What this helper runs: the job formats it can make, and a fingerprint of its code (the engine's, if it was
    installed from the engine's package)."""
    global _code
    from atlas import blockgen, blocks
    from helper.package import backend_root, code_version
    if _code is None:
        _code = code_version(backend_root())
    v = {"block": blockgen.BLOCK_VERSION, "frame": blocks.FRAME_VERSION, "code": _code,
         "python": platform.python_version(), "updates": launched()}
    if (err := update_error()) is not None:
        v["update_error"] = err.get("error")
    return v


def launched() -> bool:
    """Run by helper.launch, from an installer's layout: this helper may update itself."""
    return os.environ.get("LWE_HELPER_LAUNCHER") == "1"


def update_error() -> dict[str, Any] | None:
    """The last update's failure (helper.launch writes it), if any."""
    p = os.environ.get("LWE_HELPER_UPDATE_ERROR")
    try:
        return json.loads(Path(p).read_text(encoding="utf-8")) if p else None
    except (OSError, ValueError):
        return None


SHARE = {"ollama": True, "comfyui": True, "battlemap": True}  # --no-ollama, --no-comfyui, --no-battlemap
COMFY_FOLDERS = ("checkpoints", "loras", "vae", "controlnet", "diffusion_models", "unet", "text_encoders", "clip")
SERVICE_S = 60.0  # how often the local services are looked at again
MISSING_S = 10.0  # ... a battle-map worker that wasn't there
_services: dict[str, tuple[float, Any]] = {}


def lan_ip(engine: str) -> str:
    """This machine's address on the way to the engine (what the engine can reach it at)."""
    from urllib.parse import urlsplit
    u = urlsplit(engine)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
        sk.connect((u.hostname or "127.0.0.1", u.port or 80))  # UDP: nothing is sent
        return sk.getsockname()[0]


def ollama_port() -> int:
    host = os.environ.get("OLLAMA_HOST", "")
    tail = host.rsplit(":", 1)[-1] if ":" in host.split("//")[-1] else ""
    return int(tail) if tail.isdigit() else 11434


def ollama(engine: str) -> dict[str, Any] | None:
    """A local Ollama to share (#142): its address as the engine should call it, and its models. The engine checks
    it can reach it: Ollama must listen on the network (OLLAMA_HOST=0.0.0.0)."""
    if not SHARE["ollama"] or not engine:
        return None
    hit = _services.get("ollama")
    if hit and time.time() - hit[0] < SERVICE_S:
        return hit[1]
    port, found = ollama_port(), None
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/api/tags", timeout=2.0)
        if r.status_code == 200:
            found = {"url": f"http://{lan_ip(engine)}:{port}/v1",
                     "models": sorted(m["name"] for m in r.json().get("models", []) if m.get("name"))}
    except (httpx.HTTPError, OSError, ValueError):
        found = None
    _services["ollama"] = (time.time(), found)
    return found


def comfyui(engine: str) -> dict[str, Any] | None:
    """A local ComfyUI to share (#143): its address as the engine should call it, its GPU, and its model files by
    folder (so jobs go only where their models are). It must listen on the network (--listen)."""
    if not SHARE["comfyui"] or not engine:
        return None
    hit = _services.get("comfyui")
    if hit and time.time() - hit[0] < SERVICE_S:
        return hit[1]
    port = int(os.environ.get("COMFYUI_PORT") or 8188)
    local, found = f"http://127.0.0.1:{port}", None
    try:
        r = httpx.get(f"{local}/system_stats", timeout=2.0)
        if r.status_code == 200:
            dev = (r.json().get("devices") or [{}])[0]
            models: dict[str, list[str]] | None = {}
            for folder in COMFY_FOLDERS:
                m = httpx.get(f"{local}/models/{folder}", timeout=5.0)
                if m.status_code == 404 and folder == COMFY_FOLDERS[0]:
                    models = None  # an older ComfyUI: can't say, so it's offered every job
                    break
                if m.status_code == 200 and isinstance(m.json(), list):
                    models[folder] = [str(x) for x in m.json()][:2000]
            found = {"url": f"http://{lan_ip(engine)}:{port}", "gpu": str(dev.get("name") or "")[:120],
                     "vram_gb": round((dev.get("vram_total") or 0) / 2**30, 1), "models": models}
    except (httpx.HTTPError, OSError, ValueError):
        found = None
    _services["comfyui"] = (time.time(), found)
    return found


def _settings() -> dict[str, Any]:
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def battlemap_key() -> str:
    """The local battle-map worker's key: BATTLEMAP_KEY, else the file BATTLEMAP_KEY_FILE names, else the helper's
    settings (``battlemap_key``, written by the installers' battle-map option)."""
    if os.environ.get("BATTLEMAP_KEY"):
        return os.environ["BATTLEMAP_KEY"].strip()
    if os.environ.get("BATTLEMAP_KEY_FILE"):
        try:
            return Path(os.environ["BATTLEMAP_KEY_FILE"]).read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return str(_settings().get("battlemap_key") or "")


def battlemap_port() -> int:
    """BATTLEMAP_PORT, else the helper's settings (``battlemap_port``), else the worker's usual 8095."""
    p = os.environ.get("BATTLEMAP_PORT") or _settings().get("battlemap_port")
    return int(p) if str(p or "").isdigit() else 8095


def battlemap(engine: str) -> dict[str, Any] | None:
    """A local battle-map worker to join the farm (#158): its address as the VTT should call it, its key (the VTT
    sends it with each job; the engine keeps it from the page), lanes and whether it can render (Blender, assets)."""
    if not SHARE["battlemap"] or not engine:
        return None
    hit = _services.get("battlemap")
    # looked at again sooner while missing (the worker the helper starts takes a few seconds to answer) or still
    # asking Blender which device it has
    settled = bool(hit and hit[1] and hit[1].get("gpu") is not None)
    if hit and time.time() - hit[0] < (SERVICE_S if settled else MISSING_S):
        return hit[1]
    port, found = battlemap_port(), None
    try:
        r = httpx.get(f"http://127.0.0.1:{port}/health", timeout=3.0)
        if r.status_code == 200:
            h = r.json()
            # a worker without a card takes the best part of an hour a map: reported, but not for the farm unless the
            # machine's settings say so ("battlemap_cpu": true); while it is still asking Blender ("gpu": null), not
            # yet. A worker from before the question ("gpu" missing) joins as it did.
            gpu = h.get("gpu", True)
            farm = gpu is True or (gpu is False and bool(_settings().get("battlemap_cpu")))
            found = {"url": f"http://{lan_ip(engine)}:{port}", "key": battlemap_key(), "ok": bool(h.get("ok")),
                     "lanes": int(h.get("lanes") or 1), "blender": bool(h.get("blender")),
                     "assets": bool(h.get("assets")), "comfy": bool(h.get("comfy")),
                     "gpu": gpu, "device": h.get("device"), "farm": farm}
    except (httpx.HTTPError, OSError, ValueError, TypeError):
        found = None
    _services["battlemap"] = (time.time(), found)
    return found


def stop_tree(p: subprocess.Popen) -> None:
    """Stop a process and everything it started (the worker and its Blender)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, timeout=60)
    else:
        import signal
        for sig, wait in ((signal.SIGTERM, 20), (signal.SIGKILL, 5)):
            try:
                os.killpg(p.pid, sig)
            except (ProcessLookupError, PermissionError):
                break
            try:
                p.wait(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


class WorkerKeeper:
    """Runs this machine's battle-map worker (#159) when the installers set one up (``battlemap_blender`` in the
    helper's settings): ``python -m uvicorn battlemap.worker:app`` from the helper's own code, started again (after
    ``RESTART_S``) if it stops, and stopped with the helper, so it updates with it (#144)."""
    RESTART_S = 60.0
    CHECK_S = 10.0
    DRAIN_S = 3600.0  # the longest an update waits for the worker's battle maps to finish
    QUIET_S = 60.0  # out of the farm this long with nothing in hand: no job is still on its way

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.started = 0.0
        self.quit = threading.Event()
        self.thread: threading.Thread | None = None

    @staticmethod
    def code_root() -> Path:
        """The folder holding both the ``helper`` and ``battlemap`` packages (a checkout: the repo, beside backend)."""
        here = Path(__file__).resolve().parent.parent
        return here if (here / "battlemap").is_dir() else here.parent

    def wanted(self) -> bool:
        return bool(self.cfg.get("battlemap_blender")) and SHARE["battlemap"]             and (self.code_root() / "battlemap" / "worker.py").exists()

    def command(self) -> tuple[list[str], dict[str, str], Path]:
        work = Path(self.cfg.get("battlemap_work") or Path(tempfile.gettempdir()) / "lwe-battlemap")
        env = {**os.environ, "PYTHONPATH": str(self.code_root()), "BLENDER": str(self.cfg["battlemap_blender"]),
               "BATTLEMAP_ASSETS": str(self.cfg.get("battlemap_assets") or ""), "BATTLEMAP_WORK": str(work),
               "BATTLEMAP_KEY": battlemap_key()}
        if self.cfg.get("battlemap_comfy"):
            env["COMFY_URL"] = str(self.cfg["battlemap_comfy"])
        cmd = [sys.executable, "-m", "uvicorn", "battlemap.worker:app", "--host", "0.0.0.0",
               "--port", str(battlemap_port())]
        return cmd, env, work

    def start(self) -> None:
        cmd, env, work = self.command()
        work.mkdir(parents=True, exist_ok=True)
        out = open(work / "worker.log", "ab")  # noqa: SIM115 - the child keeps it
        # its own process group: stopping it stops the Blender it runs too (left alone, Blender carried on)
        extra: dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}             if os.name == "nt" else {"start_new_session": True}
        self.proc = subprocess.Popen(cmd, cwd=work, env=env, stdout=out, stderr=subprocess.STDOUT, **extra)
        out.close()
        self.started = time.monotonic()
        _services.pop("battlemap", None)  # report it as soon as it answers
        log.info("Started the battle-map worker on port %s (pid %s)", battlemap_port(), self.proc.pid)

    def check(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        if self.proc is not None:
            log.warning("The battle-map worker stopped (exit %s); starting it again in %ss",
                        self.proc.returncode, int(self.RESTART_S))
            self.proc = None
            self.started = time.monotonic()
            return
        if time.monotonic() - self.started >= self.RESTART_S or not self.started:
            self.start()

    def run(self) -> None:
        if not self.wanted():
            return

        def loop() -> None:
            while not self.quit.is_set():
                try:
                    self.check()
                except Exception:  # noqa: BLE001 - keep trying; the helper goes on either way
                    log.exception("Couldn't run the battle-map worker")
                    self.started = time.monotonic()
                self.quit.wait(self.CHECK_S)
        self.thread = threading.Thread(target=loop, name="battlemap-worker", daemon=True)
        self.thread.start()

    def active(self) -> int | None:
        """Battle maps the worker has in hand (waiting or being worked on); None if it doesn't answer."""
        try:
            r = httpx.get(f"http://127.0.0.1:{battlemap_port()}/health", timeout=5.0)
            return int(r.json().get("active", r.json().get("queued")) or 0) if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError, TypeError):
            return None

    def drain(self, say: Callable[[], None] = lambda: None) -> None:
        """Before an update: leave the farm (``say`` tells the engine, every ``CHECK_S``, that this machine is
        updating and has no worker to offer, so the table stops getting it), then wait until the worker has finished
        its battle maps, at most ``DRAIN_S``."""
        if self.proc is None or self.proc.poll() is not None:
            return
        SHARE["battlemap"] = False
        _services.pop("battlemap", None)
        log.info("Leaving the battle-map farm: waiting for the worker's battle maps before updating")
        start = quiet = time.monotonic()
        while time.monotonic() - start < self.DRAIN_S and self.proc is not None and self.proc.poll() is None:
            try:
                say()
            except Exception:  # noqa: BLE001 - the engine may be down; the wait goes on
                pass
            n = self.active()
            if n:
                quiet = time.monotonic()
            elif time.monotonic() - quiet >= self.QUIET_S:
                return
            time.sleep(self.CHECK_S)
        if time.monotonic() - start >= self.DRAIN_S:
            log.warning("The worker still had battle maps after %s min: updating anyway", int(self.DRAIN_S / 60))

    def stop(self) -> None:
        self.quit.set()
        p, self.proc = self.proc, None
        if p is not None:
            stop_tree(p)


def capabilities(workers: int, engine: str = "") -> dict[str, Any]:
    caps: dict[str, Any] = {"cpu": {"cores": os.cpu_count() or 1, "workers": workers, "os": platform.system(),
                                    "tippecanoe": bool(shutil.which("tippecanoe"))}}
    if (o := ollama(engine)) is not None:
        caps["ollama"] = o
    if (c := comfyui(engine)) is not None:
        caps["comfyui"] = c
    if (b := battlemap(engine)) is not None:
        caps["battlemap"] = b
    return caps


def join(client: httpx.Client, code: str, name: str, workers: int) -> dict[str, str]:
    r = client.post("/api/agents/join", json={"code": code, "name": name, "capabilities": capabilities(workers, str(client.base_url)),
                                              "version": versions()})
    if r.status_code != 200:
        raise SystemExit(f"Joining failed ({r.status_code}): {r.text}")
    return r.json()


def lower_priority() -> None:
    """Below the machine's own work: a helper shouldn't make its owner's PC sluggish."""
    try:
        if os.name == "nt":
            import ctypes
            BELOW_NORMAL = 0x00004000
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), BELOW_NORMAL)
        else:
            os.nice(10)
    except (AttributeError, OSError):
        pass


def build_block(frame_dir: str, slug: str, block_id: str) -> bytes:
    """In a worker process: one world block from the frame in ``frame_dir/outer``, as a tar of its files."""
    from atlas import blockgen, blocks
    folder = Path(frame_dir)
    fr = blocks.load(folder / "outer", lands=False)  # the engine's lands.json isn't sent: the frame is the word
    if fr is None:
        raise RuntimeError("the frame didn't load (a different frame version?)")
    blockgen.build_block(folder, slug, fr, block_id)
    out = blockgen.blocks_dir(folder) / block_id
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for p in sorted(out.iterdir()):
            tf.add(p, arcname=p.name)
    shutil.rmtree(out, ignore_errors=True)
    return buf.getvalue()


class Helper:
    """Leases jobs from the engine through ``client`` (an httpx client with the engine as its base URL) and builds up
    to ``workers`` at once in spawned processes (0 = here, one at a time: tests)."""

    def __init__(self, client: httpx.Client, key: str, workers: int, work: Path | None = None) -> None:
        self.client, self.key, self.workers = client, key, workers
        self.work = work or work_dir()
        self.stop = threading.Event()
        self.engine_code: str | None = None
        self.update = False  # set when it stops to update itself (#144)
        self._frames: dict[str, Path] = {}

    def _post(self, path: str, **kw) -> httpx.Response:
        return self.client.post(path, headers={KEY_HEADER: self.key}, **kw)

    def lease(self) -> dict[str, Any] | None:
        v = versions()
        r = self._post("/api/agents/lease", json={"kinds": ["world-block"], "block_version": v["block"],
                                                  "frame_version": v["frame"],
                                                  "capabilities": capabilities(self.workers, str(self.client.base_url)),
                                                  "version": v})
        self.engine_code = r.headers.get(CODE_HEADER) or self.engine_code
        if r.status_code == 204:
            return None
        r.raise_for_status()
        return r.json()

    def wants_update(self) -> bool:
        """The engine runs other code, this helper can update itself, and it didn't just fail to."""
        if not launched() or not self.engine_code or self.engine_code == versions()["code"]:
            return False
        err = update_error()
        return err is None or time.time() - float(err.get("at") or 0) > UPDATE_RETRY_S

    def say_updating(self) -> None:
        """Tell the Machines page, then helper.launch takes over."""
        try:
            self._post("/api/agents/lease", json={"kinds": [], "version": {**versions(), "updating": True},
                                                  "capabilities": capabilities(self.workers)})
        except httpx.HTTPError:
            pass

    def frame(self, job: dict[str, Any]) -> Path:
        """The world's frame for a job, fetched once per world and frame version."""
        p = job["payload"]
        tag = f"{p['folder']}-{p['frame']}"
        d = self._frames.get(tag)
        if d and (d / "outer" / "frame.json").exists():
            return d
        d = self.work / "frames" / tag
        (d / "outer").mkdir(parents=True, exist_ok=True)
        for name in ("frame.npz", "frame.json"):  # json last: its presence says the frame is whole
            if not (d / "outer" / name).exists():
                r = self.client.get(f"/api/agents/jobs/{job['id']}/frame/{name}", headers={KEY_HEADER: self.key})
                r.raise_for_status()
                part = d / "outer" / f"{name}.part"
                part.write_bytes(r.content)
                os.replace(part, d / "outer" / name)
        for old in (self.work / "frames").iterdir():  # other versions of this world's frame: done with
            if old.name.startswith(f"{p['folder']}-") and old.name != tag:
                shutil.rmtree(old, ignore_errors=True)
        self._frames[tag] = d
        return d

    def send(self, job: dict[str, Any], data: bytes) -> bool:
        r = self.client.put(f"/api/agents/jobs/{job['id']}/result", content=data,
                            headers={KEY_HEADER: self.key, "Content-Type": "application/x-tar"})
        if r.status_code in (409, 410):
            log.info("%s block %s was no longer wanted (the engine restarted, or gave it to another machine)",
                     job["payload"].get("slug"), job["payload"].get("block"))
            return False
        r.raise_for_status()
        return True

    def failed(self, job: dict[str, Any], e: BaseException) -> None:
        try:
            self._post(f"/api/agents/jobs/{job['id']}/fail", json={"error": f"{e.__class__.__name__}: {e}"})
        except httpx.HTTPError:
            pass

    def run_once(self) -> int:
        """Lease and build jobs until there are none (tests, and ``--once``); returns how many were sent."""
        sent = 0
        while not self.stop.is_set():
            job = self.lease()
            if job is None:
                return sent
            try:
                d = self.frame(job)
                data = build_block(str(d), job["payload"]["slug"], job["payload"]["block"])
                sent += self.send(job, data)
            except Exception as e:  # noqa: BLE001 - the engine gives the job to someone else
                log.exception("Job %s failed", job["id"])
                self.failed(job, e)
        return sent

    def run(self) -> None:
        """Keep ``workers`` jobs going until stopped."""
        if self.workers <= 0:
            while not self.stop.is_set():
                if not self.run_once():
                    if self.wants_update():
                        self.update = True
                        return
                    self.stop.wait(IDLE_S)
            return
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        flying: dict[Any, dict[str, Any]] = {}
        renewed = time.monotonic()
        with ProcessPoolExecutor(max_workers=self.workers, mp_context=multiprocessing.get_context("spawn"),
                                 initializer=lower_priority) as pool:
            idle_until = 0.0
            while not self.stop.is_set() or flying:
                if not self.stop.is_set() and len(flying) < self.workers and time.monotonic() >= idle_until:
                    try:
                        job = self.lease()
                    except httpx.HTTPError as e:
                        log.warning("The engine isn't answering: %s", e)
                        job, idle_until = None, time.monotonic() + IDLE_S
                    if self.wants_update():  # finish what's in hand, then helper.launch updates the code
                        log.info("The engine runs newer code (%s): updating once %s job(s) are done",
                                 self.engine_code, len(flying) + (job is not None))
                        self.update = True
                        self.stop.set()
                    if job is None:
                        idle_until = time.monotonic() + IDLE_S
                    else:
                        try:
                            d = self.frame(job)
                            flying[pool.submit(build_block, str(d), job["payload"]["slug"],
                                               job["payload"]["block"])] = job
                            log.info("Building %s block %s", job["payload"]["slug"], job["payload"]["block"])
                        except Exception as e:  # noqa: BLE001
                            log.exception("Job %s failed", job["id"])
                            self.failed(job, e)
                        continue
                for fut in [f for f in flying if f.done()]:
                    job = flying.pop(fut)
                    try:
                        if self.send(job, fut.result()):  # else: no longer wanted (logged by send)
                            log.info("Sent %s block %s", job["payload"]["slug"], job["payload"]["block"])
                    except Exception as e:  # noqa: BLE001
                        log.exception("Job %s failed", job["id"])
                        self.failed(job, e)
                if time.monotonic() - renewed >= RENEW_S:
                    for job in list(flying.values()):
                        try:
                            self._post(f"/api/agents/jobs/{job['id']}/renew")
                        except httpx.HTTPError:
                            pass
                    renewed = time.monotonic()
                time.sleep(0.5)


def _without_join(argv: list[str]) -> list[str]:
    """The arguments again for the helper helper.launch starts: a join code is used once (it joined just now)."""
    out, skip = [], False
    for x in argv:
        if skip:
            skip = False
        elif x == "--join":
            skip = True
        elif not x.startswith("--join="):
            out.append(x)
    return out


def stop(why: str) -> None:
    log.error(why)
    sys.exit(why)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m helper", description="A Living World Engine helper machine")
    ap.add_argument("--engine", help="the engine's address, e.g. http://192.168.1.10:8000 (saved)")
    ap.add_argument("--join", help="a join code from the Machines page (once)")
    ap.add_argument("--name", default=socket.gethostname(), help="this machine's name on the Machines page")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2),
                    help="jobs at once (default: all cores but two)")
    ap.add_argument("--once", action="store_true", help="do what there is, then stop")
    ap.add_argument("--join-only", action="store_true", help="join, then stop (the installers)")
    ap.add_argument("--no-ollama", action="store_true", help="don't share this machine's Ollama with the engine")
    ap.add_argument("--no-comfyui", action="store_true", help="don't share this machine's ComfyUI with the engine")
    ap.add_argument("--no-battlemap", action="store_true", help="don't put this machine's battle-map worker in the farm")
    ap.add_argument("--log", help="log to this file (kept to 3 x 5 MB) instead of the console (the Windows task)")
    ap.add_argument("--no-update", action="store_true",
                    help="run this copy's own code and never update it (default: run the engine's, kept up to date)")
    argv = sys.argv[1:] if argv is None else list(argv)
    a = ap.parse_args(argv)
    handlers = None
    if a.log:
        from logging.handlers import RotatingFileHandler
        Path(a.log).parent.mkdir(parents=True, exist_ok=True)
        handlers = [RotatingFileHandler(a.log, maxBytes=5_000_000, backupCount=3, encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)
    if a.log:
        logging.getLogger("httpx").setLevel(logging.WARNING)  # a line per poll would fill the file
        # nothing reads the task's console: a crash goes to the log
        sys.excepthook = lambda kind, exc, tb: log.critical("The helper stopped", exc_info=(kind, exc, tb))
    lower_priority()
    SHARE["ollama"], SHARE["comfyui"], SHARE["battlemap"] = not a.no_ollama, not a.no_comfyui, not a.no_battlemap
    cfg_file = config_path()
    cfg = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.exists() else {}
    if a.engine:
        cfg["engine"] = a.engine.rstrip("/")
    if not cfg.get("engine"):
        stop("Give the engine's address once with --engine")
    client = httpx.Client(base_url=cfg["engine"], timeout=httpx.Timeout(60.0, connect=10.0))
    if a.join:
        cfg.update(join(client, a.join, a.name, a.workers))
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        cfg_file.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
        if os.name != "nt":
            cfg_file.chmod(0o600)
        log.info("Joined as %s; settings in %s", cfg["id"], cfg_file)
    if a.join_only:
        return
    if not cfg.get("key"):
        stop("This machine hasn't joined yet: run once with --join CODE (from the Machines page)")
    if not (a.once or a.no_update or launched() or os.environ.get("LWE_HELPER_NO_UPDATE") == "1"):
        # however it was started, a helper runs under helper.launch, so it updates itself to the engine's code
        from helper import launch
        log.info("Handing over to helper.launch, which keeps this helper on the engine's code")
        sys.exit(launch.main(_without_join(argv)))
    h = Helper(client, cfg["key"], 0 if a.once else a.workers)
    if a.once:
        log.info("Sent %s jobs", h.run_once())
        return
    log.info("Helping %s with %s workers", cfg["engine"], a.workers)
    keeper = WorkerKeeper(cfg)
    keeper.run()
    try:
        h.run()
    except KeyboardInterrupt:
        h.stop.set()
    finally:
        if h.update:
            keeper.drain(h.say_updating)  # its battle maps finish first
        keeper.stop()  # before an update swaps the code it runs
    if h.update:
        h.say_updating()
        log.info("Stopping for helper.launch to update the code")
        sys.exit(UPDATE_EXIT)
