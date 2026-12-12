# Наблюдения и расхождения с планом

Сюда записывается всё, где документация расходится с планом, что оказалось в Preview,
что неудобно. Итоговая сводка появится на этапе 8.

## Этап 0 (документация прочитана 2026-12-12)

### Расхождения и открытые вопросы

1. **MCP-серверы требуют admin-ролей по документации.** Страницы «Use the Cloud Logging
   MCP server» и «Use the Cloud Monitoring MCP server» называют необходимыми
   `roles/mcp.toolUser` + `roles/logging.admin` / `roles/monitoring.admin`. Это противоречит
   требованию «только чтение». Все инструменты серверов — читающие (`list_log_entries`,
   `list_timeseries`, `list_alert_policies`, ...), поэтому на этапе 4 проверим, хватает ли
   `roles/logging.viewer` / `roles/monitoring.viewer`. Результат записать здесь.
2. **REST-метод.** Документация ADK показывает `...reasoningEngines/ID:query`; потоковый
   `:streamQuery` на прочитанных страницах не упомянут. Уточнить на этапе 2 для `ask.sh`.
3. **Agent Identity включается через `v1beta1`** (`http_options=dict(api_version="v1beta1")`),
   а документация называет `v1beta1` каналом Preview-возможностей. При этом quickstart
   использует `identity_type=AGENT_IDENTITY` без пометки Preview. Без этого флага Agent
   Runtime работает под сервисным аккаунтом. Решение (Agent Identity или сервисный
   аккаунт) — на этапе 4, спросить Максима.
4. **uv в документации не упоминается** — везде `pip` и `venv`. Используем `uv` как
   более удобную замену (он установлен), пакеты те же: `google-adk`,
   `google-cloud-aiplatform[agent_engines,adk]>=1.112`.
5. **Модель.** В quickstart Agent Runtime — `gemini-3.5-flash`, в quickstart ADK —
   `gemini-flash-latest`, на странице Agent Identity — `gemini-2.5-flash`. Ни одна не
   названа «недорогой»; выбор и цены сверить на этапе 1.
6. **Старые имена остались.** Ресурс API по-прежнему `reasoningEngines`, команда —
   `adk deploy agent_engine`, переменные — `GOOGLE_CLOUD_AGENT_ENGINE_*`, ссылка на
   регионы из adk.dev ведёт на `agent-builder/locations`.

### Подтверждено

- `us-central1` поддерживает Agent Runtime, Sessions и Memory Bank (и Agent Gateway).
- MCP-серверы Logging (`https://logging.googleapis.com/mcp`) и Monitoring
  (`https://monitoring.googleapis.com/mcp`) включаются вместе с соответствующим API,
  отдельного шага нет. Аутентификация — OAuth 2.0 + IAM.
- Телеметрия агента: `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true`; тексты запросов и
  ответов — отдельно, `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`.
- Python 3.10+ (локально 3.11.15).
