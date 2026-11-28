# Budget Copilot: Final Project Report

> **Draft.** Sections marked ✏️ need your input: final AWS numbers, your post-mortem reflections, and
> your feedback on the assignment.

## 1. Overview

Budget Copilot is a budgeting assistant that behaves more like an advisor than an expense tracker.
Users record income and expenses, set monthly category budgets and see a 30/60/90-day cash-flow
projection. A Claude-powered agent (running on Amazon Bedrock / AgentCore) reacts to surprise expenses
by proposing a rebalanced budget, and suggests how to use any surplus. A benchmarking service
compares the user's spending with similar U.S. households, by age, region and occupation, using
Bureau of Labor Statistics Consumer Expenditure Survey data.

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
| **Extra:** ML / agent-based service | Claude Opus 5.5 agent on Bedrock / AgentCore, with 7 tools that call our own APIs |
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

## 3. Screenshots

| | |
|---|---|
| ![Login](img/01-login.png) **Sign in / register**: profile fields (age, region, occupation, household size) only drive peer comparisons. | ![Dashboard](img/02-dashboard.png) **Dashboard**: income, spending, money left, budget bars (red = over), spending chart and cash-flow projection with upcoming bills. |
| ![Transactions](img/03-transactions.png) **Transactions**: add one-off or recurring items, CSV import. | ![Budgets](img/04-budgets.png) **Budgets**: monthly limits per category, with the history of applied rebalances. |
| ![Compare](img/05-compare.png) **Compare**: your monthly spending against BLS peer groups, size-adjusted, with the largest differences called out. | ![Copilot](img/06-copilot-rebalance.png) **Copilot**: after a $600 car repair, the agent proposes a rebalance plan as a card. |
| ![Applied](img/07-copilot-applied.png) **Apply**: one click writes the new limits through budget-svc. | ![Admin](img/08-admin-usage-stats.png) **Admin usage stats**: per-endpoint counts, errors and latency percentiles from Kafka telemetry. |

✏️ Re-run `python scripts/screenshots.py --base https://<your-host>` against the AWS deployment with
`ASSISTANT_MODE=local` or `agentcore`, so the Copilot screenshots show real Claude replies.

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

### Preliminary results (local k3s in Docker Desktop, 30 s per level)

| Run | Users | Req/s | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---:|---:|---:|---:|---:|---:|
| 1 replica | 10 | 10.1 | 20 | 70 | 180 | 0 |
| 1 replica | 25 | 23.9 | 24 | 78 | 120 | 0 |
| 1 replica | 50 | 45.3 | 72 | 360 | 580 | 0 |
| 1 replica | 100 | 40.7 | **1300** | **4000** | 5200 | 0 |
| 3 replicas | 10 | 10.0 | 20 | 69 | 400 | 0 |
| 3 replicas | 25 | 23.3 | 23 | 71 | 90 | 0 |
| 3 replicas | 50 | 44.2 | 48 | 150 | 1000 | 0 |
| 3 replicas | 100 | 55.8 | **400** | **2100** | 4600 | 0 |

![Latency vs users](perf/latency_vs_users.png)
![Throughput vs users](perf/throughput_vs_users.png)

**Findings**
- Up to 25 users, both configurations are flat at ~20 ms median: the system isn't loaded.
- With one replica, throughput **stops growing after 50 users** (45 → 41 req/s) while median latency
  jumps 18×. This is the saturation point of a single Python process per service.
- With three replicas, throughput keeps growing (+37% at 100 users) and median latency is **3.3× lower**
  (1300 → 400 ms). The p95 is halved. Horizontal scaling works, and the HPA does this automatically
  in the deployed configuration.
- At 100 users the slowest endpoints are `/budgets/projection` and `/benchmark/compare`. Both **fan out**
  to other services (2 upstream calls each), so their load multiplies onto transactions-svc and the
  single Postgres instance. The bottleneck moves from the web tier to shared downstream dependencies.
- **Auth is CPU-bound by design.** bcrypt costs ~250 ms of CPU per login, so 50 simultaneous sign-ups
  queued for ~18 s on half-CPU pods. The separate `--scenario auth` test measures this.

✏️ **Final results on AWS:** run the same commands against the EC2 deployment (README → Load testing),
then replace the table and charts. `python loadtest/analyze.py k3s-1-replica k3s-3-replicas` writes
`docs/perf/results.md` and the PNGs.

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
5. *Tooling:* no schema migrations (Alembic would have saved a database reset), and Windows path quirks with Docker.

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
