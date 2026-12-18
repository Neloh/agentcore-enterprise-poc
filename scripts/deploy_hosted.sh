#!/usr/bin/env bash
# Deploy one hosted environment: API stack (Cognito, API Gateway, adapter Lambda, idempotency table)
# and its UI under s3://<site-bucket>/<env>/.
#   scripts/deploy_hosted.sh prod   # UI /prod/ -> API -> runtime endpoint "live"
#   scripts/deploy_hosted.sh dev    # UI /dev/  -> API -> runtime endpoint "staging"
set -euo pipefail
cd "$(dirname "$0")/.."
ENV=${1:?usage: deploy_hosted.sh prod|dev}
case "$ENV" in prod) QUALIFIER=live ;; dev) QUALIFIER=staging ;; *) echo "env must be prod or dev" >&2; exit 2 ;; esac
REGION=${AWS_REGION:-us-east-1}
RUNTIME_ARN=${RUNTIME_ARN:?set RUNTIME_ARN}

out() { aws cloudformation describe-stacks --stack-name "$1" --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }
SITE_BUCKET=$(out wayfarer-hosting SiteBucketName)
ART_BUCKET=$(out wayfarer-hosting ArtifactsBucketName)
SITE_URL=$(out wayfarer-hosting SiteUrl)

./scripts/package_adapter.sh >/dev/null
KEY="adapter/$(git rev-parse --short HEAD)-$(shasum -a 256 dist/adapter.zip | cut -c1-12).zip"
aws s3 cp dist/adapter.zip "s3://$ART_BUCKET/$KEY" --only-show-errors

aws cloudformation deploy --stack-name "wayfarer-api-$ENV" --template-file infra/api.yaml --capabilities CAPABILITY_IAM \
  --parameter-overrides ProjectName="wayfarer-$ENV" RuntimeArn="$RUNTIME_ARN" RuntimeQualifier="$QUALIFIER" \
    CodeBucket="$ART_BUCKET" CodeKey="$KEY" SiteOrigin="$SITE_URL" SitePath="$ENV" \
  --tags project=wayfarer env="$ENV" >/dev/null

python3 - "$ENV" "$SITE_URL" "$(out wayfarer-api-$ENV ApiUrl)" "$(out wayfarer-api-$ENV CognitoDomain)" "$(out wayfarer-api-$ENV UserPoolClientId)" > /tmp/wayfarer-config-$ENV.json <<'PY'
import json, sys
env, site, api, domain, client = sys.argv[1:6]
print(json.dumps({"envLabel": f"{env} (test environment)", "apiUrl": api, "cognitoDomain": domain,
                  "clientId": client, "redirectUri": f"{site}/{env}/index.html"}, indent=2))
PY
aws s3 sync ui/hosted "s3://$SITE_BUCKET/$ENV/" --delete --only-show-errors --exclude "config.json"
aws s3 cp /tmp/wayfarer-config-$ENV.json "s3://$SITE_BUCKET/$ENV/config.json" --content-type application/json --only-show-errors
echo "$ENV: $SITE_URL/$ENV/index.html  (API $(out wayfarer-api-$ENV ApiUrl), runtime endpoint $QUALIFIER)"
