"""
Agent loop — uses the Anthropic messages API with tool use.
Single-file implementation (no LangGraph dep) to keep the deploy light.
Loop: model -> tool_use -> tool_result -> ... -> final text.
"""

from __future__ import annotations

import json
import time
from typing import Any

import anthropic
from opentelemetry import trace

from src.agent.prompts import SYSTEM_PROMPT
from src.agent.tools import TOOL_REGISTRY, TOOL_SCHEMAS
from src.config import AGENT_MAX_STEPS, AGENT_MAX_TOKENS, AGENT_MODEL, ANTHROPIC_API_KEY
from src.observability.logger import LogTimer, get_logger
from src.observability.metrics import AGENT_LATENCY, AGENT_REQUESTS, AGENT_TOKENS

log = get_logger(__name__)
tracer = trace.get_tracer(__name__)


class Agent:
    def __init__(self, model: str = AGENT_MODEL, max_steps: int = AGENT_MAX_STEPS):
        if not ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY missing")
        self.client    = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        self.model     = model
        self.max_steps = max_steps

    def run(self, user_message: str, route: str = "chat") -> dict[str, Any]:
        started = time.perf_counter()
        with tracer.start_as_current_span(f"agent.run:{route}") as root_span:
            root_span.set_attribute("agent.model", self.model)
            root_span.set_attribute("agent.route", route)

            messages: list[dict[str, Any]] = [
                {"role": "user", "content": user_message},
            ]
            trace_of_steps: list[dict[str, Any]] = []

            try:
                for step in range(1, self.max_steps + 1):
                    with LogTimer(log, "agent.step", step=step):
                        resp = self.client.messages.create(
                            model=self.model,
                            max_tokens=AGENT_MAX_TOKENS,
                            system=SYSTEM_PROMPT,
                            tools=TOOL_SCHEMAS,
                            messages=messages,
                        )

                    AGENT_TOKENS.labels(kind="input").inc(resp.usage.input_tokens)
                    AGENT_TOKENS.labels(kind="output").inc(resp.usage.output_tokens)

                    messages.append({"role": "assistant", "content": resp.content})
                    step_record: dict[str, Any] = {
                        "step":  step,
                        "stop_reason": resp.stop_reason,
                        "tool_calls":  [],
                    }

                    if resp.stop_reason == "end_turn":
                        final_text = "".join(
                            block.text for block in resp.content
                            if block.type == "text"
                        )
                        step_record["final_text"] = final_text
                        trace_of_steps.append(step_record)
                        AGENT_REQUESTS.labels(route=route, status="ok").inc()
                        return self._finalize(root_span, route, started,
                                              final_text, trace_of_steps)

                    if resp.stop_reason != "tool_use":
                        log.warning("agent.unexpected_stop",
                                    extra={"stop_reason": resp.stop_reason})
                        break

                    # Execute all tool_use blocks and append tool_result blocks
                    tool_results: list[dict[str, Any]] = []
                    for block in resp.content:
                        if block.type != "tool_use":
                            continue
                        tool = TOOL_REGISTRY.get(block.name)
                        if tool is None:
                            result = {"error": f"unknown tool '{block.name}'"}
                        else:
                            result = tool(**block.input)
                        step_record["tool_calls"].append({
                            "name":   block.name,
                            "input":  block.input,
                            "result": result,
                        })
                        tool_results.append({
                            "type":        "tool_result",
                            "tool_use_id": block.id,
                            "content":     json.dumps(result, default=str),
                        })
                    messages.append({"role": "user", "content": tool_results})
                    trace_of_steps.append(step_record)

                # Hit max steps
                AGENT_REQUESTS.labels(route=route, status="max_steps").inc()
                return self._finalize(root_span, route, started,
                                      "Agent hit max steps without finishing.",
                                      trace_of_steps)
            except Exception as exc:
                AGENT_REQUESTS.labels(route=route, status="err").inc()
                root_span.record_exception(exc)
                log.error("agent.error", extra={"error": str(exc)}, exc_info=True)
                return self._finalize(root_span, route, started,
                                      f"Agent error: {exc}", trace_of_steps)

    def _finalize(self, span, route: str, started: float,
                  final_text: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        dt = time.perf_counter() - started
        AGENT_LATENCY.labels(route=route).observe(dt)
        span.set_attribute("agent.n_steps",     len(steps))
        span.set_attribute("agent.latency_ms",  dt * 1000)
        import json
        # Ensure all values are JSON-serializable (converts numpy types etc)
        steps_clean = json.loads(json.dumps(steps, default=str))
        return {
            "answer":     final_text,
            "n_steps":    int(len(steps)),
            "latency_ms": float(round(dt * 1000, 2)),
            "steps":      steps_clean,
        }
