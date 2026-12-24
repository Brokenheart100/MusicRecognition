#!/usr/bin/env bash
set -euo pipefail

: "${API_IMAGE:?API_IMAGE is required}"
: "${WORKER_IMAGE:?WORKER_IMAGE is required}"
: "${WEB_IMAGE:?WEB_IMAGE is required}"
: "${IMAGE_PREFIX:?IMAGE_PREFIX is required}"
: "${IMAGE_TAG:?IMAGE_TAG is required}"

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.server.yaml}"
ENV_FILE="${ENV_FILE:-.env}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:3080/health}"

test -f "${COMPOSE_FILE}"
test -f "${ENV_FILE}"

echo "Deploying ${IMAGE_TAG} on project musicrecognition"
docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" pull redis api worker web
docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" up -d --wait --wait-timeout 300 redis api worker web

for attempt in $(seq 1 10); do
  if curl -fsS --max-time 5 "${HEALTH_URL}" > /dev/null; then
    break
  fi
  if [ "${attempt}" -eq 10 ]; then
    echo "Health check failed: ${HEALTH_URL}" >&2
    docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps >&2 || true
    exit 1
  fi
  sleep 3
done

# The registry keeps every sha tag for rollback. Remove only older local app image tags.
for repo in musicrecognition-api musicrecognition-worker musicrecognition-web; do
  docker image ls --format '{{.Repository}}:{{.Tag}}' \
    | awk -v prefix="${IMAGE_PREFIX}/${repo}:" -v current="${IMAGE_PREFIX}/${repo}:${IMAGE_TAG}" 'index($0, prefix) == 1 && $0 != current { print }' \
    | xargs -r docker image rm || true
done
docker image prune -f > /dev/null || true

docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps
echo "Deployment healthy: ${HEALTH_URL}"
