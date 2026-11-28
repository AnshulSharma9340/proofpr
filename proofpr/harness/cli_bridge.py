"""Claude Code CLI bridge: run ProofPR's agents through `claude -p` instead of an API key.

Our harness keeps the agent loop, tools, guardrails and trace. The CLI is used only as the
model: every turn returns a JSON object (enforced with --json-schema) listing the tool calls the
agent wants; the harness runs them in the sandbox and sends the results back on the same CLI
session (--resume).

Isolation: the CLI runs with no built-in tools (--tools ""), no MCP servers, plugins, hooks or
CLAUDE.md (--safe-mode, --strict-mcp-config), nothing that could ask for permission
(--permission-prompts none), in an empty working folder. It can only think and answer.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

from .guardrails import Budget
from .trace import Trace

PROTOCOL = """

# How you act (ProofPR harness protocol)

You do not run anything yourself. You act through ProofPR's tools by listing tool calls in your reply.
Every reply is a JSON object with:
- `thinking`: a short note of your reasoning for this step (1-4 sentences);
- `tool_calls`: the tools to run now, in order, each `{"name": ..., "input": {...}}`. Several independent calls
  in one reply are fine. The harness runs them in the ProofPR sandbox and sends you every result in the next
  message, in the same order.
When your task is complete, call your finishing tool (it is listed below). Never stop with an empty
`tool_calls` while work remains.

# Tools

