# Budget Copilot agent

The agent is Claude (Claude Opus 5.5 on Amazon Bedrock) running a tool-use loop. Its tools are
the app's own REST APIs, called **as the signed-in user** (their JWT is forwarded), so the agent
gets the same access control as the web UI and can only read or propose. It never writes.

| File | Purpose |
|---|---|
| `budget_agent/core.py` | The agent loop: call Claude, run requested tools, feed results back, collect proposals |
| `budget_agent/tools.py` | Tool schemas and their HTTP implementations |
| `budget_agent/prompts.py` | System prompt (role, how to use tools, boundaries) |
| `budget_agent/mock.py` | Scripted stand-in for Claude, used in tests and `ASSISTANT_MODE=mock` |
| `agentcore_app.py` | Amazon Bedrock AgentCore Runtime entrypoint |

The same `budget_agent` package runs in two places:

- **`ASSISTANT_MODE=local`**: inside the assistant-svc pod on Kubernetes (simplest; needs the
  EC2 instance role to allow Bedrock model invocation).
- **`ASSISTANT_MODE=agentcore`**: as a managed AgentCore Runtime. assistant-svc invokes it with
  `bedrock-agentcore:InvokeAgentRuntime`, passing conversation history and the user's token. The
  runtime is stateless; history lives in assistant-svc's database.

## Deploying to AgentCore Runtime

Prerequisites: AWS CLI credentials, Claude Opus 5.5 enabled in the Bedrock console for your region,
and the app already deployed and reachable at a public URL (the runtime calls back into it).
Prefer HTTPS for that URL (`deploy/k8s/optional/traefik-https.yaml`), because the user's token is
sent with every tool call.

```bash
cd agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt bedrock-agentcore-starter-toolkit

agentcore configure --entrypoint agentcore_app.py --requirements-file requirements.txt
agentcore launch --env API_BASE_URL=https://<your-host> --env AWS_REGION=us-east-1
agentcore invoke '{"message": "hello", "user_token": "<a JWT from /auth/login>", "history": []}'
```

`agentcore launch` prints the runtime ARN. Then switch the app over:

```bash
kubectl -n budget-copilot patch configmap app-config --type merge -p \
  '{"data":{"ASSISTANT_MODE":"agentcore","AGENTCORE_RUNTIME_ARN":"<arn>","AGENT_API_BASE_URL":"https://<your-host>"}}'
kubectl -n budget-copilot rollout restart deployment/assistant
```

The AgentCore execution role created by the toolkit needs permission to invoke the Claude
model in Bedrock. If calls fail with `AccessDenied`, the error message names the missing action.

## Configuration

| Env var | Default | |
|---|---|---|
| `AGENT_MODEL` | `anthropic.claude-opus-5-5` | Bedrock model ID |
| `AGENT_FALLBACK_MODEL` | `anthropic.claude-opus-4-8` | Retried once if the primary model declines a request |
| `AGENT_EFFORT` | `medium` | `low` / `medium` / `high`: trades depth of reasoning against latency and cost |
| `AWS_REGION` | `us-east-1` | |
