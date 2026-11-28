# Budget Copilot

An AI-powered budgeting assistant built as microservices. Unlike a static expense tracker, it
**projects upcoming costs**, lets an **AI agent rebalance your budget** when a surprise expense
hits (or suggest what to do with a surplus), and **compares your spending with similar U.S.
households** using Bureau of Labor Statistics Consumer Expenditure Survey data.

![Dashboard](docs/img/02-dashboard.png)

## Architecture

```mermaid
flowchart LR
  UI[React SPA] --> GW[Gateway<br/>Traefik ingress / nginx]
  GW --> AUTH[auth-svc<br/>JWT, profiles]
  GW --> TX[transactions-svc]
  GW --> BUD[budget-svc]
  GW --> BEN[benchmark-svc]
  GW --> AST[assistant-svc]
  GW --> ADM[admin-svc]
  TX -- "transactions topic" --> K[(Kafka)]
  K --> BUD
  AUTH & TX & BUD & BEN & AST & ADM -- "usage-events topic" --> K
  K --> ADM
  BUD -- REST --> TX
  BEN -- REST --> AUTH & TX
  BEN -. "BLS API" .-> BLS[(api.bls.gov)]
  AST -- "invoke" --> AC[Amazon Bedrock AgentCore<br/>Claude agent]
  AC -- "tools = our REST APIs<br/>(user's JWT)" --> GW
  AUTH & TX & BUD & BEN & AST & ADM --- PG[(PostgreSQL<br/>database per service)]
```

| Service | Prefix | Responsibility |
|---|---|---|
| **auth** | `/auth` | Registration, login (bcrypt + HS256 JWT), profile (age, region, occupation, household size), seeded admin |
| **transactions** | `/tx` | Income/expense CRUD, recurring items with next due date, monthly summaries, CSV import. Publishes every change to Kafka |
| **budget** | `/budgets` | Monthly limits, live status from a Kafka-fed read model (CQRS), 30/60/90-day projection, rebalance propose/apply |
| **benchmark** | `/benchmark` | BLS CE peer data by age/region/occupation, household-size adjusted comparison and insights |
| **assistant** | `/assistant` | Chat with a Claude agent (Bedrock / AgentCore) that reads your data via tools and proposes plans you approve |
| **admin** | `/admin` | Per-endpoint usage statistics (count, errors, p50/p95/p99) aggregated from Kafka. **Admin role only** |

Key design points:

- **Database per service**: each service owns its own Postgres database, and no service reads another's tables.
- **Event-driven read model**: budget status never calls the transactions service. It consumes
  `transactions` events into its own totals table, idempotently (event ids are de-duplicated).
- **Usage stats everywhere**: shared ASGI middleware publishes one event per request. The admin service
  folds them into per-minute latency histograms, so percentiles stay cheap under load.
- **Agent with guardrails**: the agent's tools are the same REST APIs the UI uses, called with the user's
  own JWT. It can read and *propose*, but changing a budget always requires the user to press **Apply**.

## Quick start (local)

Requires Docker Desktop and Python 3.11+.

```powershell
copy .env.example .env      # then set JWT_SECRET, POSTGRES_PASSWORD, ADMIN_PASSWORD
docker compose up --build -d
python -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python scripts\seed_demo.py       # demo user with 4 months of data
.\.venv\Scripts\python scripts\smoke_test.py      # end-to-end check of every service
```

Open http://localhost:8080 and sign in as `demo@budgetcopilot.dev` / `demo-password-123`
(the admin account comes from `ADMIN_EMAIL` / `ADMIN_PASSWORD` in `.env`).

`ASSISTANT_MODE=mock` (the default) runs the agent loop with a scripted model, so everything works
offline. Set `ASSISTANT_MODE=local` plus AWS credentials to use Claude on Bedrock.

### Tests

```powershell
.\.venv\Scripts\python scripts\run_tests.py     # 60+ unit/integration tests across all services
```

## Deploying to AWS (k3s on EC2)

1. **Bedrock:** enable Claude Opus 5.5 in the Bedrock console (us-east-1 recommended).
2. **IAM role** for the instance, using [`deploy/ec2/iam-policy.json`](deploy/ec2/iam-policy.json) (ECR pull, Bedrock invoke, AgentCore invoke).
3. **EC2:** Amazon Linux 2023, **t3.xlarge** for load testing (t3.large is enough for demos). Use a
   security group with 80/443 open and 22 open to your IP only. Set metadata hop limit 2 so pods can use the instance role:
   `aws ec2 modify-instance-metadata-options --instance-id <id> --http-put-response-hop-limit 2`
4. **Push images** from your laptop: `.\deploy\push-images.ps1 -AccountId <acct> -Region us-east-1`
5. **On the instance:**
   ```bash
   sudo bash deploy/ec2/bootstrap.sh <acct> us-east-1      # k3s + ECR credentials refresh
   cp deploy/k8s/secrets.example.yaml deploy/k8s/secrets.yaml && vi deploy/k8s/secrets.yaml
   bash deploy/ec2/deploy.sh <acct> us-east-1
   ```
6. *(Recommended)* HTTPS via Let's Encrypt: [`deploy/k8s/optional/traefik-https.yaml`](deploy/k8s/optional/traefik-https.yaml).
7. *(Optional)* Run the agent on **AgentCore Runtime**: see [`agent/README.md`](agent/README.md).

Stop the instance when you're not using it. Bedrock is billed per token.

## API documentation

