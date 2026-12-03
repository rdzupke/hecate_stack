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

# Ensure the shared proxy network exists
if ! docker network inspect nginx-net >/dev/null 2>&1; then
  echo "Creating external network: nginx-net"
  docker network create nginx-net
fi

# homebox-net is created by homebox-sam. Creating it here would stop that stack
# from starting, so only check for it before bringing Stash up.
if [ $# -eq 0 ] || [ "$1" = "up" ]; then
  if ! docker network inspect homebox-net >/dev/null 2>&1; then
    echo "Network homebox-net is missing. Start Homebox first: (cd ../homebox-sam && docker compose up -d)" >&2
    exit 1
  fi
fi

if [ $# -eq 0 ]; then
  echo "No arguments provided, performing default production deploy (up -d --build)..."
  docker compose -f "$COMPOSE_FILE" up -d --build
else
  echo "Running: docker compose -f $COMPOSE_FILE $@"
  docker compose -f "$COMPOSE_FILE" "$@"
fi
