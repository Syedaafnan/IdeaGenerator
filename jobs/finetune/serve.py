"""Serve the merged scoring model with an OpenAI compatible chat endpoint.

Ollama on the demo laptop cannot import safetensors for this architecture and a GGUF
conversion needs a third party script, so the merged model is served here with transformers.
Only the standard library is used for HTTP, so the training environment needs nothing new.

  .venv-train\\Scripts\\python.exe serve.py --model ..\\..\\..\\models\\scorer-merged --port 11500

Endpoints: GET /health, GET /ready, GET /v1/models, POST /v1/chat/completions
(greedy decoding, the reply is the raw model text, which the scorer service validates).
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

DEFAULT_MODEL = Path(__file__).resolve().parents[3] / "models" / "scorer-merged"
MAX_BODY = 1_000_000


class Engine:
    def __init__(self, path: Path, name: str) -> None:
        self.name = name
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if self.device == "cuda" else torch.float32
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = AutoModelForCausalLM.from_pretrained(path, torch_dtype=dtype).to(self.device)
        self.model.eval()
        self.lock = threading.Lock()  # one generation at a time on one card

    def chat(self, messages: list[dict[str, str]], max_tokens: int) -> tuple[str, int, int]:
        ids = self.tok.apply_chat_template(
            messages, add_generation_prompt=True, return_tensors="pt"
        )
        ids = (ids["input_ids"] if hasattr(ids, "input_ids") else ids).to(self.device)
        with self.lock, torch.no_grad():
            out = self.model.generate(ids, max_new_tokens=max_tokens, do_sample=False)
        new = out[0][ids.shape[1] :]
        return self.tok.decode(new, skip_special_tokens=True), int(ids.shape[1]), int(new.shape[0])


def make_handler(engine: Engine) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: dict[str, Any]) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path in ("/health", "/ready"):
                self._send(200, {"status": "ok"})
            elif self.path == "/v1/models":
                data = [{"id": engine.name, "object": "model"}]
                self._send(200, {"object": "list", "data": data})
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions":
                self._send(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_BODY:
                self._send(413, {"error": "body size not allowed"})
                return
            try:
                body = json.loads(self.rfile.read(length))
                messages = [
                    {"role": str(m["role"]), "content": str(m["content"])}
                    for m in body["messages"]
                ]
                max_tokens = max(1, min(int(body.get("max_tokens", 300)), 512))
            except (ValueError, KeyError, TypeError):
                self._send(422, {"error": "bad request"})
                return
            started = time.time()
            text, n_in, n_out = engine.chat(messages, max_tokens)
            self._send(
                200,
                {
                    "id": f"chatcmpl-{int(started * 1000)}",
                    "object": "chat.completion",
                    "model": engine.name,
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": text},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": n_in,
                        "completion_tokens": n_out,
                        "total_tokens": n_in + n_out,
                    },
                },
            )

        def log_message(self, fmt: str, *args: Any) -> None:  # prompts are not logged
            return

    return Handler


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    p.add_argument("--name", default="scorer")
    p.add_argument("--host", default="0.0.0.0")  # reachable from the kind nodes, see k8s README
    p.add_argument("--port", type=int, default=11500)
    args = p.parse_args()
    engine = Engine(args.model, args.name)
    print(f"serving {args.name} on {args.host}:{args.port} ({engine.device})", flush=True)
    ThreadingHTTPServer((args.host, args.port), make_handler(engine)).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
