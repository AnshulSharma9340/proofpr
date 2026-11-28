"""The agent loop: our own harness on the Claude Messages API.

Send the task -> Claude asks for tools -> the harness validates, runs and
returns them -> repeat until the agent calls its finishing tool, refuses,
or the spending cap is reached.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from .guardrails import LoopDetected, LoopDetector
from .llm import LLM
from .tools import Tool, ToolError, validate
from .trace import Trace

MAX_TOOL_OUTPUT_CHARS = 60_000


@dataclass
class AgentResult:
    status: str  # done | refused | no_finish | loop
    result: Any = None
    detail: str = ""
    turns: int = 0


@dataclass
class Agent:
    name: str
    system: str
    tools: list[Tool]
    llm: LLM
    trace: Trace
    finish_tool: str = "finish"
    _finished: bool = field(default=False, init=False)
    _result: Any = field(default=None, init=False)

    def finish(self, result: Any) -> None:
        """Called by a finishing tool's handler."""
        self._finished = True
        self._result = result

    def run(self, task: str) -> AgentResult:
        tools_by_name = {t.name: t for t in self.tools}
        specs = [t.spec() for t in self.tools]
        messages: list[dict] = [{"role": "user", "content": task}]
        detector = LoopDetector()
        nudges = 0
        turns = 0
        self.trace.write("agent_start", agent=self.name, task=task)

        while True:
            turns += 1
            message = self.llm.call(agent=self.name, system=self.system, messages=messages, tools=specs)
            messages.append({"role": "assistant", "content": message.content})

            if message.stop_reason == "refusal":
                details = getattr(message, "stop_details", None)
                detail = f"{getattr(details, 'category', None)}: {getattr(details, 'explanation', '')}"
                self.trace.write("agent_end", agent=self.name, status="refused", detail=detail)
                return AgentResult("refused", detail=detail, turns=turns)

            tool_uses = [b for b in message.content if b.type == "tool_use"]
            if not tool_uses:
                if message.stop_reason == "pause_turn":
                    continue
                nudges += 1
                if nudges > 2:
                    self.trace.write("agent_end", agent=self.name, status="no_finish")
                    text = " ".join(b.text for b in message.content if b.type == "text")
                    return AgentResult("no_finish", detail=text, turns=turns)
                messages.append({
                    "role": "user",
                    "content": f"Continue the task. When it is complete, call the `{self.finish_tool}` tool.",
                })
                continue

            cut_off = message.stop_reason == "max_tokens"
            results = []
            for tu in tool_uses:
                try:
                    results.append(self._run_tool(tu, tools_by_name, detector, cut_off))
                except LoopDetected as e:
                    self.trace.write("agent_end", agent=self.name, status="loop", detail=str(e))
                    return AgentResult("loop", detail=str(e), turns=turns)
            messages.append({"role": "user", "content": results})

            if self._finished:
                self.trace.write("agent_end", agent=self.name, status="done", turns=turns)
                return AgentResult("done", result=self._result, turns=turns)

    def _run_tool(self, tu: Any, tools_by_name: dict, detector: LoopDetector, cut_off: bool) -> dict:
        started = time.time()
        tool = tools_by_name.get(tu.name)
        tool_input = tu.input if isinstance(tu.input, dict) else {}
        is_error = False

        if cut_off:
            output, is_error = "Your output was cut off before this call was complete. Send it again, smaller.", True
        elif tool is None:
            output, is_error = f"Unknown tool `{tu.name}`.", True
        elif (err := validate(tool.schema, tool_input)) is not None:
            output, is_error = f"Invalid input: {err}. Fix the input and call again.", True
        else:
            note = detector.observe(tu.name, tool_input)
            try:
                output = tool.handler(tool_input)
            except ToolError as e:
                output, is_error = f"Error: {e}", True
            except Exception as e:  # a bug in a tool must not kill the scan
                output, is_error = f"Tool crashed: {type(e).__name__}: {e}", True
            if note:
                output = f"{output}\n\n{note}"

        output = _shorten(str(output))
        self.trace.write(
            "tool_call",
            agent=self.name,
            tool=tu.name,
            input=_preview(tool_input),
            output=output[:4000],
            is_error=is_error,
            seconds=round(time.time() - started, 2),
        )
        result = {"type": "tool_result", "tool_use_id": tu.id, "content": output}
        if is_error:
            result["is_error"] = True
        return result


def _shorten(text: str) -> str:
    if len(text) <= MAX_TOOL_OUTPUT_CHARS:
        return text
    half = MAX_TOOL_OUTPUT_CHARS // 2
    return (
        text[:half]
        + f"\n\n[... {len(text) - MAX_TOOL_OUTPUT_CHARS} characters omitted by the harness ...]\n\n"
        + text[-half:]
    )


def _preview(value: Any) -> Any:
    text = json.dumps(value, default=str)
    return value if len(text) <= 4000 else text[:4000] + "..."
