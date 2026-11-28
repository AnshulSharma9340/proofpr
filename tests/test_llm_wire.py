"""The real LLM class against a local mock of the Messages API (SSE streaming).

Proves the request ProofPR sends is accepted by the SDK and carries what we intend
(fallbacks, effort, adaptive thinking, caching, eager tool streaming), and that a streamed
tool call drives the agent loop to completion. No API key, no network.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import anthropic

from proofpr.harness.guardrails import Budget
from proofpr.harness.llm import LLM
from proofpr.harness.loop import Agent
from proofpr.harness.tools import Tool, obj
from proofpr.harness.trace import Trace


def _sse(events: list[dict]) -> bytes:
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events)


def _tool_call_stream(tool: str, args: dict) -> bytes:
    return _sse([
        {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                                              "content": [], "stop_reason": None, "stop_sequence": None,
                                              "usage": {"input_tokens": 1200, "output_tokens": 1, "cache_read_input_tokens": 800,
                                                        "cache_creation_input_tokens": 0}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Plan: finish."}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": tool, "input": {}}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)[:7]}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": json.dumps(args)[7:]}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 50}},
        {"type": "message_stop"},
    ])


class _Mock(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        _Mock.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
        # First turn: a normal tool call. Second turn: finish.
        if len(body["messages"]) == 1:
            payload = _tool_call_stream("echo", {"text": "hello sandbox"})
        else:
            payload = _tool_call_stream("finish", {"summary": "all checks done"})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("request-id", "req_mock")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


def test_llm_request_shape_and_streamed_tool_call(tmp_path: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Mock)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = anthropic.Anthropic(api_key="test-key", base_url=f"http://127.0.0.1:{server.server_port}", max_retries=0)
        budget = Budget(5.0)
        llm = LLM(budget, Trace(tmp_path / "trace.jsonl"), effort="high", client=client)
        agent = Agent("tester", "system prompt", [], llm, Trace(tmp_path / "trace.jsonl"))
        agent.tools = [
            Tool("echo", "echo", obj({"text": {"type": "string"}}, ["text"]), lambda inp: "echo: " + inp["text"]),
            Tool("finish", "done", obj({"summary": {"type": "string"}}, ["summary"]),
                 lambda inp: (agent.finish(inp["summary"]), "Done.")[1]),
        ]
        result = agent.run("Test this app.")
    finally:
        server.shutdown()

    assert result.status == "done" and result.result == "all checks done"
    # The second request replays the first turn exactly: thinking (with signature), tool_use, then our tool_result.
    second = _Mock.requests[-1]["body"]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    blocks = second[1]["content"]
    assert blocks[0]["type"] == "thinking" and blocks[0]["signature"] == "sig"
    assert blocks[1] == {"type": "tool_use", "id": "toolu_1", "name": "echo", "input": {"text": "hello sandbox"}} or \
        (blocks[1]["type"] == "tool_use" and blocks[1]["input"] == {"text": "hello sandbox"})
    assert second[2]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1", "content": "echo: hello sandbox"}
    req = _Mock.requests[-1]
    body = req["body"]
    assert req["path"].startswith("/v1/messages")
    assert body["model"] == "claude-opus-5-5" and body["stream"] is True
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req["headers"].get("anthropic-beta", "")
    assert body["output_config"] == {"effort": "high"}
    assert body["thinking"]["type"] == "adaptive"
    assert body["cache_control"] == {"type": "ephemeral"}
    assert body["tools"][0]["eager_input_streaming"] is True
    assert body["max_tokens"] == 64000
    # two calls, each: 1200 input * $4 + 50 output * $20 + 800 cache reads * $0.20, per million (final usage wins)
    assert abs(budget.spent_usd - 2 * (1200 * 4 + 50 * 20 + 800 * 0.2) / 1e6) < 1e-9
    trace = [json.loads(line) for line in (tmp_path / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    call = next(e for e in trace if e["kind"] == "model_call")
    assert call["thinking"] == ["Plan: finish."] and call["request_id"] == "req_mock"
