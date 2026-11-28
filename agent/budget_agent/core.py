"""The agent loop: Claude decides which tools to call; we execute them against our APIs.

A manual loop (rather than the SDK's beta tool runner) because we need to collect
proposals produced by tools and return the full, unmodified content blocks so the
assistant service can persist the conversation. Thinking blocks must be passed back
unchanged on later turns, so blocks are stored exactly as the API returned them.
"""
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .prompts import system_prompt
from .tools import TOOL_DEFINITIONS, ToolContext, execute

log = logging.getLogger("budget_agent")

MODEL = os.environ.get("AGENT_MODEL", "anthropic.claude-opus-5-5")
FALLBACK_MODEL = os.environ.get("AGENT_FALLBACK_MODEL", "anthropic.claude-opus-4-8")
EFFORT = os.environ.get("AGENT_EFFORT", "medium")
MAX_TOOL_ROUNDS = 8


class LLM(Protocol):
    def create(self, *, model: str, system: str, messages: list[dict], tools: list[dict]) -> Any: ...


class BedrockLLM:
    """Claude on Amazon Bedrock. Credentials come from the default AWS chain
    (EC2 instance role, AgentCore execution role, or env vars locally)."""

    def __init__(self, region: str | None = None) -> None:
        from anthropic import AnthropicBedrockMantle

        self.client = AnthropicBedrockMantle(aws_region=region or os.environ.get("AWS_REGION", "us-east-1"),
                                             timeout=120.0)

    def create(self, *, model: str, system: str, messages: list[dict], tools: list[dict]):
        kwargs = {}
        if model == MODEL:  # effort/adaptive thinking settings are tuned for the primary model
            kwargs = {"thinking": {"type": "adaptive"}, "output_config": {"effort": EFFORT}}
        return self.client.messages.create(model=model, max_tokens=16000, system=system,
                                           messages=messages, tools=tools, **kwargs)


@dataclass
class AgentResult:
    messages: list[dict]          # full conversation including this turn (store and send back next time)
    reply: str                    # final assistant text for display
    proposals: list[dict] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)
    stop_reason: str | None = None
    model: str | None = None


def _blocks(content) -> list[dict]:
    """API content blocks -> plain dicts (JSON-serialisable, safe to persist and resend)."""
    out = []
    for block in content:
        out.append(block if isinstance(block, dict) else block.model_dump(mode="json", exclude_none=True))
    return out


def _text(blocks: list[dict]) -> str:
    return "\n\n".join(b["text"] for b in blocks if b.get("type") == "text" and b.get("text")).strip()


def run_agent(history: list[dict], user_message: str, *, user_token: str, api_base_url: str,
              llm: LLM | None = None, http: httpx.Client | None = None) -> AgentResult:
    llm = llm or BedrockLLM()
    messages = list(history) + [{"role": "user", "content": user_message}]
    ctx = ToolContext(api_base_url=api_base_url, user_token=user_token, http=http)
    system = system_prompt()
    model = MODEL
    try:
        for _ in range(MAX_TOOL_ROUNDS):
            response = llm.create(model=model, system=system, messages=messages, tools=TOOL_DEFINITIONS)

            if response.stop_reason == "refusal" and model != FALLBACK_MODEL:
                # Bedrock has no server-side fallback; retry this request once on the fallback model.
                log.warning("primary model declined (%s); retrying on %s",
                            getattr(response, "stop_details", None), FALLBACK_MODEL)
                model = FALLBACK_MODEL
                continue

            blocks = _blocks(response.content)
            messages.append({"role": "assistant", "content": blocks})

            if response.stop_reason == "refusal":
                return AgentResult(messages, "Sorry, I can't help with that request. I can help you look at "
                                   "your budget, spending, upcoming bills or how you compare with peers.",
                                   ctx.proposals, ctx.calls, "refusal", model)
            if response.stop_reason == "pause_turn":
                continue
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                return AgentResult(messages, _text(blocks) or "(no reply)", ctx.proposals, ctx.calls,
                                   response.stop_reason, model)

            results = []
            for tu in tool_uses:  # all results go back together in one user message
                try:
                    results.append({"type": "tool_result", "tool_use_id": tu["id"],
                                    "content": execute(ctx, tu["name"], tu.get("input") or {})})
                except httpx.HTTPStatusError as exc:
                    results.append({"type": "tool_result", "tool_use_id": tu["id"], "is_error": True,
                                    "content": f"API error {exc.response.status_code}: {exc.response.text[:300]}"})
                except Exception as exc:  # report to the model so it can recover or explain
                    log.exception("tool %s failed", tu["name"])
                    results.append({"type": "tool_result", "tool_use_id": tu["id"], "is_error": True,
                                    "content": f"Tool failed: {exc}"})
            messages.append({"role": "user", "content": results})

        return AgentResult(messages, "I ran out of steps working on that. Could you narrow the question?",
                           ctx.proposals, ctx.calls, "max_rounds", model)
    finally:
        if http is None:
            ctx.close()
