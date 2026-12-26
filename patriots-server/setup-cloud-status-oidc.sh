#!/usr/bin/env bash
# One-time setup, to be run by the Google Cloud project owner in Cloud Shell.
# Creates a strictly scoped federation for a read-only VM status check.
set -Eeuo pipefail
export CLOUDSDK_CORE_DISABLE_PROMPTS=1
VM=patriots
ZONE=us-central1-a
POOL=yemot-status-v1
PROVIDER=github
SA_NAME=yemot-status-1375467849
ROLE=YemotVmStatusReaderV1
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
trap 'printf "\nSetup stopped. Some resources may have been created. Do not rerun blindly; review the error and existing resources first.\n" >&2' ERR
command -v gcloud >/dev/null || fail 'Run this in Google Cloud Shell.'
PROJECT_ID="$(gcloud config get-value project 2>/dev/null)"
[[ "$PROJECT_ID" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] || fail 'Select the Google Cloud project that contains the existing VM first.'
VM_NAME="$(gcloud compute instances describe "$VM" --project="$PROJECT_ID" --zone="$ZONE" --format='value(name)')"
[[ "$VM_NAME" == "$VM" ]] || fail 'The expected VM was not found.'
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
[[ "$PROJECT_NUMBER" =~ ^[0-9]{1,20}$ ]] || fail 'Invalid Google Cloud project number.'
SA_EMAIL="$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"
printf 'Target: project %s, zone %s, instance %s\n' "$PROJECT_ID" "$ZONE" "$VM"
printf 'Creating read-only access; no SSH, VM restart, or firewall modifications.\n'
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project="$PROJECT_ID" --quiet
# Never reuse a potentially differently configured identity or role.
if gcloud iam roles describe "$ROLE" --project="$PROJECT_ID" >/dev/null 2>&1; then
  fail 'The custom role already exists. Review existing setup before continuing.'
fi
if gcloud iam service-accounts describe "$SA_EMAIL" --project="$PROJECT_ID" >/dev/null 2>&1; then
  fail 'The service account already exists. Review existing setup before continuing.'
fi
if gcloud iam workload-identity-pools describe "$POOL" --project="$PROJECT_ID" --location=global >/dev/null 2>&1; then
  fail 'The identity pool already exists. Review existing setup before continuing.'
fi
gcloud iam roles create "$ROLE" --project="$PROJECT_ID" \
  --title='Yemot VM status reader' --description='Read one instance resource, no write access' \
  --permissions=compute.instances.get --stage=GA --quiet
gcloud iam service-accounts create "$SA_NAME" --project="$PROJECT_ID" \
  --display-name='Yemot GitHub status reader' --quiet
gcloud iam workload-identity-pools create "$POOL" --project="$PROJECT_ID" \
  --location=global --display-name='Yemot status federation' --quiet
CONDITION="assertion.repository_owner_id == '213501294' && assertion.repository_id == '1375467849' && assertion.ref == 'refs/heads/main' && assertion.event_name == 'workflow_dispatch' && assertion.workflow_ref == 'hanyna/yemot-news-bridge/.github/workflows/cloud-server-status.yml@refs/heads/main'"
gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
  --project="$PROJECT_ID" --location=global --workload-identity-pool="$POOL" \
  --display-name='GitHub status workflow' \
  --issuer-uri='https://token.actions.githubusercontent.com/' \
  --attribute-mapping='google.subject=assertion.sub,attribute.repository_id=assertion.repository_id' \
  --attribute-condition="$CONDITION" --quiet
PRINCIPAL="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL/attribute.repository_id/1375467849"
gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" --project="$PROJECT_ID" \
  --member="$PRINCIPAL" --role=roles/iam.workloadIdentityUser --condition=None --quiet
gcloud compute instances add-iam-policy-binding "$VM" --zone="$ZONE" --project="$PROJECT_ID" \
  --member="serviceAccount:$SA_EMAIL" --role="projects/$PROJECT_ID/roles/$ROLE" --condition=None --quiet
printf '\nSETUP_COMPLETE\nPROJECT_ID=%s\nPROJECT_NUMBER=%s\n' "$PROJECT_ID" "$PROJECT_NUMBER"
printf 'Return the two project identifiers only. Allow several minutes for IAM propagation.\n'
