#!/usr/bin/env python3
"""Mimic Voice Wake-Word Daemon ("Say 'Mimic', then tell it what to control on your Galaxy S25 Ultra").

Works in TWO seamless modes:
  1. On-Device Galaxy S25 Ultra (Termux + Termux:API):
     Listens continuously using `termux-speech-to-text` (zero extra CPU burn!) or `termux-microphone-record`,
     triggers the instant the phrase contains "mimic", calls local on-device llama-server (127.0.0.1:11435),
     runs the returned <tool_call> through Mimic's Abstain-First executor, and speaks confirmation via `termux-tts-speak`.
  2. Linux Host Mic -> Galaxy S25 Ultra (via ADB) or PC:
     Uses locally cached `faster-whisper` (`tiny.en`) + `arecord` to listen for "mimic <command>",
     routes to local llama-server, executes directly on your connected Galaxy S25 Ultra (or PC)!
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(os.environ.get("LITTLEBIT_ROOT") or Path(__file__).resolve().parents[1])
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mimic.executor import execute_tool_call
from mimic.train_mimic_s25 import MIMIC_SYS_PROMPT
from reflex.router import local_api_base

WAKE_RE = re.compile(r"\b(?:hey\s+)?mimic\b[\s,.:!?-]*(.*)", re.I)
TOOL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


def ask_mimic_llm(command_text: str, base_url: str | None = None) -> str:
    base_url = base_url or local_api_base()
    body = json.dumps({
        "model": "local",
        "messages": [
            {"role": "system", "content": MIMIC_SYS_PROMPT},
            {"role": "user", "content": command_text},
        ],
        "max_tokens": 128,
        "temperature": 0.1,
        "repeat_penalty": 1.15,
        "cache_prompt": True,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return ((resp["choices"][0]["message"].get("content") or "")).strip()


def handle_utterance(transcript: str, *, base_url: str | None = None, require_wake: bool = True, serial: str = "") -> dict[str, Any]:
    text = (transcript or "").strip()
    if not text:
        return {"triggered": False}
    cmd = text
    if require_wake:
        m = WAKE_RE.search(text)
        if not m:
            return {"triggered": False, "heard": text}
        cmd = m.group(1).strip() or "hey mimic"

    reply = ask_mimic_llm(cmd, base_url=base_url)
    if reply.upper().startswith("ABSTAIN"):
        return {"triggered": True, "command": cmd, "abstained": True, "spoken": reply}

    m_tc = TOOL_RE.search(reply)
    if m_tc:
        try:
            tc = json.loads(m_tc.group(1))
            res = execute_tool_call(tc.get("name", ""), tc.get("arguments") or {}, serial=serial)
            spoken = res.get("message") or (f"Done: {tc.get('name')}" if res.get("ok") else f"Could not run that: {res.get('error')}")
            return {"triggered": True, "command": cmd, "tool_call": tc, "exec_result": res, "spoken": spoken}
        except Exception as e:
            return {"triggered": True, "command": cmd, "abstained": True, "spoken": f"Abstained: malformed tool output ({e})."}

    return {"triggered": True, "command": cmd, "spoken": reply}


def _speak_android(text: str) -> None:
    if shutil.which("termux-tts-speak"):
        subprocess.Popen(["termux-tts-speak", text[:220]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_termux_loop(base_url: str) -> None:
    print("Mimic Voice Listener active on Galaxy S25 Ultra — say 'Mimic <command>'...", flush=True)
    while True:
        try:
            heard = subprocess.check_output(["termux-speech-to-text"], text=True, timeout=30).strip()
        except Exception:
            time.sleep(0.5)
            continue
        if not heard:
            continue
        out = handle_utterance(heard, base_url=base_url, require_wake=True)
        if out.get("triggered"):
            if shutil.which("termux-vibrate"):
                subprocess.Popen(["termux-vibrate", "-d", "60"])
            print(json.dumps(out, ensure_ascii=False), flush=True)
            _speak_android(out.get("spoken", "Done."))


def run_linux_mic_loop(base_url: str, serial: str = "") -> None:
    from faster_whisper import WhisperModel
    print("Loading local faster-whisper tiny.en for 'Mimic' wake-word detection...", flush=True)
    wmodel = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    print("Listening on PC mic -> S25 Ultra! Say 'Mimic <command>' (Ctrl+C to stop)...", flush=True)
    while True:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav = tf.name
        try:
            subprocess.run(["arecord", "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-d", "4", wav], check=True)
            segs, _ = wmodel.transcribe(wav, beam_size=1, vad_filter=True)
            heard = " ".join(s.text.strip() for s in segs).strip()
            if heard:
                out = handle_utterance(heard, base_url=base_url, require_wake=True, serial=serial)
                if out.get("triggered"):
                    print(json.dumps(out, ensure_ascii=False), flush=True)
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"[mic warn] {e}", flush=True)
            time.sleep(1)
        finally:
            try:
                os.unlink(wav)
            except OSError:
                pass


def main() -> None:
    ap = argparse.ArgumentParser(description="Mimic Voice Controller for Galaxy S25 Ultra")
    ap.add_argument("--mode", choices=["auto", "termux", "linux-mic", "once"], default="auto")
    ap.add_argument("--say", default="", help="Single utterance to test with --mode once")
    ap.add_argument("--base-url", default=None,
                    help="OpenAI-compatible server URL (default: http://127.0.0.1:$LITTLEBIT_API_PORT/v1)")
    ap.add_argument("--serial", default="")
    args = ap.parse_args()

    if args.mode == "once" or args.say:
        print(json.dumps(handle_utterance(args.say, base_url=args.base_url, require_wake=False, serial=args.serial), indent=2))
        return
    if args.mode == "termux" or (args.mode == "auto" and shutil.which("termux-speech-to-text")):
        run_termux_loop(args.base_url)
    else:
        run_linux_mic_loop(args.base_url, serial=args.serial)


if __name__ == "__main__":
    main()
