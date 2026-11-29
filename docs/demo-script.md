# Demo script (about 4 minutes)

**Before class:** run `python scripts/seed_demo.py --base <url> --reset` so the demo starts from a known
state. Open two tabs: the app (signed in as the demo user) and a terminal with `kubectl` connected.
Have the admin password ready.

| Time | Do | Say |
|---|---|---|
| 0:00 | Show **Dashboard** | "Alex earns $4,300 a month. Budget bars turn yellow near the limit and red when over. Below is a 30-day cash-flow projection built from recurring bills plus average variable spending." |
| 0:30 | Click 30d → 90d | "Projection is computed by budget-svc, which calls transactions-svc on the user's behalf with their token." |
| 0:45 | **Transactions** → add expense: $600, Transportation, "Car repair" | "Saving this publishes an event to Kafka; budget-svc consumes it to update its totals. No direct call between them." |
| 1:05 | Back to **Dashboard** | "Transportation is now over budget. That's the event-driven read model updating." |
| 1:15 | **Copilot** → "My car needed a $600 repair this week. Can you rebalance my budget?" | "The agent is built for Claude on Amazon Bedrock, but my AWS account is on the Free plan, which blocks large models, so it's running in mock mode: the same agent loop and tools, with scripted replies. Its tools are our own REST APIs, called with Alex's token, so it has exactly Alex's permissions." |
| 1:45 | Point at the plan card | "It raised Transportation by $600 and covered it from income I hadn't budgeted yet, so no other category had to shrink. It can only *propose*." |
| 2:00 | Click **Apply this plan** → Budgets tab | "Only my click changes anything. Here it is in the rebalance history." |
| 2:15 | Copilot → "I have money left over. What should I do with it?" | "It checks the budget status tool and reports the surplus. With Claude it would also suggest a split between emergency fund, debt and savings; in mock mode it just shows the numbers." |
| 2:40 | **Compare** | "Peer data from the Bureau of Labor Statistics, adjusted for household size. Alex spends far more on groceries than other 25–34 year olds." |
| 3:05 | Sign in as admin → **Admin** | "Every request in every service is timed and streamed through Kafka; this admin-only endpoint shows per-endpoint counts and p50/p95/p99. A normal user gets 403." |
| 3:30 | Terminal: `kubectl -n budget-copilot get pods,hpa` | "12 pods on k3s on EC2: six services, frontend, Postgres and Kafka as StatefulSets, and autoscalers on the busiest services." |
| 3:45 | Show the latency chart from the report | "One replica served 200 concurrent users at 157 req/s with zero failures. Adding replicas on this 2-CPU server made it slower, because the CPU was already at 95%. Locally, with more cores, 3 replicas cut latency 3x. Scaling out needs spare hardware." |

**Mock mode:** the AWS deployment runs the assistant in mock mode because the account is on the Free
plan (see report 2.1). After a plan upgrade, set `ASSISTANT_MODE` to `local` to use Claude.

**Fallbacks:** if Bedrock is slow or unavailable, switch the assistant to mock mode
(`kubectl -n budget-copilot patch configmap app-config --type merge -p '{"data":{"ASSISTANT_MODE":"mock"}}'`
then `kubectl -n budget-copilot rollout restart deploy/assistant`), or play a pre-recorded clip.
