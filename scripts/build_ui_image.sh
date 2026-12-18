#!/usr/bin/env bash
# Build the UI image and load it into the kind cluster. Tag must match deploy/gitops/apps/ui/ui.yaml.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
TAG=$(grep -oE 'wayfarer-ui:[0-9.]+' deploy/gitops/apps/ui/ui.yaml | head -1)
docker build --platform linux/arm64 -f ui/Dockerfile -t "$TAG" .
kind load docker-image "$TAG" --name wayfarer
echo "loaded $TAG into kind"
