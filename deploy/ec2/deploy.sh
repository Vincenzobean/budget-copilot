#!/usr/bin/env bash
# Deploy (or update) the app on the k3s node. Run from the repo root on the EC2 instance:
#   bash deploy/ec2/deploy.sh <aws-account-id> <region> [tag]
# Requires deploy/k8s/secrets.yaml (copy secrets.example.yaml and fill it in).
set -euo pipefail

ACCOUNT_ID="${1:?usage: deploy.sh <aws-account-id> <region> [tag]}"
REGION="${2:?usage: deploy.sh <aws-account-id> <region> [tag]}"
TAG="${3:-latest}"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"
SERVICES="auth transactions budget benchmark assistant admin frontend"
K8S_DIR="$(cd "$(dirname "$0")/../k8s" && pwd)"

[[ -f "${K8S_DIR}/secrets.yaml" ]] || { echo "Missing ${K8S_DIR}/secrets.yaml"; exit 1; }

# Generate an overlay with the ECR image names so the committed kustomization stays generic.
# It sits next to deploy/k8s (git-ignored) because kustomize only loads bases by relative path.
OVERLAY="$(cd "${K8S_DIR}/.." && pwd)/.overlay"
mkdir -p "${OVERLAY}"
{
  echo "apiVersion: kustomize.config.k8s.io/v1beta1"
  echo "kind: Kustomization"
  echo "resources: [\"../k8s\"]"
  echo "images:"
  for s in ${SERVICES}; do
    echo "  - { name: budget-copilot/${s}, newName: ${REGISTRY}/budget-copilot/${s}, newTag: \"${TAG}\" }"
  done
} >"${OVERLAY}/kustomization.yaml"

kubectl apply -f "${K8S_DIR}/00-namespace.yaml"
kubectl apply -f "${K8S_DIR}/secrets.yaml"
kubectl apply -k "${OVERLAY}"

# Restart so pods pick up a re-pushed tag like "latest".
kubectl -n budget-copilot rollout restart deployment
kubectl -n budget-copilot rollout status deployment --timeout=300s
kubectl -n budget-copilot get pods -o wide
echo "Deployed. Public URL: http://$(curl -s http://checkip.amazonaws.com)"
