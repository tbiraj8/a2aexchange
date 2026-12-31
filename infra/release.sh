#!/bin/sh
# Run from any directory. Infrastructure mutations are CloudFormation-only.
set -eu
cd "$(dirname "$0")/.."
export AWS_REGION=us-east-1 AWS_DEFAULT_REGION=us-east-1 AWS_PAGER=""
stack=a2aexchange-site
domain=a2aexchange.net
dist=frontend/dist-hosted
action=${1:-check}

check() {
    (cd frontend && npm run build:hosted)
    cfn-lint -r us-east-1 -t infra/site.yaml
    python3 infra/check.py
    if command -v cfn-guard >/dev/null; then
        for name in site pilot/artifacts pilot/stack; do
            cfn-guard validate -r "infra/$name.guard" -d "infra/$name.yaml"
        done
    elif [ "${CI:-}" = true ] || [ "$action" != check ]; then
        echo "CloudFormation Guard is required for CI and releases." >&2
        exit 1
    else
        echo "cfn-guard unavailable. Separate Guard policy evaluation skipped." >&2
    fi
    node infra/test-site.mjs
}

zone_id() {
    zone=$(aws route53 list-hosted-zones-by-name --dns-name "$domain" \
        --query "HostedZones[?Name=='$domain.' && Config.PrivateZone==\`false\`].Id" --output text)
    case "$zone" in
        /hostedzone/Z*) zone=${zone#/hostedzone/} ;;
        *) echo "Expected one public zone for $domain" >&2; exit 1 ;;
    esac
    case "$zone" in *[!A-Z0-9]*) echo "Ambiguous hosted zone" >&2; exit 1 ;; esac
    names=$(aws route53 get-hosted-zone --id "$zone" --query DelegationSet.NameServers --output text |
        tr '\t' '\n' | sed 's/\.$//' | sort)
    public=$(dig +short NS "$domain" | sed 's/\.$//' | sort)
    if [ -z "$names" ] || [ "$names" != "$public" ]; then
        echo "Delegation mismatch, refusing to proceed" >&2; exit 1
    fi
}

output() {
    aws cloudformation describe-stacks --stack-name "$stack" \
        --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

verify() {
    origin=$(output DistributionDomain)
    case "$origin" in *.cloudfront.net) ;; *) exit 1 ;; esac
    curl -fsS --max-time 30 "https://$origin/" | cmp - "$dist/index.html"
    for page in demo quickstart protocol about security how-it-works benchmarks developers developer-portal api-reference; do
        curl -fsS --max-time 30 "https://$origin/$page" | cmp - "$dist/$page.html"
    done
    curl -fsS --max-time 30 "https://$origin/openapi.json" | cmp - "$dist/openapi.json"
    curl -fsS --max-time 30 "https://$origin/favicon.ico" | cmp - "$dist/favicon.ico"
    echo "Distribution pages match local build"
}

plan() {
    zone_id
    aws cloudformation deploy --no-execute-changeset --stack-name "$stack" \
        --template-file infra/site.yaml --parameter-overrides HostedZoneId="$zone" Publish="$1" \
        --tags Project=a2aexchange
}

case "$action" in
    check) check ;;
    prepare)
        check
        zone_id
        existing=$(aws route53 list-resource-record-sets --hosted-zone-id "$zone" \
          --query "ResourceRecordSets[?Name=='$domain.' && (Type=='A' || Type=='AAAA')].Type" --output text)
        if [ -n "$existing" ]; then
            echo "Apex already routed. Use update for an existing published stack." >&2
            exit 1
        fi
        plan no ;;
    upload)
        check
        distribution=$(output DistributionId)
        case "$distribution" in
            [!E]*|E|""|*[!ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789]*)
                echo "Missing distribution ID. Apply the site stack update before upload." >&2
                exit 1 ;;
        esac
        bucket=$(output Bucket)
        case "$bucket" in a2aexchange-site-site-*) ;; *) echo "Unexpected bucket" >&2; exit 1 ;; esac
        # Upload build artifacts only. Keep old asset URLs valid for cached HTML.
        aws s3 cp "$dist/assets/" "s3://$bucket/assets/" --recursive --no-follow-symlinks \
            --cache-control 'public,max-age=31536000,immutable' --only-show-errors
        aws s3 cp "$dist/favicon.ico" "s3://$bucket/favicon.ico" --content-type image/x-icon \
            --cache-control 'public,max-age=60' --only-show-errors
        aws s3 cp "$dist/openapi.json" "s3://$bucket/openapi.json" --content-type application/json \
            --cache-control 'public,max-age=60' --only-show-errors
        for page in demo quickstart protocol about security how-it-works benchmarks developers developer-portal api-reference; do
            aws s3 cp "$dist/$page.html" "s3://$bucket/$page" --content-type text/html \
                --cache-control 'public,max-age=60' --only-show-errors
        done
        aws s3 cp "$dist/index.html" "s3://$bucket/index.html" --content-type text/html \
            --cache-control 'public,max-age=60' --only-show-errors
        invalidation=$(aws cloudfront create-invalidation --distribution-id "$distribution" \
            --paths / /index.html /favicon.ico /openapi.json /demo /quickstart /protocol /about \
              /security /how-it-works /benchmarks /developers /developer-portal /api-reference \
            --query Invalidation.Id --output text)
        aws cloudfront wait invalidation-completed --distribution-id "$distribution" --id "$invalidation" ;;
    publish)
        check
        verify
        plan yes ;;
    update)
        check
        published=$(aws cloudformation describe-stacks --stack-name "$stack" \
          --query "Stacks[0].Parameters[?ParameterKey=='Publish'].ParameterValue" --output text)
        case "$published" in yes|no) plan "$published" ;; *) exit 1 ;; esac ;;
    *) echo "Usage: sh infra/release.sh check|prepare|upload|publish|update" >&2; exit 2 ;;
esac
