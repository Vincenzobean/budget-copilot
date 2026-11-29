# Finishing the project: step-by-step

Work through these in order. Commands marked **(laptop)** run in **PowerShell** (not Command
Prompt: the prompt should start with `PS`) in the repo folder `C:\Users\beanv\code\microservices_final`. Commands marked **(EC2)** run on the server over SSH.
Replace `<ACCOUNT_ID>` and `<EC2_IP>` as you go.

Estimated time: about 1.5 h for deployment, 1 h for measurements and screenshots, plus writing and slides.
Cost: a t3.xlarge is about $0.17/hour, plus Claude tokens on Bedrock. **Stop the instance whenever you're not using it.**

---

## Part 1: AWS prerequisites (one time, ~20 min)

### 1.1 Install and configure the AWS CLI (laptop)
1. Install AWS CLI v2: https://awscli.amazonaws.com/AWSCLIV2.msi
2. In the AWS console, go to **IAM → Users → (your user) → Security credentials → Create access key**
   (choose "Command Line Interface"). If you use AWS SSO or Academy credentials, use those instead.
   **The user needs admin rights:** while signed in as the root user, go to **IAM → Users → (your user) → Add permissions →
   Attach policies directly → AdministratorAccess**. Without it, step 1.3 fails with
   `not authorized to perform: iam:CreateRole`.
3. Configure the CLI:
   ```powershell
   aws configure          # paste the key ID and secret; region: us-east-1; output: json
   aws sts get-caller-identity
   ```
   The `Account` value in the output is your `<ACCOUNT_ID>`. Save it:
   ```powershell
   $ACCT = aws sts get-caller-identity --query Account --output text
   ```
   `$ACCT` only lasts until you close the PowerShell window; re-run this line in a new window.

### 1.2 Enable Claude on Bedrock
1. Console → switch the region (top right) to **US East (N. Virginia) us-east-1**.
2. Open **Amazon Bedrock → Model access** (or **Model catalog**).
3. Find **Claude Opus 5.5** (Anthropic) and request or enable access. First-time Anthropic use
   asks for a short use-case form: "student budgeting app, class project" is fine.
4. Wait until its status shows **Access granted**. This usually takes a few minutes.

### 1.3 Create the IAM role the server will use (laptop)
This role lets the EC2 instance pull your images and call Claude without storing any keys on it.
```powershell
aws iam create-role --role-name BudgetCopilotEC2 --assume-role-policy-document file://deploy/ec2/trust-policy.json
aws iam put-role-policy --role-name BudgetCopilotEC2 --policy-name budget-copilot --policy-document file://deploy/ec2/iam-policy.json
aws iam create-instance-profile --instance-profile-name BudgetCopilotEC2
aws iam add-role-to-instance-profile --instance-profile-name BudgetCopilotEC2 --role-name BudgetCopilotEC2
```

---

## Part 2: Push the container images to ECR (laptop, ~10–15 min)

1. Start Docker Desktop and wait until it says it's running.
2. Build and push all seven images:
   ```powershell
   .\deploy\push-images.ps1 -AccountId $ACCT -Region us-east-1
   ```
   This creates one ECR repository per image (`budget-copilot/auth`, …) and pushes `:latest`.
   It ends with "All images pushed".
3. Optional check: Console → **ECR → Repositories** should list 7 `budget-copilot/*` repos.

---

## Part 3: Launch the server (AWS console, ~10 min)

Console → **EC2 → Launch instance**:

| Setting | Value |
|---|---|
| Name | `budget-copilot` |
| AMI | **Amazon Linux 2023** (64-bit x86) |
| Instance type | **t3.xlarge** (4 vCPU, 16 GB). Use t3.large to save money if you skip load testing |
| Key pair | **Create new key pair** → name `budget-copilot`, type RSA, format `.pem` → it downloads |
| Network settings → Edit | Auto-assign public IP: **Enable** |
| Firewall | Create security group with rules: **SSH (22) from My IP**, **HTTP (80) from Anywhere**, **HTTPS (443) from Anywhere** |
| Storage | **30 GiB** gp3 (the default 8 GiB is too small for the images) |
| Advanced details → IAM instance profile | **BudgetCopilotEC2** |
| Advanced details → Metadata response hop limit | **2** (lets pods use the instance role) |

Click **Launch instance**, open it, and copy its **Public IPv4 address**. That's `<EC2_IP>`.

> The public IP changes if you stop and start the instance. To keep it fixed, allocate an
> **Elastic IP** (EC2 → Elastic IPs → Allocate → Associate with the instance). It's free while
> attached to a running instance.

---

