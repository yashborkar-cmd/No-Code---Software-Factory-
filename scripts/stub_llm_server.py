"""A local stand-in for the competition API: an OpenAI-compatible `/v1/chat/completions` server
that answers from recorded exchanges. Use it to rehearse docs/competition-day.md without a key,
a network or a real provider.

    python scripts/stub_llm_server.py [--port 8799] [--key stub-key] [--no-usage]
                                      [--recordings fixtures/recordings/mock]

- Requires `Authorization: Bearer <key>` (a wrong key gets 401, like a real API).
- The reply for a request is the recorded response for the same messages, max_tokens and
  temperature; the model name is ignored, so any names in config/models.yaml work.
- "Reply with the word OK" (the probe) is answered with `OK`.
- A request with no recording gets 404 (the factory treats it as fatal).
- `--no-usage` leaves the `usage` block out, to rehearse providers that report no token counts
  (the factory then estimates tokens and labels them as estimated).
- Binds to 127.0.0.1 only. The answers are the mock provider's, not a real model's.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = "Reply with the word OK"


class Index(dict):
    """hash -> recorded answer text, plus the model names the recordings were made with (a
    recording is keyed by model, but the stub answers whatever model name the caller uses)."""

    models: tuple[str, ...] = ()


def load_index(folder: Path) -> Index:
    index, models = Index(), set()
    for path in sorted(Path(folder).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        index[data["hash"]] = data["response"]["content"]
        models.add(data["request"]["model"])
    index.models = tuple(sorted(models))
    return index


def lookup(index: Index, payload: dict) -> str | None:
    from factory.llm.providers.base import ProviderRequest
    from factory.llm.providers.recording import request_hash
    from factory.schemas.llm import Message

    messages = [Message(role=m["role"], content=m["content"]) for m in payload["messages"]]
    for model in index.models:
        req = ProviderRequest(model=model, messages=messages, agent=None,
                              max_tokens=int(payload.get("max_tokens") or 0),
                              temperature=float(payload.get("temperature") or 0))
        text = index.get(request_hash(req))
        if text is not None:
            return text
    return None


def completion(payload: dict, text: str, usage: bool) -> dict:
    body = {"id": "stub-1", "object": "chat.completion", "model": payload.get("model", "stub"),
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": text}}]}
    if usage:
        prompt = sum(len(m["content"]) for m in payload["messages"]) // 4 + 1
        body["usage"] = {"prompt_tokens": prompt, "completion_tokens": len(text) // 4 + 1,
                         "total_tokens": prompt + len(text) // 4 + 2}
    return body


class StubServer:
    def __init__(self, index: Index, key: str, *, usage: bool = True,
                 port: int = 0) -> None:
        self.index, self.key, self.usage = index, key, usage
        self.requests = 0
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _send(self, status: int, body: dict) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                stub.requests += 1
                if self.headers.get("Authorization") != f"Bearer {stub.key}":
                    return self._send(401, {"error": {"message": "invalid api key"}})
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    return self._send(404, {"error": {"message": "not found"}})
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    payload = json.loads(self.rfile.read(length) or b"{}")
                    last = payload["messages"][-1]["content"]
                except (ValueError, KeyError, IndexError):
                    return self._send(400, {"error": {"message": "bad request"}})
                text = "OK" if PROBE in last else lookup(stub.index, payload)
                if text is None:
                    return self._send(404, {"error": {"message": "no recording for this request"}})
                self._send(200, completion(payload, text, stub.usage))

            def log_message(self, *args) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self.httpd.server_address[1]

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def start(self) -> StubServer:
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8799)
    parser.add_argument("--key", default="stub-key")
    parser.add_argument("--no-usage", action="store_true")
    parser.add_argument("--recordings", default=str(ROOT / "fixtures" / "recordings" / "mock"))
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    stub = StubServer(load_index(Path(args.recordings)), args.key, usage=not args.no_usage,
                      port=args.port)
    print(f"stub LLM API on {stub.base_url} (key: {args.key}, "
          f"{len(stub.index)} recorded answers); Ctrl+C to stop", flush=True)
    with contextlib.suppress(KeyboardInterrupt):
        stub.httpd.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
