#!/usr/bin/env bash
# One-time setup for an Amazon Linux 2023 EC2 instance (t3.large recommended).
# Use as EC2 user data, or run manually:  sudo bash bootstrap.sh <aws-account-id> <region>
#
# Installs k3s (lightweight Kubernetes with Traefik ingress, metrics-server and a
# local-path storage provisioner), plus a timer that keeps an ECR pull token fresh
# (ECR tokens expire after 12 hours).
set -euo pipefail

ACCOUNT_ID="${1:?usage: bootstrap.sh <aws-account-id> <region>}"
REGION="${2:?usage: bootstrap.sh <aws-account-id> <region>}"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"

dnf install -y git jq >/dev/null   # AWS CLI v2 is preinstalled on Amazon Linux 2023

# --- k3s -------------------------------------------------------------------------------
if ! command -v k3s >/dev/null; then
  curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="--write-kubeconfig-mode 644" sh -
fi
mkdir -p /home/ec2-user/.kube
cp /etc/rancher/k3s/k3s.yaml /home/ec2-user/.kube/config
chown -R ec2-user:ec2-user /home/ec2-user/.kube

# --- ECR credentials for k3s's containerd ---------------------------------------------------
cat >/usr/local/bin/refresh-ecr-token <<EOF
#!/usr/bin/env bash
set -euo pipefail
TOKEN=\$(aws ecr get-login-password --region ${REGION})
cat >/etc/rancher/k3s/registries.yaml <<YAML
configs:
  "${REGISTRY}":
    auth:
      username: AWS
      password: "\${TOKEN}"
YAML
systemctl restart k3s
EOF
chmod +x /usr/local/bin/refresh-ecr-token

cat >/etc/systemd/system/refresh-ecr-token.service <<'EOF'
[Unit]
Description=Refresh ECR pull token for k3s
[Service]
Type=oneshot
ExecStart=/usr/local/bin/refresh-ecr-token
EOF
cat >/etc/systemd/system/refresh-ecr-token.timer <<'EOF'
[Unit]
Description=Refresh ECR pull token every 6 hours
[Timer]
OnBootSec=1min
OnUnitActiveSec=6h
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now refresh-ecr-token.timer
/usr/local/bin/refresh-ecr-token

echo "k3s ready. Next: clone the repo as ec2-user and run deploy/ec2/deploy.sh ${ACCOUNT_ID} ${REGION}"
