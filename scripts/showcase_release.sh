#!/usr/bin/env bash
set -euo pipefail

foundation=secure-database-showcase
service="$foundation-service"
export AWS_PAGER=""
: "${SUPABASE_PROJECT_URL:?Set SUPABASE_PROJECT_URL}"
: "${SUPABASE_PUBLISHABLE_KEY:?Set SUPABASE_PUBLISHABLE_KEY}"

outputs=$(aws cloudformation describe-stacks --stack-name "$foundation" \
  --query 'Stacks[0].Outputs' --output json)
output() {
  jq -er --arg name "$1" '.[] | select(.OutputKey == $name) | .OutputValue' <<< "$outputs"
}
cluster=$(output Cluster)
repository=$(output RepositoryUri)
repository_name=$(output RepositoryName)
subnet=$(output PublicSubnet)
security_group=$(output TaskSecurityGroup)
log_group=$(output Logs)

tag="git-${GITHUB_SHA:?GITHUB_SHA is required}"
digest=$(aws ecr batch-get-image --repository-name "$repository_name" --image-ids imageTag="$tag" \
  --query 'images[0].imageId.imageDigest' --output text)
if [[ "$digest" == None ]]; then
  aws ecr get-login-password | docker login --username AWS --password-stdin "${repository%%/*}"
  docker build --platform linux/amd64 --tag "$repository:$tag" .
  docker push "$repository:$tag"
  digest=$(aws ecr describe-images --repository-name "$repository_name" --image-ids imageTag="$tag" \
    --query 'imageDetails[0].imageDigest' --output text)
fi
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
image="$repository@$digest"

task_definition=$(aws ecs register-task-definition --family "$foundation-migration" \
  --requires-compatibilities FARGATE --network-mode awsvpc --cpu 256 --memory 1024 \
  --execution-role-arn "$(output MigrationExecutionRole)" \
  --container-definitions "$(jq -n --arg image "$image" --arg secret "$(output MigrationSecretArn)" \
    --arg logs "$log_group" --arg region "$AWS_REGION" '[{
      name: "migration", image: $image, essential: true,
      command: ["python", "-m", "app.services.migrations"],
      secrets: [{name: "MIGRATION_DATABASE_URL", valueFrom: $secret}],
      logConfiguration: {logDriver: "awslogs", options: {
        "awslogs-group": $logs, "awslogs-region": $region, "awslogs-stream-prefix": "release"
      }}
    }]')" --query 'taskDefinition.taskDefinitionArn' --output text)

launch=$(aws ecs run-task --cluster "$cluster" --task-definition "$task_definition" \
  --launch-type FARGATE --platform-version 1.4.0 \
  --network-configuration "awsvpcConfiguration={subnets=[$subnet],securityGroups=[$security_group],assignPublicIp=ENABLED}")
if ! task=$(jq -er '.tasks[0].taskArn' <<< "$launch"); then
  jq -c '.failures' <<< "$launch" >&2
  exit 1
fi
aws ecs wait tasks-stopped --cluster "$cluster" --tasks "$task"
exit_code=$(aws ecs describe-tasks --cluster "$cluster" --tasks "$task" \
  --query 'tasks[0].containers[0].exitCode' --output text)
if [[ "$exit_code" != 0 ]]; then
  echo "Alembic failed. See $log_group, stream release/migration/${task##*/}." >&2
  exit 1
fi

desired=$(aws ecs describe-services --cluster "$cluster" --services "$service" \
  --query 'services[0].desiredCount' --output text)
aws cloudformation deploy --stack-name "$service" --template-file deploy/showcase/service.yaml \
  --no-fail-on-empty-changeset --parameter-overrides \
  "Cluster=$cluster" "PublicSubnet=$subnet" "TaskSecurityGroup=$security_group" \
  "Logs=$log_group" "ServingExecutionRole=$(output ServingExecutionRole)" \
  "AppSecretArn=$(output AppSecretArn)" "TunnelSecretArn=$(output TunnelSecretArn)" \
  "AppImage=$image" \
  "BaseUrl=${BASE_URL:-https://mcpb.mohamedasifs.tech}" "SupabaseProjectUrl=$SUPABASE_PROJECT_URL" \
  "FrontendUrl=${FRONTEND_URL:-}" \
  "SupabasePublishableKey=$SUPABASE_PUBLISHABLE_KEY" \
  "SupabaseJwtAlgorithm=${SUPABASE_JWT_ALGORITHM:-ES256}" \
  "DesiredCount=${desired/None/0}"
