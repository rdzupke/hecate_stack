#!/bin/bash
# Production deployment script for Stash (Homebox AI Ingest)
# Used for deploys and automated restarts (e.g. ops/borg-backup.sh)

set -e

# Always run from the directory containing this script
cd "$(dirname "$0")"

COMPOSE_FILE="compose.yml"
if [ ! -f "$COMPOSE_FILE" ]; then
  COMPOSE_FILE="docker-compose.yml"
fi

# Ensure required external networks exist
for net in "nginx-net" "homebox-net"; do
  if ! docker network inspect "$net" >/dev/null 2>&1; then
    echo "Creating external network: $net"
    docker network create "$net"
  fi
done

if [ $# -eq 0 ]; then
  echo "No arguments provided, performing default production deploy (up -d --build)..."
  docker compose -f "$COMPOSE_FILE" up -d --build
else
  echo "Running: docker compose -f $COMPOSE_FILE $@"
  docker compose -f "$COMPOSE_FILE" "$@"
fi
