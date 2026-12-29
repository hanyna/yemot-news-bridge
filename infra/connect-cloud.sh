#!/usr/bin/env bash
# One-time setup, to be run by the Google Cloud project owner in Cloud Shell.
# Creates a strictly scoped federation for a read-only VM status check.
set -Eeuo pipefail
umask 077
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
PROJECT_ID="$(gcloud config get-value project 2>/dev/null || true)"
if [[ ! "$PROJECT_ID" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]]; then
  echo 'בחר את פרויקט הקו לפי המספר שמשמאל'
  mapfile -t ids < <(gcloud projects list --format='value(projectId)' --limit=100)
  (( ${#ids[@]} > 0 )) || fail 'No accessible projects. Select the project in Cloud Shell first.'
  PS3='מספר הפרויקט ברשימה > '
  select PROJECT_ID in "${ids[@]}"; do
    if [[ -n "$PROJECT_ID" ]]; then break; fi
  done
fi
[[ "$PROJECT_ID" =~ ^[a-z][a-z0-9-]{4,28}[a-z0-9]$ ]] || fail 'Select the correct project first.'
vm_info="$(gcloud compute instances describe "$VM" --project="$PROJECT_ID" --zone="$ZONE" --format='value(name,id,status)')" || fail 'VM not found in this project. No changes made.'
read -r verified instance status <<< "$vm_info"
[[ "$verified" == "$VM" && "$instance" =~ ^[0-9]+$ && "$status" =~ ^[A-Z_]+$ ]] || fail 'Cannot verify VM identity.'
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
[[ "$PROJECT_NUMBER" =~ ^[0-9]{1,20}$ ]] || fail 'Invalid project number.'
SA_EMAIL="$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"
printf 'Project %s, VM %s, zone %s\n' "$PROJECT_ID" "$VM" "$ZONE"
echo "VM_STATUS=$status"
filter="resource.type=\"gce_instance\" AND resource.labels.instance_id=\"$instance\" AND severity>=ERROR"
if lines="$(gcloud logging read "$filter" --project="$PROJECT_ID" --freshness=24h --limit=200 --format='value(severity)' --quiet 2>/dev/null)"; then
  count="$(awk 'NF {n++} END {print n+0}' <<< "$lines")"
  echo "CLOUD_ERRORS_24H_MAX200=$count"
else
  echo 'CLOUD_ERRORS_24H_MAX200=unavailable'
fi
echo 'החיבור יפעיל את ממשקי הזיהוי בגוגל ויתיר לחשבון השירות לקרוא את פרטי המכונה הזו בלבד.'
echo 'רק בעל המאגר יוכל להפעיל את הבדיקה בגיטאב. התוצאה הציבורית תכלול את מצב המכונה.'
echo 'אין גישה לכתיבה למכונה, לחיבור SSH או ליומנים דרך גיטאב.'
read -r -p 'להקים את החיבור? להמשך הקלד 1 ולחץ Enter, לביטול Enter > ' confirm
[[ "$confirm" == 1 ]] || { echo CANCELLED; exit 0; }
gcloud services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project="$PROJECT_ID" --quiet >/dev/null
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
  --permissions=compute.instances.get --stage=GA --quiet >/dev/null
gcloud iam service-accounts create "$SA_NAME" --project="$PROJECT_ID" \
  --display-name='Yemot GitHub status reader' --quiet >/dev/null
gcloud iam workload-identity-pools create "$POOL" --project="$PROJECT_ID" \
  --location=global --display-name='Yemot status federation' --quiet >/dev/null
CONDITION="assertion.actor_id == '213501294' && assertion.repository_owner_id == '213501294' && assertion.repository_id == '1375467849' && assertion.ref == 'refs/heads/main' && assertion.event_name == 'workflow_dispatch' && assertion.workflow_ref == 'hanyna/yemot-news-bridge/.github/workflows/cloud-server-status.yml@refs/heads/main'"
gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
  --project="$PROJECT_ID" --location=global --workload-identity-pool="$POOL" \
  --display-name='GitHub status workflow' \
  --issuer-uri='https://token.actions.githubusercontent.com/' \
  --attribute-mapping='google.subject=assertion.sub,attribute.repository_id=assertion.repository_id' \
  --attribute-condition="$CONDITION" --quiet >/dev/null
PRINCIPAL="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL/attribute.repository_id/1375467849"
for delay in 1 2 4 8 16 32; do
  if gcloud iam service-accounts describe "$SA_EMAIL" --project="$PROJECT_ID" >/dev/null 2>&1; then break; fi
  sleep "$delay"
done
gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" --project="$PROJECT_ID" \
  --member="$PRINCIPAL" --role=roles/iam.workloadIdentityUser --condition=None --quiet >/dev/null
gcloud compute instances add-iam-policy-binding "$VM" --zone="$ZONE" --project="$PROJECT_ID" \
  --member="serviceAccount:$SA_EMAIL" --role="projects/$PROJECT_ID/roles/$ROLE" --condition=None --quiet >/dev/null
echo 'SETUP_COMPLETE'
printf 'PROJECT_ID=%s\nPROJECT_NUMBER=%s\n' "$PROJECT_ID" "$PROJECT_NUMBER"
printf 'VM_STATUS=%s\nCLOUD_ERRORS_24H_MAX200=%s\n' "$status" "${count:-unavailable}"
echo 'אין לשלוח סיסמאות, קודי אימות או מפתחות.'
