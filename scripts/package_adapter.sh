#!/usr/bin/env bash
# Build dist/adapter.zip for the adapter Lambda. boto3 comes from the Lambda runtime.
set -euo pipefail
cd "$(dirname "$0")/../services/adapter"
mkdir -p ../../dist
rm -f ../../dist/adapter.zip
zip -qr ../../dist/adapter.zip adapter -x "*/__pycache__/*" "*.pyc"
echo "dist/adapter.zip built ($(du -h ../../dist/adapter.zip | cut -f1))"
