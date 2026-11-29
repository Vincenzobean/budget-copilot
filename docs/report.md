# Budget Copilot: Final Project Report

> **Draft.** Sections marked ✏️ need your input: your post-mortem reflections and your feedback on the
> assignment. Performance numbers and screenshots are from the AWS deployment.

## 1. Overview

Budget Copilot is a budgeting assistant that behaves more like an advisor than an expense tracker.
Users record income and expenses, set monthly category budgets and see a 30/60/90-day cash-flow
projection. A Claude-powered agent (running on Amazon Bedrock / AgentCore) reacts to surprise expenses
by proposing a rebalanced budget, and suggests how to use any surplus. A benchmarking service
compares the user's spending with similar U.S. households, by age, region and occupation, using
Bureau of Labor Statistics Consumer Expenditure Survey data.

> **Note on the AI model.** The agent is built and tested for Claude on Amazon Bedrock, but the AWS
> deployment runs it in **mock mode**: my AWS account is on the Free plan, which doesn't allow calls to
> Claude or any other large model. Using a real model would have meant upgrading to a paid plan.
> See [2.1](#21-ai-model-availability-on-the-aws-free-plan).

### How it meets the requirements

| Requirement | Where |
|---|---|
| Multiple services with multiple endpoints + a consuming app (REST + event streaming) | 6 FastAPI services, 42 operations; React SPA; Kafka topics `transactions` and `usage-events` |
| Containerized deployment on a cloud platform | Docker images in Amazon ECR, running on k3s on EC2 |
| Access control on endpoints | JWT on every non-public endpoint; owner checks (other users' data returns 404); admin-only `/admin/*`, `/auth/users/count`, `/benchmark/refresh` |
| Usage statistics per endpoint via an admin endpoint | Shared middleware → Kafka → admin-svc → `GET /admin/stats` (count, 4xx/5xx, avg/p50/p95/p99/max per endpoint) |
| **Extra:** Kubernetes | k3s: 12 pods, Deployments, StatefulSets, Ingress, HPA autoscaling |
| **Extra:** containerized storage | PostgreSQL (database per service) and Kafka as StatefulSets with persistent volumes |
| **Extra:** event streaming | Kafka (KRaft): CQRS read model in budget-svc; usage telemetry pipeline |
| **Extra:** ML / agent-based service | Agent with 7 tools that call our own APIs, built for Claude Opus 5.5 on Bedrock / AgentCore. Runs in mock mode on AWS because of the Free plan ([2.1](#21-ai-model-availability-on-the-aws-free-plan)) |
| **Extra:** testing & monitoring frameworks | pytest (60+ tests), end-to-end smoke test, Locust load tests, built-in usage monitoring |

## 2. Architecture

*(Diagram: see the README's Mermaid chart. Export it as an image for the slides.)*

- **Gateway:** Traefik ingress on Kubernetes (nginx in docker compose) routes by path prefix.
- **Database per service:** six Postgres databases. Services never share tables; they talk over REST or Kafka.
- **Event-driven read model (CQRS):** transactions-svc publishes every create/update/delete. budget-svc
  consumes them into per-category monthly totals, so `/budgets/status` (the most frequent call) needs
  no cross-service request. Events carry ids, and the consumer records processed ids in the same database
  transaction, so redelivered events are ignored.
- **Usage telemetry:** pure ASGI middleware measures each request and publishes to `usage-events`.
  admin-svc aggregates in memory into per-minute latency histograms, flushing every 2 s, so it stays
  cheap at hundreds of requests per second and can estimate percentiles.
- **Agent:** assistant-svc stores conversations and invokes the agent, either in-process or on AgentCore
  Runtime. The agent's tools are the public REST APIs, called with the *user's own JWT*, so it inherits
  exactly the user's permissions. It can read and propose, never write. Applying a plan is a button
  press by the user.

### 2.1 AI model availability on the AWS Free plan

The agent was designed for **Claude Opus 5.5 on Amazon Bedrock** and works with it in local testing (tool
loop, prompts and the AgentCore entrypoint are all in `agent/`). On the deployed system I couldn't use
Claude or any other large model, because **my AWS account is on the Free plan**. I checked every
option:

| Models | Result on my Free-plan account |
|---|---|
| Claude (Anthropic), GPT-5.6 (OpenAI) | Blocked: "model is not available for this account" |
| Amazon Nova, Mistral, Llama, Qwen, gpt-oss and 40+ others | Listed as available, but the usage quota is **0 tokens per minute** and can't be raised; every call is throttled |
| AI21 Jamba | 3,000 tokens per minute, which is less than one agent turn (the instructions and tool definitions alone are about that size) |

Getting a real model would have required **upgrading to a paid AWS plan**. I chose not to for this
project, so the deployment runs the assistant with `ASSISTANT_MODE=mock`. In mock mode:

- the **same agent loop** runs, and it calls the **same tools** over the **same REST APIs** with the
  user's token, including the rebalance proposal and the "Apply this plan" flow;
- only the language model is replaced by a scripted one, so replies are fixed templates (they start
  with "(mock)") rather than generated text.

Everything except the wording of the replies (services, Kafka, access control, usage stats, the
rebalance flow) is the same as it would be with Claude. Switching to Claude after a plan upgrade is a
configuration change (`ASSISTANT_MODE=local`) plus restarting the assistant, with no code changes or
redeploy.

## 3. Screenshots

| | |
|---|---|
| ![Login](img/01-login.png) **Sign in / register**: profile fields (age, region, occupation, household size) only drive peer comparisons. | ![Dashboard](img/02-dashboard.png) **Dashboard**: income, spending, money left, budget bars (red = over), spending chart and cash-flow projection with upcoming bills. |
| ![Transactions](img/03-transactions.png) **Transactions**: add one-off or recurring items, CSV import. | ![Budgets](img/04-budgets.png) **Budgets**: monthly limits per category, with the history of applied rebalances. |
| ![Compare](img/05-compare.png) **Compare**: your monthly spending against BLS peer groups, size-adjusted, with the largest differences called out. | ![Copilot](img/06-copilot-rebalance.png) **Copilot**: after a $600 car repair, the agent proposes a rebalance plan as a card. |
| ![Applied](img/07-copilot-applied.png) **Apply**: one click writes the new limits through budget-svc. | ![Admin](img/08-admin-usage-stats.png) **Admin usage stats**: per-endpoint counts, errors and latency percentiles from Kafka telemetry. |

The Copilot screenshots from the AWS deployment show **mock-mode** replies (see
[2.1](#21-ai-model-availability-on-the-aws-free-plan)): the plan card and Apply flow are real, but the
reply text is scripted.

## 4. Performance report

**Method.** Locust (`loadtest/`) simulates signed-in users. Each user loops over a weighted mix,
with 0.5–1.5 s think time between actions:

- budget status ×5
- list transactions ×3
- add transaction ×3
- projection ×1
- peer comparison ×1
- profile ×1

Users are pre-registered, so bcrypt sign-up cost doesn't distort the steady-state numbers. Each load
level runs for a fixed time after ramp-up. The test compares **1 replica vs 3 replicas** of the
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
| 1 replica | 200 | 8,020 | 0 | **157.3** | **180** | 770 | 1300 |
| 3 replicas | 10 | 529 | 0 | 9.0 | 89 | 190 | 540 |
| 3 replicas | 25 | 1,231 | 0 | 21.4 | 130 | 310 | 380 |
| 3 replicas | 50 | 2,080 | 0 | 36.6 | 240 | 1100 | 1400 |
| 3 replicas | 100 | 4,623 | 0 | 83.4 | 84 | 870 | 1600 |
| 3 replicas | 200 | 6,797 | 2 | **135.0** | **410** | 1000 | 1300 |

![Latency vs users](perf/latency_vs_users.png)
![Throughput vs users](perf/throughput_vs_users.png)

Per-endpoint p95: [1 replica](perf/endpoints_aws-1-replica.png),
[3 replicas](perf/endpoints_aws-3-replicas.png).

**Findings**
- **The system handled 200 concurrent users with 0 failures** on one replica: 8,020 requests in a minute,
  157 req/s. Throughput grew almost linearly with users. With 0.5–1.5 s think time, 200 users can
  generate at most about 200 req/s, so it reached about 80% of the demand.
- **On this 2-vCPU server, 3 replicas were *slower* than 1** at 200 users: 135 vs 157 req/s, and median
  latency 410 vs 180 ms. A 60 s check at 200 users showed **node CPU at 95%**, spread evenly across the
  transactions and budget replicas and Postgres. With only two cores, extra replicas just share the same
  CPU and add context switching and memory overhead, plus more DB connections. **Horizontal scaling
  only helps when there is spare hardware to scale onto.** Here the next step is more nodes or a larger
  instance, not more pods on the same node.
- This contrasts with the local test on Docker Desktop, which had more CPU cores. There, 3 replicas cut
  median latency 3.3× at 100 users (table below). The same manifests behave very differently depending on
  the hardware underneath, which is why the autoscaler's `maxReplicas` should match node capacity.
- **Server-side vs client-side latency.** The admin usage stats (measured inside each service, see the
  admin screenshot) show p50 **30 ms** and p95 **377 ms** across all 62,000 requests. The p50 of 80–180 ms
  seen by Locust is mostly internet round trip. The p95 jump at 50 users appears in both runs and comes
  from network jitter, not the server.
- The slowest endpoints are again the fan-out ones, `/budgets/projection` (server p95 716 ms) and
  `/benchmark/compare` (473 ms). Each makes two upstream calls, so it multiplies load onto
  transactions-svc and Postgres.
- The 2 failures (502 on `POST /tx`, 0.03%) happened during the 3-replica run at 200 users. With the
  CPU saturated, the ingress briefly couldn't reach a backend in time.
- **Auth is CPU-bound by design.** bcrypt sign-ups take a server-side p50 of about 1.7 s under load
  (`POST /auth/register` in the admin stats). This is why the test pre-registers its users.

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

- Passwords hashed with bcrypt. Login takes the same time whether or not the email exists, so response
  timing doesn't reveal which emails are registered.
- HS256 JWTs with issuer and expiry checks. The secret comes from a Kubernetes Secret, and services
  refuse to start outside dev without one.
- Row-level ownership checks: another user's transaction or conversation returns 404, not 403, so ids
  can't be probed.
- Role-based access on admin endpoints (401 without a token, 403 for normal users), covered by tests.
- Agent guardrails:
  - read and propose only, so applying changes needs explicit user action;
  - tools run with the user's own token;
  - transaction text is treated as data, not instructions;
  - per-user chat rate limit (20 per 10 min) to cap LLM cost;
  - system prompt scopes it to budgeting guidance, not investment advice.
- Secrets never in git (`.env`, `secrets.yaml` ignored). Containers run as a non-root user without
  privilege escalation. HTTPS via Let's Encrypt is provided as an optional step.
- **Known gaps:** the JWT lives in `sessionStorage` (an XSS risk; an httpOnly cookie is better), there is
  no refresh-token rotation, all services share one Postgres superuser, and login has no rate limiting.

## 6. Demo

See [demo-script.md](demo-script.md) for a 4-minute walkthrough.

## 7. Post-mortem ✏️

*Pre-filled with what actually happened during the build (details in [build-log.md](build-log.md)).
Rewrite it in your own words and add your own reflections.*

**What went well**
- The shared `budgetcommon` library (auth, telemetry, events, DB) kept six services consistent with
  very little duplicated code.
- Event-driven budget totals made the hottest endpoint independent of the transactions service.
- Testing on real k3s locally, before AWS, caught Kubernetes-only bugs early.

**What went wrong, and what I learned**
1. *Unit tests passed, but every write failed in the real stack.* The Kafka client was called from a
   worker thread with no event loop, and the tests used an in-memory fake. The end-to-end smoke test
   caught it. Related: because the DB commit and the Kafka publish are separate steps, a failed publish
   silently desynchronizes services. The proper fix is a transactional outbox.
2. *Multi-replica startup race.* Two replicas creating tables at once crashed each other. Fixed with
   retries and a Postgres advisory lock. One replica in docker compose hides this class of bug.
3. *Data honesty.* The first peer comparison compared one person with 2.5-person households, and used a
   "personal insurance" category that meant something different. I fixed it with household-size
   adjustment and by dropping mismatched categories.
4. *Performance tuning by measurement.* Profiling found per-request thread hops and an extra DB
   round trip; fixing them gave +27% throughput on one endpoint. A misconfigured autoscaler target was
   scaling out at idle.
5. *Cloud account limits are a requirement too.* I found out at deploy time that the AWS Free plan
   blocks Claude and sets every other Bedrock model's quota to zero, so the deployed assistant had to run
   in mock mode. Checking account quotas (`service-quotas`, `get-foundation-model-availability`)
   at the start would have let me plan for a paid plan or a different model earlier.
6. *Scaling needs hardware.* Locally, 3 replicas cut latency 3.3×. On the 2-vCPU EC2 instance they made
   it worse, because the node was already at 95% CPU. I had assumed more pods means more capacity, but
   that's only true when the node has spare CPU.
7. *Tooling:* no schema migrations (Alembic would have saved a database reset), and Windows path quirks with Docker.

**What I'd do differently / future work**
- Outbox pattern for reliable events; Alembic migrations; per-service DB credentials.
- Cache peer comparisons and collapse `/tx/history` into one query to relieve the fan-out bottleneck.
- Prometheus/Grafana and distributed tracing (OpenTelemetry) on top of the built-in usage stats.
- A multi-node cluster (EKS or extra k3s agents) to scale beyond one machine's CPU.

✏️ *Add: time spent, what surprised you, what you'd tell someone starting this project.*

## 8. Feedback on the assignment ✏️

*This section is your opinion, so it's left for you to write. Some prompts:*
- Was the scope (minimum vs. extra-credit requirements) clear and reasonable?
- Which requirement taught you the most? Which felt like busywork?
- Was the timeline realistic? What would have helped (starter templates, cloud credits, a checkpoint)?
- What should future students know before starting?
