# SRE-ассистент на Gemini Enterprise Agent Platform

Демонстрационный проект для оценки возможностей Google Cloud для агентских систем.
Важен не сам агент, а платформа вокруг него: развёртывание в управляемой среде,
сессии, трейсы и журналы, аудит, долговременная память, подключение данных через MCP.

## Сценарий

Чат, в котором можно спросить о состоянии демонстрационного сервиса; агент отвечает,
опираясь на реальные логи и метрики этого же проекта.

| Компонент | Где | Что делает |
|---|---|---|
| `patient/` | Cloud Run | HTTP-сервис с `/ok`, `/slow`, `/error` и `POST /fault?mode=errors\|latency\|off`; пишет JSON-логи |
| Генератор нагрузки | Cloud Scheduler | Раз в минуту дёргает эндпоинты «пациента» |
| `agent/` | Agent Runtime | ADK-агент (Python): MCP Cloud Logging, MCP Cloud Monitoring, поиск по ранбукам, Sessions, Memory Bank. Только чтение |
| `web/` | Cloud Run (приватный) | Одна HTML-страница + бэкенд-прокси к агенту; открывается через `gcloud run services proxy` |
| `scripts/ask.sh` | локально | Вопрос агенту через REST API и `curl` |

Демонстрация: включить сбой `errors` → спросить «что происходит с patient?» → агент
находит всплеск 5xx, сверяется с ранбуком, предлагает действия → выключить сбой,
попросить сохранить вывод → в новой сессии спросить «были ли похожие инциденты?» и
получить ответ из Memory Bank.

## Структура

```
agent/      ADK-агент и ранбуки
patient/    сервис-«пациент»
web/        веб-чат
scripts/    идемпотентные скрипты gcloud (00-..., 10-..., 99-teardown.sh)
docs/       FINDINGS.md (наблюдения), IAM.md (выданные роли), TOUR.md (экскурсия)
```

## Настройка

Все скрипты читают `scripts/env.sh`. Проект берётся из `gcloud config`, регион по
умолчанию `us-central1`. Скрипты написаны на bash (на Windows — Git Bash).

```bash
gcloud auth login
gcloud auth application-default login
gcloud config set project <PROJECT_ID>
bash scripts/00-enable-apis.sh
```

## Статус

- [x] Этап 0. Подготовка — проект `sre-agent-517521`, регион `us-central1`, API включены
- [ ] Этап 1. Агент локально
- [ ] Этап 2. Развёртывание в Agent Runtime
- [ ] Этап 3. «Пациент» и нагрузка
- [ ] Этап 4. MCP Logging / Monitoring
- [ ] Этап 5. Sessions и Memory Bank
- [ ] Этап 6. Веб-чат
- [ ] Этап 7. Экскурсия по аудиту и наблюдаемости
- [ ] Этап 8. Итоги и уборка
