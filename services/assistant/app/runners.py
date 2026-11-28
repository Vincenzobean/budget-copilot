"""Ways to run the agent, selected by ASSISTANT_MODE:

  mock      - scripted LLM, real tool calls (offline dev, CI, load tests). No AWS needed.
  local     - agent loop runs inside this pod, calling Claude on Bedrock directly.
  agentcore - agent runs on Amazon Bedrock AgentCore Runtime; we invoke it with boto3.
"""
import json
import uuid
from collections.abc import Callable

from budgetcommon.settings import env

Runner = Callable[[list[dict], str, str], dict]  # (history, message, user_token) -> result dict


def _result_dict(r) -> dict:
    return {"messages": r.messages, "reply": r.reply, "proposals": r.proposals,
            "tool_calls": r.tool_calls, "stop_reason": r.stop_reason, "model": r.model}


def make_inprocess_runner(llm=None, http=None, api_base_url: str | None = None) -> Runner:
    from budget_agent import run_agent

    base = api_base_url or env("API_BASE_URL", "http://gateway")

    def run(history: list[dict], message: str, token: str) -> dict:
        return _result_dict(run_agent(history, message, user_token=token, api_base_url=base,
                                      llm=llm, http=http))
    return run


def make_agentcore_runner() -> Runner:
    import boto3

    arn = env("AGENTCORE_RUNTIME_ARN")
    if not arn:
        raise RuntimeError("ASSISTANT_MODE=agentcore requires AGENTCORE_RUNTIME_ARN")
    client = boto3.client("bedrock-agentcore", region_name=env("AWS_REGION", "us-east-1"))
    public_api = env("AGENT_API_BASE_URL")  # URL the AgentCore runtime uses to reach our gateway

    def run(history: list[dict], message: str, token: str) -> dict:
        payload = {"history": history, "message": message, "user_token": token}
        if public_api:
            payload["api_base_url"] = public_api
        response = client.invoke_agent_runtime(
            agentRuntimeArn=arn,
            runtimeSessionId=f"budget-copilot-{uuid.uuid4().hex}",  # must be >= 33 chars
            payload=json.dumps(payload).encode(),
        )
        return json.loads(response["response"].read())
    return run


def runner_from_env() -> tuple[str, Runner]:
    mode = env("ASSISTANT_MODE", "mock")
    if mode == "agentcore":
        return mode, make_agentcore_runner()
    if mode == "local":
        return mode, make_inprocess_runner()
    from budget_agent.mock import ScriptedLLM
    return "mock", make_inprocess_runner(llm=ScriptedLLM())
