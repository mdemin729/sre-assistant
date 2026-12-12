#!/usr/bin/env bash
# Общие переменные для всех скриптов. Подключается так:  source "$(dirname "$0")/env.sh"
# Секретов здесь нет и быть не должно.

set -euo pipefail

# Проект берём из активной конфигурации gcloud, чтобы не хранить его в git.
# Переопределить можно переменной окружения PROJECT_ID.
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "Не задан проект: выполните 'gcloud config set project <ID>' или задайте PROJECT_ID" >&2
  exit 1
fi

# us-central1: по таблице регионов поддерживает Agent Runtime, Sessions и Memory Bank.
REGION="${REGION:-us-central1}"

PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"

export PROJECT_ID REGION PROJECT_NUMBER
echo ">> проект=${PROJECT_ID} (${PROJECT_NUMBER}), регион=${REGION}" >&2