## Part 4: Install and deploy (EC2, ~20 min)

### 4.1 Connect (laptop)
Windows requires the key file to be readable only by you:
```powershell
move $HOME\Downloads\budget-copilot.pem $HOME\.ssh\budget-copilot.pem
icacls $HOME\.ssh\budget-copilot.pem /inheritance:r /grant:r "$($env:USERNAME):(R)"
ssh -i $HOME\.ssh\budget-copilot.pem ec2-user@<EC2_IP>
```

### 4.2 Install k3s (EC2)
```bash
sudo dnf install -y git
git clone https://github.com/Vincenzobean/budget-copilot.git
cd budget-copilot
sudo bash deploy/ec2/bootstrap.sh <ACCOUNT_ID> us-east-1
kubectl get nodes          # should show one node, STATUS Ready
```

### 4.3 Create the secrets (EC2)
Generate three random values (run this three times and keep the outputs):
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```
Create and edit the secrets file:
```bash
cp deploy/k8s/secrets.example.yaml deploy/k8s/secrets.yaml
nano deploy/k8s/secrets.yaml
```
Set:
- `JWT_SECRET`, `POSTGRES_PASSWORD`, `ADMIN_PASSWORD` → the random values
- `ADMIN_EMAIL` → e.g. `admin@budgetcopilot.dev` (it's just a login name)
- `CORS_ORIGINS` → `http://<EC2_IP>`
- `ASSISTANT_MODE` → `local` (Claude on Bedrock; use `mock` if Bedrock access isn't ready yet)
- `AWS_REGION` → `us-east-1`

Save with Ctrl+O, Enter, Ctrl+X. **Write down the admin email and password**: you need them for the
admin page, the smoke test and screenshots. This file is git-ignored, so it never gets committed.

### 4.4 Deploy (EC2)
```bash
bash deploy/ec2/deploy.sh <ACCOUNT_ID> us-east-1
kubectl -n budget-copilot get pods
```
All 12 pods should reach `Running` / `1/1` within 2–3 minutes (Postgres and Kafka start first).
If any are stuck, see **Troubleshooting** at the end.

### 4.5 Verify (laptop)
```powershell
.\.venv\Scripts\python scripts\smoke_test.py --base http://<EC2_IP> --admin-email <ADMIN_EMAIL> --admin-password <ADMIN_PASSWORD>
.\.venv\Scripts\python scripts\seed_demo.py --base http://<EC2_IP>
```
The smoke test should end with `ALL PASSED`, and its chat line should say `mode=local`. Then open
`http://<EC2_IP>`, sign in as `demo@budgetcopilot.dev` / `demo-password-123`, and ask the Copilot:
*"My car needed a $600 repair this week. Can you rebalance my budget?"* You should get a real Claude
reply with a plan card.

---

## Part 5: Measurements and screenshots (laptop + EC2, ~1 h)

### 5.1 Load test: 1 vs 3 replicas
Keep two windows open: SSH (EC2) and PowerShell (laptop). The test runs from your laptop, so the
latencies include your internet round trip; note that in the report.

**(EC2)** Turn off autoscaling and pin 1 replica:
```bash
kubectl -n budget-copilot delete hpa --all
kubectl -n budget-copilot scale deploy/transactions deploy/budget deploy/auth --replicas=1
kubectl -n budget-copilot rollout status deploy/transactions deploy/budget deploy/auth
```
**(laptop)** Create the user pool, then run the first test (~6 min):
```powershell
.\.venv\Scripts\python loadtest\prepare_users.py --host http://<EC2_IP> --count 200
.\.venv\Scripts\python loadtest\run_load.py --host http://<EC2_IP> --label aws-1-replica --users 10 25 50 100 200
```
**(EC2)** Scale to 3:
```bash
kubectl -n budget-copilot scale deploy/transactions deploy/budget deploy/auth --replicas=3
kubectl -n budget-copilot rollout status deploy/transactions deploy/budget deploy/auth
```
**(laptop)** Second test, then the charts:
```powershell
.\.venv\Scripts\python loadtest\run_load.py --host http://<EC2_IP> --label aws-3-replicas --users 10 25 50 100 200
.\.venv\Scripts\python loadtest\analyze.py aws-1-replica aws-3-replicas
```
This rewrites `docs/perf/latency_vs_users.png`, `throughput_vs_users.png` and `results.md`.

Optional auth bottleneck test (shows bcrypt being CPU-bound):
```powershell
.\.venv\Scripts\python loadtest\run_load.py --host http://<EC2_IP> --label aws-auth --scenario auth --users 5 10 20
```
Tokens in the user pool last 1 hour; if a run starts failing with 401s, re-run `prepare_users.py`.

**(EC2)** Restore autoscaling afterwards:
```bash
bash deploy/ec2/deploy.sh <ACCOUNT_ID> us-east-1
```

### 5.2 Screenshots (laptop)
```powershell
.\.venv\Scripts\python scripts\seed_demo.py --base http://<EC2_IP> --reset
$env:ADMIN_EMAIL = "<ADMIN_EMAIL>"; $env:ADMIN_PASSWORD = "<ADMIN_PASSWORD>"
.\.venv\Scripts\python scripts\screenshots.py --base http://<EC2_IP>
```
This overwrites `docs/img/01…08.png` with the AWS version, including real Claude replies.

Also take one manual screenshot of the SSH window showing the cluster:
```bash
kubectl -n budget-copilot get pods,hpa,svc
```
Save it as `docs/img/09-kubernetes.png`.

---

## Part 6: Optional extras

- **HTTPS** (recommended if you'll share the link): follow the header comments in
  `deploy/k8s/optional/traefik-https.yaml`. With no domain, use `<ip-with-dashes>.sslip.io`.
- **AgentCore Runtime** (extra credit for agent-based services): follow `agent/README.md`. Without it the
  agent still runs on Bedrock inside the assistant pod; AgentCore just moves it to a managed runtime.

---

## Part 7: Write-up and presentation

1. **Update `docs/report.md`:**
   - Section 4: replace the preliminary table with `docs/perf/results.md`, and rewrite the findings
     using your AWS numbers. Look at where p50 jumps and where throughput stops growing.
   - Section 3: add the Kubernetes screenshot.
   - Section 7 (post-mortem): rewrite in your own words and add time spent and what surprised you.
   - Section 8 (feedback): write your own opinions.
2. **Slides** (8–10): problem → architecture diagram → services and Kafka → AI agent (+ live demo) →
   Kubernetes on AWS → performance charts → security → post-mortem → feedback.
3. **Rehearse** `docs/demo-script.md` once against the live site, and record a 3-minute screen capture
   as a backup.

## Part 8: Commit, submit, clean up

```powershell
git checkout main
git add docs
git commit -m "Add AWS results, screenshots and final report"
git push
```
Submit https://github.com/Vincenzobean/budget-copilot plus your report.

**After grading**, stop the charges:
```powershell
aws ec2 terminate-instances --instance-ids <INSTANCE_ID>
foreach ($r in "auth","transactions","budget","benchmark","assistant","admin","frontend") {
  aws ecr delete-repository --repository-name budget-copilot/$r --force --region us-east-1 }
```
Also release the Elastic IP if you allocated one: an unattached Elastic IP is billed.

---

## Troubleshooting

| Symptom | Check / fix |
|---|---|
| `'$ACCT' is not recognized as an internal or external command` | You're in Command Prompt. Open PowerShell (type `powershell`) and re-run |
| `not authorized to perform: iam:CreateRole` (or another `iam:` action) | Your IAM user lacks permissions: attach **AdministratorAccess** to it as the root user (step 1.1). On AWS Academy, skip 1.3 and pick `LabInstanceProfile` when launching |
| `push-images.ps1` stops at `aws ecr describe-repositories` with `NativeCommandError` | Old copy of the script: `git pull` to get the fix, then re-run |
| Pods stuck in `ImagePullBackOff` | `sudo /usr/local/bin/refresh-ecr-token` on EC2; confirm the instance has the BudgetCopilotEC2 role and that images exist in ECR |
| Pods in `CrashLoopBackOff` | `kubectl -n budget-copilot logs <pod> --previous`. Usually a typo in `secrets.yaml`; fix it, then `kubectl apply -f deploy/k8s/secrets.yaml` and `kubectl -n budget-copilot rollout restart deployment` |
| Chat says "assistant is unavailable" | `kubectl -n budget-copilot logs deploy/assistant --tail 50`. `AccessDenied` → Bedrock model access or IAM policy (the error names the missing permission); `Unable to locate credentials` → metadata hop limit isn't 2 |
| Site doesn't load in the browser | Security group allows port 80 from 0.0.0.0/0? `kubectl -n kube-system get pods` shows `traefik` Running? |
| Public IP changed | You stopped and started the instance. Use the new IP (and update `CORS_ORIGINS`), or attach an Elastic IP |
| Load test shows 401s | User pool tokens expired (1 h): re-run `prepare_users.py` |
| Out of disk on EC2 | `df -h`; the volume needs to be at least 30 GiB (EC2 → Volumes → Modify) |
