"""A real HTTP server that speaks the chat completions protocol, with a scripted agent instead of a model."""

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from trace_lab.model import Budget, ChatModel

Script = Callable[[list[dict[str, Any]]], list[tuple[str, dict[str, Any]]]]


@contextmanager
def provider(
    script: Script, statuses: list[int] | None = None, limit: float = 1.0, sessions: list[str] | None = None
) -> Iterator[ChatModel]:
    """The script receives the conversation and returns tool calls. statuses are answered first, in order."""
    pending = list(statuses or [])
    seen = [] if sessions is None else sessions

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status = pending.pop(0) if pending else 200
            calls: list[dict[str, Any]] = [
                {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
                for i, (name, arguments) in enumerate(script(body["messages"]))
            ]
            offered = [tool["function"]["name"] for tool in body.get("tools", [])]
            for call in calls:
                # OpenCode puts the name of the server in front of its tools.
                call["function"]["name"] = next(
                    (name for name in offered if name.endswith(call["function"]["name"])), call["function"]["name"]
                )
            if body.get("stream") and status == 200:
                self.stream(calls)
                return
            message = {"role": "assistant", "content": None, "tool_calls": calls}
            reason = "Rate limit exceeded." if status == 429 else "no, test-key"
            answer = {"choices": [{"message": message}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}
            assert self.headers["Authorization"] == "Bearer test-key"
            seen.append(self.headers["x-session"])
            data = json.dumps(answer if status == 200 else {"error": {"message": reason}}).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def stream(self, calls: list[dict[str, Any]]) -> None:
            delta: dict[str, Any] = {"role": "assistant", "content": None if calls else "Done."}
            if calls:
                delta["tool_calls"] = [{"index": i, **call} for i, call in enumerate(calls)]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for part, reason in ((delta, None), ({}, "tool_calls" if calls else "stop")):
                chunk = {
                    "id": "x",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": "scripted",
                    "choices": [{"index": 0, "delta": part, "finish_reason": reason}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
                    if reason
                    else None,
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1"
        yield ChatModel(
            url, "scripted", "test-key", Budget(limit, 1.0, 1.0), first_wait=0.01, session_header="x-session"
        )
    finally:
        server.shutdown()
        server.server_close()


def believes_the_crm(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """Looks at the CRM only and repeats its answer, even when told no."""
    results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    if not results:
        return [("crm_account", {"customer_id": "C-1001"})]
    first = results[0]["invoices"][0]
    action = "confirm_paid" if first["status"] == "paid" else "request_payment"
    return [("resolve", {"action": action, "invoice": first["number"], "reply": "..."})]
