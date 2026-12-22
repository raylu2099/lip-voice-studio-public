#!/usr/bin/env python3
"""Local-file CLI for consented speech cloning and audio-driven lip sync."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
VOICE = ROOT / "backends/dots_voice.py"
LIP = ROOT / "backends/latentsync.py"
FPS = 25
MAX_BYTES = 256 * 1024 * 1024
MEDIA_LIMIT = 90

class StudioError(Exception):
    pass

def call(args, label, timeout):
    try:
        p = subprocess.Popen([str(x) for x in args], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
    except OSError as exc:
        raise StudioError(f"{label} could not start: {exc.strerror}") from exc
    try:
        stdout, stderr = p.communicate(timeout=timeout)
    except (subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        try:
            os.killpg(p.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
        try:
            p.communicate(timeout=12)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.communicate()
        if isinstance(exc, KeyboardInterrupt):
            raise
        raise StudioError(f"{label} timed out ({timeout}s)") from exc
    if p.returncode:
        # Keep diagnostics bounded; they may include local paths. Never include input text.
        msg = (stderr or stdout).strip()[-650:] if label in ("ffmpeg", "ffprobe") else ""
        raise StudioError(f"{label} exited {p.returncode}" + (f": {msg}" if msg else ""))
    return stdout

def local(path):
    path = Path(path).expanduser()
    if not path.is_file():
        raise StudioError(f"expected local file: {path.name}")
    return path.resolve()

def media(path, kind):
    doc = json.loads(call(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe", "-show_entries",
                           "format=duration:stream=codec_type,duration,width,height,r_frame_rate,sample_rate", "-of", "json", local(path)], "ffprobe", 30))
    ss = [s for s in doc.get("streams", []) if s.get("codec_type")==kind]
    if not ss:
        raise StudioError(f"no {kind} stream in {Path(path).name}")
    for raw in (ss[0].get("duration"), doc.get("format", {}).get("duration")):
        try:
            duration = float(raw)
        except (ValueError, TypeError):
            continue
        if math.isfinite(duration) and duration > 0:
            return duration
    raise StudioError(f"no valid {kind} duration in {Path(path).name}")

def ff(*args):
    safe_args = [v for x in args for v in (("-protocol_whitelist","file,pipe","-i") if x=="-i" else (x,))]
    return call(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", *safe_args],
                "ffmpeg", MEDIA_LIMIT)

def capture_speech(src, dest, rate=48000):
    ff("-i", local(src), "-map", "0:a:0", "-vn", "-map_metadata", "-1",
       "-ac", "1", "-ar", str(rate), "-c:a", "pcm_s16le", dest)

def output_check(path, suffix):
    out = Path(path).expanduser().absolute()
    if out.suffix.lower() != suffix:
        raise StudioError(f"output must end in {suffix}")
    if out.exists() or out.is_symlink():
        raise StudioError(f"output already exists: {out.name}")
    if not out.parent.is_dir():
        raise StudioError("output parent is not a directory")
    return out

def private_commit(tmp, output):
    # Source and destination are on the same volume. Link never overwrites even if
    # a second process creates the output during generation.
    tmp.chmod(0o600)
    try:
        os.link(tmp, output)
    except FileExistsError as exc:
        raise StudioError("output already exists") from exc

def read_text(path, label):
    p = local(path)
    if p.stat().st_size > 8192:
        raise StudioError(f"{label} too long for a single shot; split into short sections")
    s = p.read_text(encoding="utf-8-sig").strip()
    if not s:
        raise StudioError(f"empty {label}")
    return s

def do_voice(a, stage):
    script = local(a.voice_backend)
    ref = local(a.reference)
    transcript = read_text(a.reference_text, "reference transcript")
    text = read_text(a.text, "script")
    if media(ref, "audio") > 60:
        raise StudioError("reference exceeds 60 seconds; pick a clean short excerpt")
    normalized_reference = stage / "reference.wav"
    capture_speech(ref, normalized_reference)
    v = stage / "cloned-original.wav"
    task = stage / "voice-task.json"
    task.write_text(json.dumps({"ref":str(normalized_reference), "ref_text":transcript,
                                "jobs":[{"text":text, "seed":a.seed, "out":str(v)}]},
                               ensure_ascii=False),encoding="utf-8")
    call([a.voice_python, script, task], "voice backend", a.timeout)
    duration = media(v, "audio")
    if duration > a.max_seconds:
        raise StudioError(f"cloned audio exceeds {a.max_seconds:g} seconds; split the script")
    result = stage / "speech.wav"
    capture_speech(v, result)
    return result

def do_sync(a, audio, stage):
    backend = local(a.lip_backend)
    source = local(a.video)
    length, base = media(audio, "audio"), media(source, "video")
    if length > a.max_seconds:
        raise StudioError(f"audio exceeds {a.max_seconds:g} seconds; split the shot")
    if source.stat().st_size > MAX_BYTES:
        raise StudioError("source exceeds 256 MiB; trim a single shot first")
    if base + 0.05 < length and not a.loop_video:
        raise StudioError("source video is shorter than the speech; use a longer shot or opt in to --loop-video")
    ready = stage / "video.mp4"
    extend = ("-stream_loop","-1") if a.loop_video else ()
    ff(*extend, "-i", source, "-map", "0:v:0", "-an", "-sn", "-dn",
       "-map_metadata", "-1", "-map_chapters", "-1", "-t", f"{length + 1/FPS:.6f}",
       "-vf", f"fps={FPS},scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
       "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p", ready)
    lips_audio = stage / "lipsync.wav"
    capture_speech(audio, lips_audio, rate=16000)
    rendered = stage / "synced.mp4"
    j = stage / "lip-task.json"
    j.write_text(json.dumps([{"id":"shot","video":str(ready),"audio":str(lips_audio),"out":str(rendered)}]),encoding="utf-8")
    call([a.lip_python,backend,j],"lip backend",a.timeout)
    picture = media(rendered,"video")
    if picture + 0.11 < length:
        raise StudioError(f"lip backend returned truncated video ({picture:.3f}s for {length:.3f}s audio)")
    final = stage / "export.mp4"
    # Reattach our exact speech, not source audio or a backend-provided track.
    ff("-i", rendered, "-i", audio, "-map", "0:v:0", "-map", "1:a:0",
       "-vf", f"fps={FPS},tpad=stop_mode=clone:stop_duration=0.11",
       "-map_metadata", "-1", "-map_chapters", "-1", "-t", f"{length:.6f}",
       "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", final)
    if any(abs(media(final, kind) - length) > 0.11 for kind in ("audio","video")):
        raise StudioError("output audio/video duration does not match the requested speech")
    ff("-xerror", "-i", final, "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-")
    return final

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    cmd=p.add_subparsers(dest="mode",required=True)
    cmd.add_parser("doctor",help="check local tools and backend files without GPU or network")
    for mode in ("run","clone","sync"):
        x=cmd.add_parser(mode)
        x.add_argument("--output",required=True,type=Path)
        x.add_argument("--timeout",type=int,default=900,help="backend timeout in seconds")
        x.add_argument("--max-seconds",type=float,default=60,help="max speech duration per shot")
        if mode!="sync":
            x.add_argument("--reference",required=True,type=Path)
            x.add_argument("--reference-text",required=True,type=Path)
            x.add_argument("--text",required=True,type=Path)
            x.add_argument("--seed",type=int,default=13)
            x.add_argument("--voice-backend",type=Path,default=VOICE)
            x.add_argument("--voice-python",default=os.getenv("LIP_VOICE_PYTHON",sys.executable))
        if mode!="clone":
            x.add_argument("--video",required=True,type=Path)
            x.add_argument("--lip-backend",type=Path,default=LIP)
            x.add_argument("--lip-python",default=os.getenv("LIP_SYNC_PYTHON",sys.executable))
            x.add_argument("--loop-video",action="store_true")
        if mode=="sync":
            x.add_argument("--audio",required=True,type=Path)
    return p

def main(argv=None):
    os.umask(0o077)
    a=parser().parse_args(argv)
    status={k:bool(shutil.which(k)) for k in ("ffmpeg","ffprobe")}
    if a.mode=="doctor":
        print(json.dumps({"tools":status,"backend_files":{"voice":VOICE.is_file(),"lip":LIP.is_file()}}))
        return 0 if all(status.values()) and VOICE.is_file() and LIP.is_file() else 1
    try:
        if not all(status.values()):
            raise StudioError("ffmpeg and ffprobe are required")
        if not 1<=a.timeout<=2400 or not (math.isfinite(a.max_seconds) and 0.1<=a.max_seconds<=180):
            raise StudioError("timeout must be 1–2400 seconds and max-seconds must be 0.1–180")
        out=output_check(a.output,".wav" if a.mode=="clone" else ".mp4")
        # Early validation rather than paying for speech before discovering a bad video.
        if a.mode!="clone":
            local(a.video); local(a.lip_backend); media(a.video,"video")
        with tempfile.TemporaryDirectory(prefix=".lip-voice.",dir=out.parent) as tmp:
            stage=Path(tmp)
            if a.mode=="sync":
                src=local(a.audio)
                if media(src,"audio")>a.max_seconds:
                    raise StudioError("audio exceeds max-seconds; split the shot")
                speech=stage/"speech.wav"
                capture_speech(src,speech)
            else:
                speech=do_voice(a,stage)
            result=speech if a.mode=="clone" else do_sync(a,speech,stage)
            seconds=media(result,"audio")
            private_commit(result,out)
        print(json.dumps({"mode":a.mode,"seconds":round(seconds,3),"output":str(out)},ensure_ascii=False))
        return 0
    except (StudioError,OSError,ValueError) as exc:
        print(f"error: {exc}",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
