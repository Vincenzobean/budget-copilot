# Budget Copilot: Final Project Report

## 1. Overview

Budget Copilot is a budgeting assistant that behaves more like an advisor than an expense tracker.
Users record income and expenses, set monthly category budgets and see a 30/60/90-day cash-flow
projection. A Claude-powered agent (running on Amazon Bedrock / AgentCore) reacts to surprise expenses
by proposing a rebalanced budget, and suggests how to use any surplus. A benchmarking service
compares the user's spending with similar U.S. households, by age, region and occupation, using
Bureau of Labor Statistics Consumer Expenditure Survey data.

> Note on the AI model. The agent is built and tested for Claude on Amazon Bedrock, but the AWS
> deployment runs it in mock mode: my AWS account is on the Free plan, which doesn't allow calls to
> Claude or any other large model. Using a real model would have meant upgrading to a paid plan.
> See [2.1](#21-ai-model-availability-on-the-aws-free-plan).

### How it meets the requirements

| Requirement | Where |
|---|---|
| Multiple services with multiple endpoints + a consuming app (REST + event streaming) | 6 FastAPI services, 42 operations; React SPA; Kafka topics `transactions` and `usage-events` |
| Containerized deployment on a cloud platform | Docker images in Amazon ECR, running on k3s on EC2 |
| Access control on endpoints | JWT on every non-public endpoint; owner checks (other users' data returns 404); admin-only `/admin/*`, `/auth/users/count`, `/benchmark/refresh` |
| Usage statistics per endpoint via an admin endpoint | Shared middleware → Kafka → admin-svc → `GET /admin/stats` (count, 4xx/5xx, avg/p50/p95/p99/max per endpoint) |
| Extra: Kubernetes | k3s: 12 pods, Deployments, StatefulSets, Ingress, HPA autoscaling |
| Extra: containerized storage | PostgreSQL (database per service) and Kafka as StatefulSets with persistent volumes |
| Extra: event streaming | Kafka (KRaft): CQRS read model in budget-svc; usage telemetry pipeline |
| Extra: ML / agent-based service | Agent with 7 tools that call our own APIs, built for Claude Opus 5.5 on Bedrock / AgentCore. Runs in mock mode on AWS because of the Free plan ([2.1](#21-ai-model-availability-on-the-aws-free-plan)) |
| Extra: testing & monitoring frameworks | pytest (60+ tests), end-to-end smoke test, Locust load tests, built-in usage monitoring |

## 2. Architecture

*(Diagram: see the README's Mermaid chart. Export it as an image for the slides.)*

All traffic enters through a single gateway: a Traefik ingress on Kubernetes (nginx in docker
compose) that routes requests to the right service by path prefix. Each service has its own Postgres
database, six in total. Services never share tables; they talk to each other only over REST or Kafka.

The budget service keeps an event-driven read model (CQRS). The transactions service publishes every
create, update and delete, and the budget service consumes those events into per-category monthly
totals. As a result, `/budgets/status`, the most frequent call, needs no cross-service request. Events
carry ids, and the consumer records processed ids in the same database transaction, so redelivered
events are ignored.

Usage telemetry works the same way. Pure ASGI middleware in every service measures each request and
publishes it to the `usage-events` topic. The admin service aggregates these in memory into per-minute
latency histograms, flushing every 2 seconds, so it stays cheap at hundreds of requests per second and
can still estimate percentiles.

The assistant service stores conversations and invokes the agent, either in-process or on AgentCore
Runtime. The agent's tools are the public REST APIs, called with the *user's own JWT*, so it inherits
exactly the user's permissions. It can read and propose, but never write: applying a plan is a button
press by the user.

### 2.1 AI model availability on the AWS Free plan

The agent was designed for Claude Opus 5.5 on Amazon Bedrock and works with it in local testing (the
tool loop, prompts and the AgentCore entrypoint are all in `agent/`). On the deployed system I couldn't
use Claude or any other large model, because my AWS account is on the Free plan. I checked every
option:

| Models | Result on my Free-plan account |
|---|---|
| Claude (Anthropic), GPT-5.6 (OpenAI) | Blocked: "model is not available for this account" |
| Amazon Nova, Mistral, Llama, Qwen, gpt-oss and 40+ others | Listed as available, but the usage quota is 0 tokens per minute and can't be raised; every call is throttled |
| AI21 Jamba | 3,000 tokens per minute, which is less than one agent turn (the instructions and tool definitions alone are about that size) |

Getting a real model would have required upgrading to a paid AWS plan. I chose not to for this
project, so the deployment runs the assistant with `ASSISTANT_MODE=mock`. In mock mode the same agent
loop runs, and it calls the same tools over the same REST APIs with the user's token, including the
rebalance proposal and the "Apply this plan" flow. Only the language model is replaced by a scripted
one, so replies are fixed templates (they start with "(mock)") rather than generated text.

Everything except the wording of the replies (services, Kafka, access control, usage stats, the
rebalance flow) is the same as it would be with Claude. Switching to Claude after a plan upgrade is a
configuration change (`ASSISTANT_MODE=local`) plus restarting the assistant, with no code changes or
redeploy.

## 3. Screenshots

| | |
|---|---|
| ![Login](img/01-login.png) Sign in / register: profile fields (age, region, occupation, household size) only drive peer comparisons. | ![Dashboard](img/02-dashboard.png) Dashboard: income, spending, money left, budget bars (red = over), spending chart and cash-flow projection with upcoming bills. |
| ![Transactions](img/03-transactions.png) Transactions: add one-off or recurring items, CSV import. | ![Budgets](img/04-budgets.png) Budgets: monthly limits per category, with the history of applied rebalances. |
| ![Compare](img/05-compare.png) Compare: your monthly spending against BLS peer groups, size-adjusted, with the largest differences called out. | ![Copilot](img/06-copilot-rebalance.png) Copilot: after a $600 car repair, the agent proposes a rebalance plan as a card. |
| ![Applied](img/07-copilot-applied.png) Apply: one click writes the new limits through budget-svc. | ![Admin](img/08-admin-usage-stats.png) Admin usage stats: per-endpoint counts, errors and latency percentiles from Kafka telemetry. |

The Copilot screenshots from the AWS deployment show mock-mode replies (see
[2.1](#21-ai-model-availability-on-the-aws-free-plan)): the plan card and Apply flow are real, but the
reply text is scripted.

## 4. Performance report

### Method

Locust (`loadtest/`) simulates signed-in users. Each user loops over a weighted mix of actions, with
0.5–1.5 s of think time between them. For every 14 actions, a user checks budget status 5 times, lists
transactions 3 times, adds a transaction 3 times, and requests the projection, the peer comparison and
the profile once each.

Users are pre-registered, so bcrypt sign-up cost doesn't distort the steady-state numbers. Each load
level runs for a fixed time after ramp-up. The test compares 1 replica vs 3 replicas of the
transactions, budget and auth services, with the autoscaler disabled. The AI chat endpoint is excluded,
because its latency (~3–15 s) is dominated by the LLM.

### Results on AWS (k3s on one EC2 m7i-flex.large: 2 vCPU, 8 GiB; 60 s per level)

Locust ran from my laptop over a home internet connection, so these numbers include the network round
trip (about 40–80 ms) and its jitter.

| Run | Users | Requests | Failures | Req/s | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 replica | 10 | 518 | 0 | 9.0 | 82 | 180 | 250 |
| 1 replica | 25 | 1,235 | 0 | 21.1 | 140 | 350 | 490 |
| 1 replica | 50 | 2,317 | 0 | 40.3 | 78 | 1000 | 1500 |
| 1 replica | 100 | 4,457 | 0 | 83.0 | 82 | 1000 | 1700 |
| 1 replica | 200 | 8,020 | 0 | 157.3 | 180 | 770 | 1300 |
| 3 replicas | 10 | 529 | 0 | 9.0 | 89 | 190 | 540 |
| 3 replicas | 25 | 1,231 | 0 | 21.4 | 130 | 310 | 380 |
| 3 replicas | 50 | 2,080 | 0 | 36.6 | 240 | 1100 | 1400 |
| 3 replicas | 100 | 4,623 | 0 | 83.4 | 84 | 870 | 1600 |
| 3 replicas | 200 | 6,797 | 2 | 135.0 | 410 | 1000 | 1300 |

![Latency vs users](perf/latency_vs_users.png)
![Throughput vs users](perf/throughput_vs_users.png)

Per-endpoint p95: [1 replica](perf/endpoints_aws-1-replica.png),
[3 replicas](perf/endpoints_aws-3-replicas.png).

#### Findings

The system handled 200 concurrent users with 0 failures on one replica: 8,020 requests in a minute,
157 req/s. Throughput grew almost linearly with users. With 0.5–1.5 s think time, 200 users can
generate at most about 200 req/s, so it reached about 80% of the demand.

On this 2-vCPU server, 3 replicas were *slower* than 1 at 200 users: 135 vs 157 req/s, and median
latency 410 vs 180 ms. A 60 s check at 200 users showed node CPU at 95%, spread evenly across the
transactions and budget replicas and Postgres. With only two cores, extra replicas just share the same
CPU and add context switching and memory overhead, plus more DB connections. Horizontal scaling only
helps when there is spare hardware to scale onto, so here the next step is more nodes or a larger
instance, not more pods on the same node.

This contrasts with the local test on Docker Desktop, which had more CPU cores. There, 3 replicas cut
median latency 3.3× at 100 users (table below). The same manifests behave very differently depending
on the hardware underneath, which is why the autoscaler's `maxReplicas` should match node capacity.

Server-side and client-side latency also differ. The admin usage stats (measured inside each service,
see the admin screenshot) show a p50 of 30 ms and a p95 of 377 ms across all 62,000 requests. The p50
of 80–180 ms seen by Locust is mostly internet round trip. The p95 jump at 50 users appears in both
runs and comes from network jitter, not the server.

The slowest endpoints are again the fan-out ones, `/budgets/projection` (server p95 716 ms) and
`/benchmark/compare` (473 ms). Each makes two upstream calls, so it multiplies load onto
transactions-svc and Postgres. The 2 failures (502 on `POST /tx`, 0.03%) happened during the 3-replica
run at 200 users: with the CPU saturated, the ingress briefly couldn't reach a backend in time.

Auth is CPU-bound by design. bcrypt sign-ups take a server-side p50 of about 1.7 s under load
(`POST /auth/register` in the admin stats), which is why the test pre-registers its users.

### Earlier results: local k3s in Docker Desktop (more CPU cores, 30 s per level)

| Run | Users | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---:|---:|---:|---:|---:|---:|
| 1 replica | 50 | 45.3 | 72 | 360 | 580 | 0 |
| 1 replica | 100 | 40.7 | 1300 | 4000 | 5200 | 0 |
| 3 replicas | 50 | 44.2 | 48 | 150 | 1000 | 0 |
| 3 replicas | 100 | 55.8 | 400 | 2100 | 4600 | 0 |

Locally, one replica saturated at 50 users (throughput flat, latency up 18×), and three replicas raised
throughput 37% and cut median latency 3.3×. That machine had cores to spare, which the 2-vCPU EC2
instance does not.

## 5. Security and trust

Passwords are hashed with bcrypt, and login takes the same time whether or not the email exists, so
response timing doesn't reveal which emails are registered. Tokens are HS256 JWTs with issuer and
expiry checks. The signing secret comes from a Kubernetes Secret, and services refuse to start outside
dev without one.

Access is checked at two levels. Row-level ownership checks mean another user's transaction or
conversation returns 404, not 403, so ids can't be probed. Admin endpoints use role-based access,
returning 401 without a token and 403 for normal users, and this is covered by tests.

The agent has its own guardrails. It can only read and propose, so applying a change needs an explicit
action from the user. Its tools run with the user's own token, and transaction text is treated as
data, not instructions. A per-user chat rate limit (20 per 10 minutes) caps LLM cost, and the system
prompt scopes it to budgeting guidance rather than investment advice.

Secrets are never stored in git (`.env` and `secrets.yaml` are ignored). Containers run as a non-root
user without privilege escalation, and HTTPS via Let's Encrypt is provided as an optional step.

There are known gaps. The JWT lives in `sessionStorage`, which is an XSS risk (an httpOnly cookie
would be better). There is no refresh-token rotation, all services share one Postgres superuser, and
login has no rate limiting.

## 6. Demo

See [demo-script.md](demo-script.md) for a 4-minute walkthrough.

## 7. Post-mortem

Details of each issue are in the [build log](build-log.md).

### What went well

The shared `budgetcommon` library (auth, telemetry, events and database access) kept six services
consistent with very little duplicated code. Event-driven budget totals made the busiest endpoint
independent of the transactions service. Testing on real k3s locally, before moving to AWS, caught
Kubernetes-only bugs early.

### What went wrong, and what I learned

*Unit tests passed, but every write failed in the real stack.* The Kafka client was called from a
worker thread with no event loop, and the tests used an in-memory fake. The end-to-end smoke test
caught it. A related issue is that the database commit and the Kafka publish are separate steps, so a
failed publish silently desynchronizes services. The proper fix is a transactional outbox.

*Multi-replica startup race.* Two replicas creating tables at once crashed each other. I fixed it with
retries and a Postgres advisory lock. Running one replica in docker compose hides this class of bug.

*Data honesty.* The first peer comparison compared one person with 2.5-person households, and used a
"personal insurance" category that meant something different. I fixed it with a household-size
adjustment and by dropping mismatched categories.

*Performance tuning by measurement.* Profiling found per-request thread hops and an extra database
round trip; fixing them gave 27% more throughput on one endpoint. A misconfigured autoscaler target was
also scaling out at idle.

*Cloud account limits are a requirement too.* I found out at deploy time that the AWS Free plan blocks
Claude and sets every other Bedrock model's quota to zero, so the deployed assistant had to run in mock
mode. Checking account quotas (`service-quotas`, `get-foundation-model-availability`) at the start
would have let me plan for a paid plan or a different model earlier.

*Scaling needs hardware.* Locally, 3 replicas cut latency 3.3×. On the 2-vCPU EC2 instance they made it
worse, because the node was already at 95% CPU. I had assumed more pods means more capacity, but that's
only true when the node has spare CPU.

*Tooling.* There were no schema migrations (Alembic would have saved a database reset), and Windows
path quirks with Docker cost time.

### What I'd do differently and future work

For reliability, I would add the outbox pattern for events, Alembic migrations and per-service database
credentials. To relieve the fan-out bottleneck, I would cache peer comparisons and collapse
`/tx/history` into one query. For monitoring, Prometheus/Grafana and distributed tracing
(OpenTelemetry) would build on the built-in usage stats. Finally, a multi-node cluster (EKS or extra
k3s agents) would let the system scale beyond one machine's CPU.

### Reflection

I spent about 10 hours on this project. What surprised me most, and was also the biggest struggle, was
getting the AWS components working. IAM permissions, firewall rules and model access took far more
effort than I expected.

If I did this project again, I would use a different cloud provider, such as DigitalOcean. I find AWS
confusing to navigate, while DigitalOcean is much easier to use. It is also much simpler to get a
website live on DigitalOcean than on AWS.

## 8. Feedback on the assignment

Overall, the microservices requirement was the most helpful part of the assignment. It helped me
understand how to design and create my own API.

One thing I would suggest adding is a list of cloud providers with the pros and cons of each one's free
tier. My AWS Free plan blocked the AI models my project needed and limited the server size, which I
only found out at deploy time.
