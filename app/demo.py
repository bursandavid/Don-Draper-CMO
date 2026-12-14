"""Full rehearsal that cannot spend money.

  python demo.py                       # uses the bundled app screens as footage
  python demo.py --source-file my.mp4  # your own clip

The real pipeline code runs: shot detection, transcription, Blender, the Revana
client for images and video, upscaling and the QA gate. Only Revana is replaced,
by a server on this computer that hands back the reference frame and clip.
So the picture is not AI generated; everything around it is what a real run does.
No LLM is called, and your .env keys are not used.
"""
from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from config import ROOT, Settings, load_settings
from run import run_pipeline
from schema import load_plan
from util import ffmpeg

class FakeRevana(BaseHTTPRequestHandler):
    files: dict[str, bytes] = {}
    jobs: dict[str, str] = {}
    counter = itertools.count(1)

    def log_message(self, *args):
        pass

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def reply(self, code: int, body: dict | bytes = b"", headers: dict | None = None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def do_PUT(self):
        self.files[self.path] = self.body()
        self.reply(200)

    def do_POST(self):
        payload = json.loads(self.body() or b"{}")
        if self.path == "/v1/uploads":
            url = f"{self.base}/files/{next(self.counter)}"
            return self.reply(200, {"url": url, "upload_url": url, "upload_headers": {}})
        data = payload["input"]
        video = "duration" in data or "video_url" in data  # motion control has no length
        if self.path == "/v1/generations/quote":
            return self.reply(200, {"quoted_usd": round(data.get("duration", 5) * 0.15, 2) if video else 0.03})
        job = f"demo_{next(self.counter)}"
        self.jobs[job] = (data.get("video_urls") or [data.get("video_url", "")])[0] if video else data["image_urls"][0]
        return self.reply(202, {"id": job, "status": "queued"})

    def do_GET(self):
        parts = self.path.strip("/").split("/")
        if parts[0] == "files":
            return self.reply(200, self.files[self.path])
        if parts[-1] == "content":
            return self.reply(302, headers={"Location": self.jobs[parts[-2]]})
        return self.reply(200, {"id": parts[-1], "status": "succeeded", "cost_usd": 0})


@contextmanager
def stand_ins(settings: Settings, folder: Path):
    """A Settings copy pointing only at this computer."""
    folder.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeRevana)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield dataclasses.replace(
            settings,
            jobs_dir=folder, gemini_api_key="", openai_api_key="", llm_provider="none",
            revana_api_key="rehearsal-not-a-real-key",
            revana_base_url=f"http://127.0.0.1:{server.server_address[1]}",
            revana_seedance_endpoint="/v1/generations", revana_upload_endpoint="/v1/uploads",
            revana_input_mode="auto", revana_extra_input={}, revana_max_cost_usd=100.0, revana_poll_s=0.0,
            flow_mode="revana")
    finally:
        server.shutdown()
        server.server_close()


def demo_footage(target: Path) -> Path:
    """20 seconds from real app screenshots: four shots, slow zoom, spoken voice-over on Windows."""
    screens = sorted((ROOT / "assets" / "demo").glob("*.png"))
    inputs, chains = [], []
    for i, screen in enumerate(screens):
        inputs += ["-i", screen]
        chains.append(f"[{i}:v]scale=2160:-2,crop=2160:3840:0:0,zoompan=z='1+0.0006*on':x='iw/2-iw/zoom/2':"
                      f"y='ih/2-ih/zoom/2':d=150:s=720x1280:fps=30,setsar=1[v{i}]")
    joined = "".join(f"[v{i}]" for i in range(len(screens)))
    voice = target.with_suffix(".wav")
    say = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
           f"$s.SetOutputToWaveFile('{voice}');"
           "$s.Speak('Still guessing your sets? MyBrand plans your training, tracks your food, "
           "records every personal best, and ranks you against lifters at your level.'); $s.Dispose()")
    spoken = sys.platform == "win32" and subprocess.run(
        ["powershell", "-NoProfile", "-Command", say], capture_output=True).returncode == 0
    audio = ["-i", voice] if spoken else ["-f", "lavfi", "-i", "anullsrc=r=44100"]
    ffmpeg(*inputs, *audio, "-filter_complex", ";".join(chains) + f";{joined}concat=n={len(screens)}:v=1[v]",
           "-map", "[v]", "-map", f"{len(screens)}:a", "-af", "apad", "-t", str(5 * len(screens)),
           "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", target)
    voice.unlink(missing_ok=True)
    return target


def run_demo(settings: Settings, progress=print, source_file: Path | None = None,
             notes: str = "hook: Still guessing your sets?") -> Path:
    folder = settings.jobs_dir / "demo"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    source = source_file or demo_footage(folder / "demo_source.mp4")
    with stand_ins(settings, folder) as local:
        return run_pipeline(local, source_file=source, notes=notes, progress=progress)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Free end-to-end rehearsal")
    parser.add_argument("--source-file", type=Path)
    parser.add_argument("--notes", default="hook: Still guessing your sets?")
    args = parser.parse_args(argv)
    final = run_demo(load_settings(), source_file=args.source_file, notes=args.notes)
    plan = load_plan(final.parent / "plan.json")
    print("\nREHEARSAL (stand-in for Revana, nothing spent)")
    print(f"  shots: {len(plan.shots)}   spoken words heard: {sum(len(t.text.split()) for t in plan.transcript)}")
    print(f"  QA passed: {plan.qa_report.passed}   length: {plan.qa_report.measured['duration_s']:.1f}s")
    for warning in plan.warnings:
        print(f"  note: {warning}")
    print(f"DONE: {final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
