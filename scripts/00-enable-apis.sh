#!/usr/bin/env bash
# Этап 0. Включает API, нужные демо-проекту. Идемпотентно: повторный запуск ничего не ломает.
# Включение API само по себе денег не стоит.

source "$(dirname "$0")/env.sh"

APIS=(
  aiplatform.googleapis.com            # Agent Platform: Agent Runtime, Sessions, Memory Bank, Gemini
  cloudresourcemanager.googleapis.com  # требует документация ADK для развёртывания
  storage.googleapis.com               # staging-бакет для развёртывания агента
  run.googleapis.com                   # Cloud Run: patient и web
  cloudbuild.googleapis.com            # сборка контейнеров при `gcloud run deploy --source`
  artifactregistry.googleapis.com      # хранение собранных образов
  cloudscheduler.googleapis.com        # генератор нагрузки
  logging.googleapis.com               # логи + удалённый MCP-сервер Cloud Logging
  monitoring.googleapis.com            # метрики + удалённый MCP-сервер Cloud Monitoring
  cloudtrace.googleapis.com            # трейсы агента
  telemetry.googleapis.com             # приём OpenTelemetry (OTLP) от агента
  iam.googleapis.com                   # сервисные аккаунты
)

# Один вызов на весь список (комментарии внутри массива bash отбрасывает сам).
gcloud services enable "${APIS[@]}" --project="${PROJECT_ID}"

echo ">> Включённые API из списка:"
gcloud services list --enabled --project="${PROJECT_ID}" --format='value(config.name)' \
  | grep -xE "$(IFS='|'; echo "${APIS[*]}")" | sort
