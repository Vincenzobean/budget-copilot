# Build every image and push it to Amazon ECR (run from the repo root on your laptop).
#   .\deploy\push-images.ps1 -AccountId 123456789012 -Region us-east-1 [-Tag v1]
# Requires: Docker, AWS CLI v2 configured with permission to push to ECR.
param(
  [Parameter(Mandatory = $true)][string]$AccountId,
  [Parameter(Mandatory = $true)][string]$Region,
  [string]$Tag = "latest"
)
# Native commands are checked with $LASTEXITCODE. "Stop" would make Windows PowerShell 5.1 abort
# when a redirected native command writes to stderr (e.g. describe-repositories on a missing repo).
$ErrorActionPreference = "Continue"
$registry = "$AccountId.dkr.ecr.$Region.amazonaws.com"

aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $registry
if ($LASTEXITCODE -ne 0) { throw "ECR login failed" }

$images = @{
  "auth"         = @("-f", "services/Dockerfile", "--build-arg", "SERVICE=auth", "services")
  "transactions" = @("-f", "services/Dockerfile", "--build-arg", "SERVICE=transactions", "services")
  "budget"       = @("-f", "services/Dockerfile", "--build-arg", "SERVICE=budget", "services")
  "benchmark"    = @("-f", "services/Dockerfile", "--build-arg", "SERVICE=benchmark", "services")
  "admin"        = @("-f", "services/Dockerfile", "--build-arg", "SERVICE=admin", "services")
  "assistant"    = @("-f", "services/assistant/Dockerfile", ".")
  "frontend"     = @("frontend")
}

foreach ($name in $images.Keys) {
  $repo = "budget-copilot/$name"
  aws ecr describe-repositories --repository-names $repo --region $Region *> $null
  if ($LASTEXITCODE -ne 0) {
    aws ecr create-repository --repository-name $repo --region $Region --image-scanning-configuration scanOnPush=true | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not create ECR repository $repo" }
  }
  $target = "$registry/${repo}:$Tag"
  Write-Host "==> $target"
  # EC2 t3 instances are x86_64; build for that even from an ARM laptop.
  docker build --platform linux/amd64 -t $target @($images[$name])
  if ($LASTEXITCODE -ne 0) { throw "build failed: $name" }
  docker push $target
  if ($LASTEXITCODE -ne 0) { throw "push failed: $name" }
}
Write-Host "All images pushed with tag '$Tag'."