Interactive OpenAPI docs are served by each service: `/auth/docs`, `/tx/docs`, `/budgets/docs`,
`/benchmark/docs`, `/assistant/docs`, `/admin/docs`. Run `scripts/export_openapi.py` to export the specs to
`docs/openapi/`. All endpoints except register, login, health and public BLS peer data require
`Authorization: Bearer <JWT>`.

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/register` | public | Create account → JWT |
| POST | `/auth/login` | public | Email/password → JWT |
| GET/PATCH | `/auth/me` | user | Read/update profile |
| GET | `/auth/users/count` | **admin** | Number of users |
| POST | `/tx` | user | Record income/expense |
| GET | `/tx?month=&kind=&category=` | user | List transactions |
| GET/PATCH/DELETE | `/tx/{id}` | user (owner) | One transaction |
| GET | `/tx/recurring` | user | Recurring items with next due date |
| GET | `/tx/summary?month=` · `/tx/history?months=` | user | Monthly totals by category |
| POST | `/tx/import` | user | CSV upload |
| GET/PUT | `/budgets/{month}` | user | Category limits |
| GET | `/budgets/status?month=` | user | Spent vs. limit, surplus, unallocated |
| GET | `/budgets/projection?days=` | user | Cash-flow forecast + upcoming bills |
| POST | `/budgets/rebalance/propose` | user | Plan to absorb a surprise expense (no changes) |
| POST | `/budgets/rebalance/apply` | user | Apply user-approved new limits |
| GET | `/budgets/rebalance/history` | user | Applied rebalances |
| GET | `/benchmark/groups` · `/benchmark/peers` | public | BLS peer groups and spending |
| GET | `/benchmark/compare?months=` | user | You vs. similar households + insights |
| POST | `/benchmark/refresh` | **admin** | Re-download BLS data |
| POST | `/assistant/chat` | user | Message the agent → reply + proposal cards |
| GET/DELETE | `/assistant/conversations[/{id}]` | user (owner) | Chat history |
| GET | `/admin/stats?minutes=&service=` | **admin** | Per-endpoint usage statistics |
| GET | `/admin/stats/services` · `/admin/stats/timeseries` | **admin** | Rollups and per-minute series |

### Use case 1: a surprise expense

```bash
BASE=http://localhost:8080
TOKEN=$(curl -s $BASE/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"demo@budgetcopilot.dev","password":"demo-password-123"}' | jq -r .access_token)
AUTH="Authorization: Bearer $TOKEN"

# Record the $600 car repair
curl -s $BASE/tx -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"kind":"expense","amount":"600","category":"transportation","occurred_on":"2026-11-20","description":"Car repair"}'

# Ask the copilot what to do; the reply includes a rebalance proposal
curl -s $BASE/assistant/chat -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"message":"My car repair cost $600. Can you rebalance my budget?"}' | jq '{reply, proposals}'

# Apply the plan (the UI's "Apply" button does exactly this)
curl -s $BASE/budgets/rebalance/apply -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"month":"2026-11","reason":"Car repair","changes":[{"category":"transportation","new_limit":"820"},{"category":"food_away","new_limit":"250"}]}'
```

### Use case 2: what's coming, and what to do with leftovers

```bash
curl -s "$BASE/budgets/projection?days=30" -H "$AUTH" | jq '{expected_income, expected_expenses, expected_net}'
curl -s "$BASE/budgets/status?month=2026-11" -H "$AUTH" | jq '{income, expenses, surplus}'
curl -s $BASE/assistant/chat -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"message":"I have money left over this month. What should I do with it?"}' | jq .proposals
```

### Use case 3: how do I compare?

```bash
curl -s "$BASE/benchmark/compare?months=3" -H "$AUTH" | jq '.insights[].text'
# "You spend 88% more on groceries than comparable age 25-34 households ($528 vs $280/mo)."
```

### Use case 4: admin usage statistics (access control)

```bash
curl -s -o /dev/null -w '%{http_code}\n' $BASE/admin/stats                 # 401: no token
curl -s -o /dev/null -w '%{http_code}\n' $BASE/admin/stats -H "$AUTH"      # 403: not an admin
curl -s "$BASE/admin/stats?minutes=60" -H "Authorization: Bearer $ADMIN_TOKEN" | jq '.endpoints[0]'
```

## Load testing

```powershell
.\.venv\Scripts\python loadtest\prepare_users.py --host http://<host> --count 200
.\.venv\Scripts\python loadtest\run_load.py --host http://<host> --label k3s-1-replica
kubectl -n budget-copilot scale deploy/transactions deploy/budget deploy/auth --replicas=3
.\.venv\Scripts\python loadtest\run_load.py --host http://<host> --label k3s-3-replicas
.\.venv\Scripts\python loadtest\analyze.py k3s-1-replica k3s-3-replicas   # charts -> docs/perf/
```

## Repository layout

```
services/common/      shared library: JWT auth deps, usage middleware, Kafka bus, DB helpers
services/<name>/      one FastAPI service each (app/, tests/)
agent/                Claude agent (tool loop, prompts, AgentCore entrypoint)
frontend/             React + Vite + Recharts SPA
deploy/               docker-compose gateway, k8s manifests, EC2 scripts
loadtest/             Locust workload, step-load runner, chart generator
scripts/              smoke test, demo seeder, screenshots, OpenAPI export, test runner
docs/                 report, demo script, build log, screenshots, perf charts
```

## Data source

Peer spending: U.S. Bureau of Labor Statistics, Consumer Expenditure Survey, via the BLS Public Data
API (`api.bls.gov`). A snapshot ships in `services/benchmark/app/data/ce_seed.csv` as a fallback.
Budget Copilot offers budgeting guidance, not licensed financial advice.