"""


def _tools_text(tools: list[dict]) -> str:
    parts = []
    for t in tools:
        parts.append(f"## {t['name']}\n{t['description']}\nInput JSON schema: {json.dumps(t['input_schema'])}")
    return "\n\n".join(parts)


def _schema(tools: list[dict]) -> dict:
    return {
        "type": "object",
        "properties": {
            "thinking": {"type": "string"},
            "tool_calls": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "enum": [t["name"] for t in tools]},
                        "input": {"type": "object"},
                    },
                    "required": ["name", "input"],
                },
            },
        },
        "required": ["tool_calls"],
    }


def _render_user(content: Any) -> str:
    """A user turn (the task, a nudge, or tool results) as text for the CLI."""
    if isinstance(content, str):
        return content
    lines = []
    for i, block in enumerate(content, 1):
        if block.get("type") == "tool_result":
            status = "ERROR" if block.get("is_error") else "OK"
            lines.append(f"### Result {i} ({status})\n{block.get('content', '')}")
        elif block.get("type") == "text":
            lines.append(block.get("text", ""))
    return "\n\n".join(lines)


class ClaudeCliError(RuntimeError):
    pass


def _declined(out: dict) -> bool:
    """A safety classifier declined the turn (as opposed to a technical error)."""
    if out.get("stop_reason") == "refusal":
        return True
    if not out.get("is_error"):
        return False
    text = str(out.get("result") or "").lower()
    return any(w in text for w in ("safeguard", "refus", "usage policy", "/legal/aup"))


class ClaudeCliLLM:
    """Drop-in replacement for harness.llm.LLM that talks to the Claude Code CLI."""

    # When a safety classifier declines a turn (security testing can look like an attack), the same turn
    # is retried on these models, in order, on the same session.
    FALLBACK_MODELS = ("claude-opus-4-8", "sonnet")

    def __init__(self, budget: Budget, trace: Trace, effort: str = "high", model: str = "opus",
                 workdir: Path | None = None, timeout: int = 900):
        exe = shutil.which("claude")
        if not exe:
            raise ClaudeCliError("The `claude` CLI is not on PATH.")
        self.exe = exe
        self.budget = budget
        self.trace = trace
        self.effort = effort
        self.model = model
        self.timeout = timeout
        self.workdir = Path(tempfile.mkdtemp(prefix="proofpr-cli-")) if workdir is None else workdir
        self.workdir.mkdir(parents=True, exist_ok=True)
        self._sessions: dict[int, dict] = {}

    def call(self, *, agent: str, system: str, messages: list, tools: list[dict]) -> Any:
        self.budget.check()
        key = id(messages)
        state = self._sessions.get(key)
        if state is None:
            state = {"messages": messages, "session": str(uuid.uuid4()), "sent": 0, "started": False}
            self._sessions[key] = state
            prompt_file = self.workdir / f"{state['session']}.system.md"
            prompt_file.write_text(system + PROTOCOL + _tools_text(tools), encoding="utf-8")
            state["prompt_file"] = prompt_file
        new_user_turns = [m for m in messages[state["sent"]:] if m["role"] == "user"]
        prompt = "\n\n".join(_render_user(m["content"]) for m in new_user_turns)
        state["sent"] = len(messages)

        started = time.time()
        usd = 0.0
        # Sticky fallback: once a session's turns trip the safety classifier, keep it on the fallback
        # model instead of paying for a declined attempt plus a rerun on every later turn.
        first = state.get("model", self.model)
        chain = [first] + [m for m in (self.model, *self.FALLBACK_MODELS) if m != first and
                           (m in self.FALLBACK_MODELS)]
        for model in chain:
            args = [self.exe, "-p", "--tools", "", "--safe-mode", "--strict-mcp-config", "--permission-prompts", "none",
                    "--model", model, "--effort", self.effort, "--output-format", "json",
                    "--json-schema", json.dumps(_schema(tools))]
            if state["started"]:
                args += ["--resume", state["session"]]
            else:
                args += ["--session-id", state["session"], "--system-prompt-file", str(state["prompt_file"])]
            out = self._run(args, prompt)
            usd += float(out.get("total_cost_usd") or 0)
            if out.get("is_error") is False:
                state["started"] = True
            if not _declined(out):
                if out.get("safety_stops") and "model" not in state:
                    state["model"] = self.FALLBACK_MODELS[0]
                    self.trace.write("sticky_fallback", agent=agent, model=state["model"])
                elif model != self.model:
                    state["model"] = model
                break
            self.trace.write("model_declined", agent=agent, model=model, detail=str(out.get("result"))[:300])
            if not state["started"]:  # the session never began: start the fallback on a fresh one
                state["session"] = str(uuid.uuid4())

        self.budget.add(usd)
        structured = out.get("structured_output")
        if out.get("is_error") or out.get("subtype") not in (None, "success"):
            if _declined(out):
                return self._message([], "refusal", out, agent, usd, started, "")
            raise ClaudeCliError(f"claude CLI error: {out.get('subtype')}: {str(out.get('result'))[:500]}")
        calls = (structured or {}).get("tool_calls") or []
        thinking = (structured or {}).get("thinking") or ""
        text = "" if structured else str(out.get("result") or "")
        blocks = []
        if thinking:
            blocks.append(NS(type="thinking", thinking=thinking))
        if text:
            blocks.append(NS(type="text", text=text))
        for c in calls:
            blocks.append(NS(type="tool_use", id=f"toolu_cli_{uuid.uuid4().hex[:12]}", name=c.get("name"),
                             input=c.get("input") if isinstance(c.get("input"), dict) else {}))
        return self._message(blocks, "tool_use" if calls else "end_turn", out, agent, usd, started, thinking)

    def _run(self, args: list[str], prompt: str) -> dict:
        for attempt in range(3):
            proc = subprocess.run(args, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                  cwd=self.workdir, timeout=self.timeout)
            raw = proc.stdout.strip()
            try:
                return json.loads(raw.splitlines()[-1] if raw else "{}")
            except (json.JSONDecodeError, IndexError):
                err = (proc.stderr or raw)[-800:]
                if attempt == 2:
                    raise ClaudeCliError(f"claude CLI returned no JSON (exit {proc.returncode}): {err}")
                time.sleep(5 * (attempt + 1))  # transient (rate limit, network): back off and retry
        return {}

    def _message(self, blocks: list, stop_reason: str, out: dict, agent: str, usd: float, started: float, thinking: str):
        usage = out.get("usage") or {}
        u = NS(input_tokens=usage.get("input_tokens", 0), output_tokens=usage.get("output_tokens", 0),
               cache_read_input_tokens=usage.get("cache_read_input_tokens", 0),
               cache_creation_input_tokens=usage.get("cache_creation_input_tokens", 0))
        models = list((out.get("modelUsage") or {}).keys())
        self.trace.write(
            "model_call", agent=agent, model=",".join(models) or self.model, via="claude-cli",
            stop_reason=stop_reason, input_tokens=u.input_tokens, output_tokens=u.output_tokens,
            cache_read_tokens=u.cache_read_input_tokens, cache_write_tokens=u.cache_creation_input_tokens,
            cost_usd=round(usd, 5), total_spent_usd=round(self.budget.spent_usd, 4),
            seconds=round(time.time() - started, 2), thinking=[thinking] if thinking else [],
            text=[b.text for b in blocks if b.type == "text"], request_id=out.get("session_id"),
            safety_stops=out.get("safety_stops"),
        )
        return NS(content=blocks, stop_reason=stop_reason, model=models[0] if models else self.model, usage=u,
                  stop_details=NS(category=None, explanation=str(out.get("result"))[:300]) if stop_reason == "refusal" else None)
