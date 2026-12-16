# Shared variables of the cloud scripts (sourced, not executed).
PROJECT="${PROJECT:-sre-agent-517521}"
PROJECT_NUMBER="${PROJECT_NUMBER:-$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)')}"
REGION="us-central1"
SERVICE="lowcode"                       # Cloud Run service
REPO="lowcode"                          # Artifact Registry repository
SA_NAME="lowcode-langflow"              # runtime service account
SA="${SA_NAME}@${PROJECT}.iam.gserviceaccount.com"
SQL_INSTANCE="lowcode-db"
SQL_CONNECTION="${PROJECT}:${REGION}:${SQL_INSTANCE}"
IMAGES="${REGION}-docker.pkg.dev/${PROJECT}/${REPO}"
