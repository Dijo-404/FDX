#!/usr/bin/env sh
set -eu

STACK_NAME=${1:-fdx-production}
AWS_DEPLOY_REGION=${2:-${AWS_REGION:-ap-south-1}}
PROJECT_ROOT=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
RELEASE_ID="release-$(date -u +%Y%m%dT%H%M%SZ)-$$"
RELEASE_PREFIX="deployments/releases/$RELEASE_ID"

for command_name in aws docker jq; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "$command_name is required for publishing." >&2
    exit 1
  fi
done

"$PROJECT_ROOT/tools/verify_models.sh"
umask 077
RELEASE_MANIFEST=$(mktemp)
trap 'rm -f "$RELEASE_MANIFEST"' EXIT HUP INT TERM

stack_output() {
  aws cloudformation describe-stacks \
    --stack-name "$STACK_NAME" \
    --region "$AWS_DEPLOY_REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" \
    --output text
}

API_REPOSITORY=$(stack_output ApiRepositoryUri)
WEB_REPOSITORY=$(stack_output WebRepositoryUri)
ML_REPOSITORY=$(stack_output MlRepositoryUri)
MEDIA_BUCKET=$(stack_output MediaBucketName)
AUTO_SCALING_GROUP=$(stack_output AutoScalingGroupName)
REGISTRY=${API_REPOSITORY%/*}

image_digest() {
  release_digest=$(aws ecr describe-images \
    --repository-name "${1#*/}" \
    --image-ids "imageTag=$RELEASE_ID" \
    --region "$AWS_DEPLOY_REGION" \
    --query 'imageDetails[0].imageDigest' \
    --output text)
  jq -en --arg digest "$release_digest" '$digest | test("^sha256:[0-9a-f]{64}$")' >/dev/null
  printf '%s\n' "$release_digest"
}

DETECTION_MODEL="$PROJECT_ROOT/face-processing/models/detection/retinaface-r50.onnx"
RECOGNITION_MODEL="$PROJECT_ROOT/face-processing/models/recognition/adaface-ir101-ms1mv2.onnx"

aws ecr get-login-password --region "$AWS_DEPLOY_REGION" | docker login --username AWS --password-stdin "$REGISTRY"

docker build -f "$PROJECT_ROOT/backend/Dockerfile" -t "$API_REPOSITORY:$RELEASE_ID" "$PROJECT_ROOT"
docker build -f "$PROJECT_ROOT/webapp/Dockerfile" -t "$WEB_REPOSITORY:$RELEASE_ID" "$PROJECT_ROOT"
docker build -f "$PROJECT_ROOT/face-processing/service/Dockerfile" -t "$ML_REPOSITORY:$RELEASE_ID" "$PROJECT_ROOT"
docker push "$API_REPOSITORY:$RELEASE_ID"
docker push "$WEB_REPOSITORY:$RELEASE_ID"
docker push "$ML_REPOSITORY:$RELEASE_ID"

API_DIGEST=$(image_digest "$API_REPOSITORY")
WEB_DIGEST=$(image_digest "$WEB_REPOSITORY")
ML_DIGEST=$(image_digest "$ML_REPOSITORY")

jq -n \
  --arg release_id "$RELEASE_ID" \
  --arg api_image "$API_REPOSITORY@$API_DIGEST" \
  --arg web_image "$WEB_REPOSITORY@$WEB_DIGEST" \
  --arg ml_image "$ML_REPOSITORY@$ML_DIGEST" \
  --arg compose_key "$RELEASE_PREFIX/compose.cloud.yml" \
  --arg detector_key "$RELEASE_PREFIX/retinaface-r50.onnx" \
  --arg embedder_key "$RELEASE_PREFIX/adaface-ir101-ms1mv2.onnx" \
  '{release_id: $release_id, api_image: $api_image, web_image: $web_image, ml_image: $ml_image, compose_key: $compose_key, detector_key: $detector_key, embedder_key: $embedder_key}' \
  > "$RELEASE_MANIFEST"

aws s3 cp "$DETECTION_MODEL" "s3://$MEDIA_BUCKET/$RELEASE_PREFIX/retinaface-r50.onnx" --region "$AWS_DEPLOY_REGION"
aws s3 cp "$RECOGNITION_MODEL" "s3://$MEDIA_BUCKET/$RELEASE_PREFIX/adaface-ir101-ms1mv2.onnx" --region "$AWS_DEPLOY_REGION"
aws s3 cp "$PROJECT_ROOT/compose.cloud.yml" "s3://$MEDIA_BUCKET/$RELEASE_PREFIX/compose.cloud.yml" --region "$AWS_DEPLOY_REGION"
aws s3 cp "$RELEASE_MANIFEST" "s3://$MEDIA_BUCKET/$RELEASE_PREFIX/release.json" --region "$AWS_DEPLOY_REGION"
aws s3 cp "$RELEASE_MANIFEST" "s3://$MEDIA_BUCKET/deployments/current.json" --region "$AWS_DEPLOY_REGION"

aws autoscaling start-instance-refresh \
  --auto-scaling-group-name "$AUTO_SCALING_GROUP" \
  --preferences MinHealthyPercentage=100,MaxHealthyPercentage=200,InstanceWarmup=600 \
  --region "$AWS_DEPLOY_REGION"

echo "Published $RELEASE_ID to stack $STACK_NAME and started an instance refresh."
