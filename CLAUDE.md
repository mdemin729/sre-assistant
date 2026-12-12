# SRE-ассистент на Gemini Enterprise Agent Platform — правила работы

Демо-проект для оценки платформы Google Cloud вокруг агента (развёртывание, сессии,
трейсы, аудит, память, MCP). Описание сценария — в `README.md`. Отвечать по-русски.

Владелец: Максим, senior-разработчик (Java/Scala/C#), с Python знаком поверхностно.

## Принцип

Максимум работы выполняет Google Cloud. Сторонние сервисы не используем. Библиотеки —
только от Google (ADK, Agent Platform SDK) и их зависимости. Никаких LangChain,
Langfuse, собственных хранилищ.

## Правила

1. **Не полагаться на память о продуктах Google.** Перед каждым этапом сверяться с
   актуальной документацией (ссылки ниже). Если документация расходится с планом —
   права документация; расхождение записать в `docs/FINDINGS.md`.
2. **Аутентификация только через gcloud и ADC.** Не создавать ключи сервисных
   аккаунтов, не писать токены и секреты в файлы и в git.
3. **Перед первой изменяющей командой** показать `gcloud config list` и
   `gcloud projects describe <id>` и дождаться подтверждения проекта. Все команды —
   только в этом проекте.
4. **Минимальные права.** Отдельные сервисные аккаунты (или Agent Identity) для агента
   и веб-чата: только чтение логов/метрик и вызов агента. Каждую выданную роль
   записывать в `docs/IAM.md` с объяснением.
5. **Инфраструктура как скрипты.** Всё, что делается через gcloud, — идемпотентные
   скрипты в `scripts/` (`00-enable-apis.sh`, `10-deploy-patient.sh`, ...). Без Terraform.
   Общие переменные — в `scripts/env.sh`.
6. **Останавливаться после каждого этапа:** что сделано, как проверить руками, что
   посмотреть в консоли (прямые ссылки). Продолжать после «дальше».
7. **Стоимость.** Недорогая актуальная модель Gemini из документации, минимальные
   размеры Cloud Run, scale-to-zero. О ресурсах с постоянной оплатой предупреждать.
8. **Preview / недоступно в регионе / требует отдельного включения** — не обходить
   сторонними средствами: записать в `docs/FINDINGS.md` и спросить.
9. **Код простой и читаемый**, с комментариями там, где поведение ADK неочевидно для
   человека с опытом Java. Коммит после каждого этапа.
10. Агент работает **только на чтение**: ничего не чинит и не меняет в проекте.
11. `scripts/99-teardown.sh` не запускать без прямой команды.

## Документация

- https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/runtime/quickstart-adk
- https://adk.dev/deploy/agent-runtime/deploy/
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/observability/overview
- https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/observability/traces
- https://docs.cloud.google.com/logging/docs/use-logging-mcp
- https://docs.cloud.google.com/monitoring/docs/use-monitoring-mcp
- Регионы: https://docs.cloud.google.com/gemini/platform/resources/agent-locations
- Sessions: https://docs.cloud.google.com/gemini/platform/scale/sessions
- Memory Bank: https://docs.cloud.google.com/gemini/platform/scale/memory-bank
- Agent Identity: https://docs.cloud.google.com/gemini/platform/scale/runtime/agent-identity

## Этапы

0 подготовка · 1 агент локально · 2 развёртывание в Agent Runtime · 3 «пациент» и
нагрузка · 4 MCP Logging/Monitoring · 5 Sessions и Memory Bank · 6 веб-чат ·
7 экскурсия по аудиту (`docs/TOUR.md`) · 8 итоги и уборка.

Текущее состояние вести в `README.md` (раздел «Статус»).
