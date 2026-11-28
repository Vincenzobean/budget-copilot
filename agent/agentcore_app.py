"""Amazon Bedrock AgentCore Runtime entrypoint.

Deploy with the AgentCore starter toolkit (see agent/README.md):
    agentcore configure --entrypoint agentcore_app.py --requirements-file requirements.txt
    agentcore launch

The runtime is stateless: assistant-svc owns conversation history and sends it with each
invocation, together with the user's JWT so tool calls act as that user (and are subject
to the same access control as the web app).
"""
import os

from bedrock_agentcore.runtime import BedrockAgentCoreApp

from budget_agent import run_agent

app = BedrockAgentCoreApp()
API_BASE_URL = os.environ.get("API_BASE_URL", "")


@app.entrypoint
def invoke(payload: dict) -> dict:
    result = run_agent(
        payload.get("history", []),
        payload["message"],
        user_token=payload["user_token"],
        api_base_url=payload.get("api_base_url") or API_BASE_URL,
    )
    return {
        "messages": result.messages,
        "reply": result.reply,
        "proposals": result.proposals,
        "tool_calls": result.tool_calls,
        "stop_reason": result.stop_reason,
        "model": result.model,
    }


if __name__ == "__main__":
    app.run()
