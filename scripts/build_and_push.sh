#!/usr/bin/env bash
# Build the Lambda image for arm64, tag it with the git commit, push it to ECR.
# Prints the tag at the end: pass it to terraform as -var image_tag=<tag>.
#
#   scripts/build_and_push.sh
#
# Needs: Docker running, AWS CLI logged in, the ECR repo created (terraform),
# and a clean git tree (tags are immutable, so a tag must match committed code).

set -euo pipefail

REGION="ap-south-1"
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

if [[ -n "$(git status --porcelain -- src requirements-lambda.txt Dockerfile)" ]]; then
  echo "Commit your changes in src/, requirements-lambda.txt or Dockerfile first." >&2
  exit 1
fi

TAG="$(git rev-parse --short HEAD)"
REPO_NAME="$(terraform -chdir=terraform/environments/dev output -raw ecr_repository_name)"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${REGION}.amazonaws.com"
IMAGE="${REGISTRY}/${REPO_NAME}:${TAG}"

# Skip the build if this commit is already in ECR (tags are immutable)
if aws ecr describe-images --region "$REGION" --repository-name "$REPO_NAME" \
     --image-ids imageTag="$TAG" >/dev/null 2>&1; then
  echo "Image for commit $TAG is already in ECR."
  echo "TAG=$TAG"
  exit 0
fi

aws ecr get-login-password --region "$REGION" \
  | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null

# --provenance=false: Lambda rejects the multi-manifest images buildx makes by default
docker buildx build --platform linux/arm64 --provenance=false -t "$IMAGE" --load .
docker push "$IMAGE"

echo "Pushed image for commit $TAG"
echo "TAG=$TAG"
