"""LatentSync 1.6 subprocess adapter. The stock path stays on this host."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
from contextlib import ExitStack

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def env_path(key, fallback=None):
    value = os.environ.get(key, fallback)
    if not value:
        raise ValueError(f"{key} is required")
    return Path(value).expanduser().resolve()


def path(value, suffix, *, output=False):
    if not isinstance(value, str) or not value:
        raise ValueError(f"expected an absolute {suffix} path")
    p = Path(value)
    if not p.is_absolute() or p.suffix.lower() != suffix:
        raise ValueError(f"expected an absolute {suffix} path")
    if output:
        if p.exists() or p.is_symlink():
            raise ValueError("refusing to overwrite an existing output")
        if not p.parent.is_dir():
            raise ValueError("output directory must already exist")
    elif not p.is_file() or p.stat().st_size == 0:
        raise ValueError("input missing or empty")
    return p.resolve()


def jobs_from(task):
    if task.stat().st_size > 262_144:
        raise ValueError("task JSON too large")
    jobs = json.loads(task.read_text(encoding="utf-8"))
    if not isinstance(jobs, list) or not 1 <= len(jobs) <= 64:
        raise ValueError("provide 1–64 jobs")
    results = []
    for job in jobs:
        if not isinstance(job, dict) or set(job) != {"id", "video", "audio", "out"}:
            raise ValueError("job needs exactly id, video, audio and out")
        identifier = job["id"]
        if not isinstance(identifier, str) or not ID.fullmatch(identifier):
            raise ValueError("invalid job identifier")
        results.append({
            "id": identifier,
            "video": path(job["video"], ".mp4"),
            "audio": path(job["audio"], ".wav"),
            "out": path(job["out"], ".mp4", output=True),
        })
    if len({j["id"].lower() for j in results}) != len(results):
        raise ValueError("duplicated identifier")
    if len({j["out"] for j in results}) != len(results):
        raise ValueError("duplicated output")
    return results


def number(key, default, lower, upper):
    n = int(os.environ.get(key, default))
    if not lower <= n <= upper:
        raise ValueError(f"{key} must be in [{lower}, {upper}]")
    return n


def run(argv, *, cwd, timeout):
    p = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        status = p.wait(timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        try:
            os.killpg(p.pid, signal.SIGINT)
            p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        except ProcessLookupError:
            p.wait()
        raise
    if status:
        raise ValueError(f"LatentSync worker exited with code {status}")


def cuda(jobs, work):
    checkout = env_path("LATENTSYNC_ROOT")
    config = env_path("LATENTSYNC_CONFIG", str(checkout / "configs/unet/stage2_512.yaml"))
    checkpoint = env_path("LATENTSYNC_CKPT", str(checkout / "checkpoints/latentsync_unet.pt"))
    if not all(p.is_file() for p in (checkout / "scripts/inference.py", config, checkpoint)):
        raise ValueError("LatentSync checkout, 512 config or 1.6 checkpoint missing")
    python = os.environ.get("LATENTSYNC_PYTHON", sys.executable)
    steps = number("LATENTSYNC_STEPS", 20, 1, 100)
    timeout = number("LATENTSYNC_TIMEOUT", 1500, 20, 3600)
    seed = number("LATENTSYNC_SEED", 1247, 0, 2**32 - 1)
    for job in jobs:
        command = [
            python, "-m", "scripts.inference",
            "--unet_config_path", str(config),
            "--inference_ckpt_path", str(checkpoint),
            "--inference_steps", str(steps), "--guidance_scale", "1.5",
            "--seed", str(seed), "--temp_dir", str(work / (job["id"] + "-scratch")),
            "--video_path", str(job["video"]), "--audio_path", str(job["audio"]),
            "--video_out_path", str(job["out"]),
        ]
        if os.environ.get("LATENTSYNC_DEEPCACHE", "1") == "1":
            command.append("--enable_deepcache")
        run(command, cwd=checkout, timeout=timeout)


def modal(jobs, work):
    if os.environ.get("LATENTSYNC_ALLOW_UPLOAD") != "1":
        raise ValueError("Modal may upload video/audio and incur charges; set LATENTSYNC_ALLOW_UPLOAD=1 to opt in")
    app = env_path("LATENTSYNC_MODAL_APP")
    if not app.is_file():
        raise ValueError("existing Modal entrypoint is missing")
    timeout = number("LATENTSYNC_TIMEOUT", 600, 20, 900)
    task = work / "jobs.json"
    task.write_text(json.dumps(jobs, default=str), encoding="utf-8")
    cli = os.environ.get("LATENTSYNC_MODAL_EXECUTABLE", "modal")
    run([cli, "run", str(app), "--jobs", str(task)], cwd=app.parent, timeout=timeout)


def execute(task):
    jobs = jobs_from(task)
    worker = {"cuda": cuda, "modal": modal}.get(os.environ.get("LATENTSYNC_MODE", "cuda"))
    if worker is None:
        raise ValueError("LATENTSYNC_MODE must be cuda or modal")
    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="lip-sync-")))
        staging = []
        for job in jobs:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory(
                prefix=".lip-sync-", dir=job["out"].parent,
            )))
            staging.append({**job, "out": directory / "output.mp4"})
        worker(staging, work)
        for job in staging:
            output = job["out"]
            if output.is_symlink() or not output.is_file() or output.stat().st_size == 0:
                raise ValueError(f"worker did not produce {job['id']}")
        published = []
        try:
            for i, original in enumerate(jobs):
                os.link(staging[i]["out"], original["out"])
                published.append((staging[i]["out"], original["out"]))
        except OSError:
            for temporary, output in published:
                if os.path.samestat(temporary.stat(), output.stat()):
                    output.unlink()
            raise
    print(f"LatentSync outputs ready: {len(jobs)}")


def main():
    if len(sys.argv) != 2:
        print("Usage: python backends/latentsync.py /path/to/jobs.json", file=sys.stderr)
        return 2
    try:
        execute(Path(sys.argv[1]))
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"LatentSync: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
