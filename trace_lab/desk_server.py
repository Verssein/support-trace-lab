"""The tools of one ticket as an MCP server over standard input and output.

Lets another program hold the conversation with the model. The guard and the record stay here.
"""

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from trace_lab.agent import SETUPS, Ticket
from trace_lab.cases import load_cases
from trace_lab.tools import specifications

UNKNOWN_METHOD = -32601


def serve(ticket: Ticket, record: Path, incoming: TextIO, outgoing: TextIO) -> None:
    """Answers until the input ends. The record is rewritten after every call, so nothing is lost on a crash."""
    calls: list[dict[str, Any]] = []
    for line in incoming:
        request = json.loads(line)
        if "id" not in request:
            continue
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": request["id"]}
        method, parameters = request["method"], request.get("params") or {}
        if method == "initialize":
            reply["result"] = {
                "protocolVersion": parameters["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "desk", "version": "1.0.0"},
            }
        elif method == "tools/list":
            reply["result"] = {"tools": [_tool(s["function"]) for s in specifications(bound=ticket.setup.guard)]}
        elif method == "tools/call":
            name, arguments = parameters["name"], parameters.get("arguments") or {}
            result = ticket.call(name, arguments)
            calls.append({"name": name, "arguments": arguments, "result": result})
            record.write_text(json.dumps({**ticket.outcome(), "calls": calls}), encoding="utf-8")
            reply["result"] = {"content": [{"type": "text", "text": json.dumps(result)}], "isError": "error" in result}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": UNKNOWN_METHOD, "message": f"Unknown method {method}"}
        outgoing.write(json.dumps(reply) + "\n")
        outgoing.flush()


def _tool(function: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": function["name"],
        "description": function["description"],
        "inputSchema": function["parameters"],
    }


if __name__ == "__main__":
    case_id, setup_name, file = sys.argv[1:]
    serve(
        Ticket(next(c for c in load_cases() if c.id == case_id), next(s for s in SETUPS if s.name == setup_name)),
        Path(file),
        sys.stdin,
        sys.stdout,
    )
