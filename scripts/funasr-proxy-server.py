#!/usr/bin/env python3
"""OpenAI-compatible local transcription proxy for Alibaba DashScope Fun-ASR realtime.

hyprwhspr REST backend posts multipart form field "file" (audio.wav) here.
We forward to fun-asr-realtime on the intl DashScope endpoint and return {"text": "..."}.
"""

from __future__ import annotations

import io
import os
import tempfile
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import dashscope
from dashscope.audio.asr import Recognition, RecognitionCallback

HOST = os.environ.get("FUNASR_PROXY_HOST", "127.0.0.1")
PORT = int(os.environ.get("FUNASR_PROXY_PORT", "8787"))
MODEL = os.environ.get("FUNASR_MODEL", "fun-asr-realtime")
API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")

# International endpoint (validated working for this key type)
dashscope.base_http_api_url = os.environ.get(
    "DASHSCOPE_HTTP_URL", "https://dashscope-intl.aliyuncs.com/api/v1"
)
dashscope.base_websocket_api_url = os.environ.get(
    "DASHSCOPE_WS_URL", "wss://dashscope-intl.aliyuncs.com/api-ws/v1/inference"
)


def _json(handler: BaseHTTPRequestHandler, code: int, payload: dict) -> None:
    import json

    body = json.dumps(payload).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _parse_multipart(handler: BaseHTTPRequestHandler) -> bytes:
    """Extract first file part bytes from multipart body."""
    length = int(handler.headers.get("Content-Length", "0"))
    raw = handler.rfile.read(length)
    content_type = handler.headers.get("Content-Type", "")
    if "multipart/form-data" not in content_type:
        # raw body as file
        return raw

    # boundary
    boundary = None
    for part in content_type.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            boundary = part.split("=", 1)[1].strip().strip('"')
            break
    if not boundary:
        return raw

    delim = ("--" + boundary).encode()
    chunks = raw.split(delim)
    for chunk in chunks:
        if b"Content-Disposition" not in chunk:
            continue
        # strip leading CRLF
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"--\r\n"):
            chunk = chunk[:-4]
        elif chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        header_end = chunk.find(b"\r\n\r\n")
        if header_end < 0:
            continue
        headers = chunk[:header_end].decode("utf-8", "ignore")
        body = chunk[header_end + 4 :]
        if body.endswith(b"\r\n"):
            body = body[:-2]
        # prefer named file field
        if "filename=" in headers or "name=\"file\"" in headers or "name=file" in headers:
            return body
    # fallback: largest binary-ish part
    return raw


def _ensure_wav_16k_mono(data: bytes) -> str:
    """Write audio to a temp wav path; convert via ffmpeg if needed."""
    tmp = tempfile.NamedTemporaryFile(prefix="funasr_", suffix=".wav", delete=False)
    tmp_path = tmp.name
    tmp.write(data)
    tmp.close()

    # If already wav 16k mono, keep
    try:
        with wave.open(tmp_path, "rb") as w:
            if w.getnchannels() == 1 and w.getframerate() == 16000 and w.getsampwidth() == 2:
                return tmp_path
    except Exception:
        pass

    out = tmp_path + ".16k.wav"
    import subprocess

    cmd = [
        "ffmpeg", "-y", "-i", tmp_path,
        "-ar", "16000", "-ac", "1", "-f", "wav", out,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        os.unlink(tmp_path)
    except OSError:
        pass
    return out


def transcribe_file(path: str) -> str:
    if not API_KEY:
        raise RuntimeError("DASHSCOPE_API_KEY is not set")
    # dashscope also reads env; ensure set
    os.environ["DASHSCOPE_API_KEY"] = API_KEY

    class CB(RecognitionCallback):
        def on_error(self, result):
            print(f"[funasr-proxy] ASR error: {result.status_code} {result.code} {result.message}")

    rec = Recognition(
        model=MODEL,
        format="wav",
        sample_rate=16000,
        callback=CB(),
    )
    result = rec.call(path)
    if getattr(result, "status_code", None) not in (200, None) and result.status_code != 200:
        # HTTPStatus.OK == 200
        code = result.status_code
        if int(code) != 200:
            raise RuntimeError(f"ASR failed status={result.status_code} code={result.code} msg={result.message}")

    sent = result.get_sentence()
    texts = []
    if isinstance(sent, list):
        for s in sent:
            if s and s.get("text"):
                texts.append(s["text"].strip())
    elif isinstance(sent, dict) and sent.get("text"):
        texts.append(sent["text"].strip())
    return " ".join(t for t in texts if t).strip()


class Handler(BaseHTTPRequestHandler):
    server_version = "FunAsrProxy/1.0"

    def log_message(self, fmt, *args):
        print(f"[funasr-proxy] {self.address_string()} - {fmt % args}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/health", "/v1/health"):
            _json(self, 200, {"ok": True, "model": MODEL, "endpoint": dashscope.base_websocket_api_url})
            return
        _json(self, 404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in (
            "/transcribe",
            "/v1/audio/transcriptions",
            "/audio/transcriptions",
        ):
            _json(self, 404, {"error": f"unknown path {path}"})
            return

        try:
            data = _parse_multipart(self)
            if not data:
                _json(self, 400, {"error": "empty audio body"})
                return
            wav_path = _ensure_wav_16k_mono(data)
            try:
                text = transcribe_file(wav_path)
            finally:
                try:
                    os.unlink(wav_path)
                except OSError:
                    pass
            _json(self, 200, {"text": text})
        except Exception as e:
            print(f"[funasr-proxy] ERROR: {e}")
            _json(self, 500, {"error": str(e)})


def main():
    if not API_KEY:
        print("WARNING: DASHSCOPE_API_KEY not set — requests will fail until it is.")
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Fun-ASR proxy listening on http://{HOST}:{PORT}")
    print(f"  model={MODEL}")
    print(f"  http={dashscope.base_http_api_url}")
    print(f"  ws={dashscope.base_websocket_api_url}")
    print("  paths: /v1/audio/transcriptions  /transcribe  /health")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
