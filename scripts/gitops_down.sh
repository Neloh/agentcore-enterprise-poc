#!/usr/bin/env bash
# Remove the local cluster and everything in it.
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
kind delete cluster --name wayfarer
