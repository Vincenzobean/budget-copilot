# Build log

Real problems hit while building and testing, in order. This is raw material for the post-mortem.

### 1. Kafka publish crashed every write (`RuntimeError: no running event loop`)
- **Symptom:** every `POST /tx` returned 500 under docker compose, but all unit tests passed.
- **Cause:** FastAPI runs sync endpoints in a worker thread. The Kafka producer is asyncio-based,
  and `publish()` called `create_task()` from that thread, where no event loop exists. The unit
  tests used an in-memory bus, so they never touched this path.
- **Worse:** the database commit happened *before* the publish, so the row was saved but the event
  was lost: the budget service's totals silently diverged (the "dual write" problem).
- **Fix:** capture the event loop at startup; from worker threads, hand off with
  `asyncio.run_coroutine_threadsafe`. Added a regression test that publishes from a thread.
- **Lesson:** fakes in unit tests hide integration bugs; the end-to-end smoke test caught it.
  The robust fix for dual writes is a transactional **outbox** table (future work).

### 2. Cash-flow projection double-counted income ($8.5k instead of $4.3k)
- **Cause:** a recurring bill is stored once as a template. Its earlier occurrences, entered as
  ordinary transactions, were also counted as "variable" spending.
- **Fix:** variable spend = monthly average − monthly equivalent of recurring items (floored at 0).
  Correct whichever way the user enters bills. Added a test.

### 3. Peer comparison was misleading
- BLS figures are **per household** (avg 2.4–2.6 people); comparing a single person to them said
  "you spend 93% less" on nearly everything.
- BLS "personal insurance" means *life* insurance, while users file *car* insurance there.
- **Fix:** fetched BLS household-size series (`CXU980010…`), added household size to the profile,
  and scaled peer spending by the square-root equivalence scale √(your size / peer size). Dropped the
  insurance comparison. Kept one insight per category (the same category had been listed three
  times, once per peer group). Healthcare is charted but kept out of insights, because many people's
  premiums are deducted from pay before it reaches their account.

### 4. Multi-replica startup race in Kubernetes (`CrashLoopBackOff`)
- **Symptom:** on a fresh k3s deploy, every service restarted 3–4 times; one auth pod was stuck in CrashLoopBackOff.
- **Causes:** (a) pods start before Postgres accepts connections; (b) two replicas of the same
  service ran `CREATE TABLE` at the same instant, and the loser crashed on a duplicate-type error;
  (c) two auth replicas both tried to insert the seeded admin user.
- **Fix:** wait for the database with retries, serialize schema creation with a Postgres advisory
  lock, and treat a duplicate admin insert as success. A fresh deploy now has **0 restarts**.
- **Lesson:** "works in docker compose with one replica" says little about Kubernetes.

### 5. React page went blank after sending a chat message
- **Cause:** `useEffect(() => ref.scrollIntoView())` returns whatever `scrollIntoView` returns, and
  React treats an effect's return value as its cleanup function. Newer Chromium returns a Promise there,
  so React tried to call the Promise on the next render.
- **Fix:** wrap the effect body in braces so it returns nothing.

### 6. Load test measured sign-up, not the app
- **Symptom:** 50 users → only 9 requests in 20 s; `/auth/register` p50 = 18 s.
- **Cause:** bcrypt is deliberately slow (~250 ms CPU per hash). 50 simultaneous sign-ups on auth pods
  limited to 0.5 CPU queued for ~12 s.
- **Fix:** pre-register a user pool (`prepare_users.py`) and measure the steady-state mix; keep a
  separate `auth` scenario that isolates login cost.

### 7. Per-request overhead and autoscaler tuning
- Profiling showed ~20 thread-pool hops and ~7 DB round trips per request: sync FastAPI
  dependencies each hop to a worker thread, and `pool_pre_ping` adds a round trip.
- **Changes:** async auth dependencies, `pool_recycle` instead of pre-ping, pure-ASGI usage
  middleware instead of `BaseHTTPMiddleware`. Sequential `/budgets/status`: 52 → 66 req/s
  (p50 19 → 14 ms); health endpoint: 238 → 382 req/s.
- HPA target "60% of a 100m request" = 60m, so pods scaled out at almost no load. Switched to an
  absolute 300m target and raised the CPU limit from 0.5 to 1 core.

### 8. Remaining bottleneck: fan-out endpoints
- At 100 users with 3 replicas, `/budgets/projection` and `/benchmark/compare` are slowest. Each makes
  2 calls to other services, and `/tx/history` runs one query per month. Load on these endpoints
  multiplies onto the transactions service and the single Postgres instance.
- **Future work:** cache peer comparisons, return all months from one GROUP BY query, and give
  services separate database instances or read replicas.

### Smaller notes
- No schema migrations (Alembic). Adding `household_size` meant resetting the local database volume.
- Docker on Windows: `docker cp` from Git Bash needs Windows-style paths (`cygpath -w`).
- BLS's bulk file server blocks scripted downloads; the series catalog needs a registered API key. The code
  mappings were verified against the official `cx.*` files in a browser instead.
