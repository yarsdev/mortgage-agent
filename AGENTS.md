# AGENTS.md

Руководство для ИИ-агентов и разработчиков, работающих с репозиторием `mortgage-agent`.

## О проекте

Бэкенд ипотечного ассистента: FastAPI, PostgreSQL с pgvector, Temporal (workflow заявлений),
калькулятор ипотеки в целых минимальных денежных единицах (`minor_units`).
Пользовательских интерфейсов, кроме Swagger UI (`/docs`) и Temporal UI, нет.

- Python 3.15, зависимости через `uv` (`pyproject.toml`, `uv.lock`).
- Тесты — `pytest`, линтер — `ruff` (line-length 100, правила `E4,E7,E9,F,I`).

## Быстрый старт

```bash
cp .env.example .env   # при необходимости поправьте порты под docker compose
make up                # PostgreSQL (pgvector) + Temporal
make migrate           # Alembic: схема и 5 демо-кредитов
make run               # API на :8000, Swagger — /docs
make worker            # во втором терминале: Temporal worker
make test              # unit-тесты (без Docker и LLM)
make test-integration  # интеграционные тесты (нужен PostgreSQL из compose)
make lint              # ruff
```

Temporal UI: `http://localhost:8233`.

## Важные локальные особенности

- **Порт PostgreSQL.** `docker-compose.yml` публикует базу на `${PG_PORT:-5434}:5432`, а
  значение по умолчанию в `app/core/config.py` — `localhost:5432`. Без `.env` приложение
  получит `connection refused`. В `.env` должны согласованно совпадать `PG_PORT` и порт в
  `DATABASE_URL` (например, оба `5434`). `TEST_DATABASE_URL` тоже должен указывать на этот порт.
- **Версия Temporal.** Используется образ `temporalio/temporal:1.11.0` (внутри UI 2.61.0).
  В UI ≤ 2.57 CSP `'strict-dynamic'` ломает загрузку в Chrome 158+ (пустая страница).
  Не откатывать образ на старые версии.
- **Temporal dev-сервер хранит состояние в памяти.** Пересоздание контейнера Temporal теряет
  запущенные workflow: строки `jobs` в БД остаются (`waiting_human`), но решение по ним
  вернёт `503`. После пересоздания подавайте новые заявления с новым `Idempotency-Key`.
- **Заявления ждут человека.** `PaymentDayChangeWorkflow` висит в `Running` без таймаута,
  пока сотрудник не вызовет `POST /applications/{id}/decision`. Для обработки решения
  обязательно должен быть запущен `make worker` (task queue `mortgage-queue`).
- `needs_human` в `jobs` относится к задачам агента/LLM, а не к заявлениям на смену дня
  платежа (у них `needs_human = false`).

## Архитектура и правила слоёв

```text
app/
  main.py            сборка FastAPI-приложения, lifespan (БД, Temporal-клиент)
  deps.py            DI-зависимости (Settings, Database, сервисы, TemporalGateway)
  core/              конфиг (pydantic-settings) и structlog-логирование
  routes/            HTTP-слой: только валидация, вызов сервисов, маппинг ошибок в HTTP
  services/          сценарии (use cases); оркестрация домена, репозиториев, Temporal, LLM
  domain/            чистая логика без I/O: деньги, ипотека, правила заявлений
  repositories/      только здесь живёт SQL (psycopg, AsyncConnectionPool, dict_row)
  temporal/          workflow, activities, клиент-шлюз (Protocol TemporalGateway)
  workers/           entry point Temporal worker
  agents/, llm/      инструменты агента (OpenAI Agents SDK), вызов и разбор ответа модели
migrations/          Alembic-миграции (raw SQL, без ORM)
tests/unit/          быстрые тесты без Docker и без вызовов модели
tests/integration/   тесты с реальной тестовой БД
```

- **Маршруты не обращаются к SQL** — только к сервисам через зависимости из `app/deps.py`.
- **ORM нет.** SQL — только в `app/repositories/`; соединения — `psycopg` + `AsyncConnectionPool`.
  Миграции — Alembic с `op.execute(...)`, схема при старте приложения не меняется.
- Настройки читаются только через `app.core.config.Settings` (`.env`), не через `os.environ`.
  В тестах настройки внедряются через `create_app(settings=...)` / `app.state`.
- Внешние зависимости (Temporal, БД) в тестах подменяются через `Protocol`-шлюзы
  (`TemporalGateway`) и фикстуры, а не monkeypatch внутренностей.

## Деньги и расчёты

- Деньги — целые `minor_units` (`int`), для рубля это копейки: 1 ₽ = 100 `minor_units`.
- Ставки — целые базисные пункты: 12% = `1200` bp.
- Промежуточные вычисления — `fractions.Fraction`, `float` в денежных расчётах запрещён.
  Округление — `round_half_up` (HALF_UP) один раз в предусмотренной точке.
- Не ломать эталонные значения из `README.md` и `tests/unit/test_mortgage.py`.
- Аннуитетный платёж фиксирован; последний платёж закрывает точный остаток.
- Досрочное погашение: `reduce_term` (платёж тот же, срок короче) и `reduce_payment`
  (новый аннуитет на оставшийся срок).
- Перенос даты платежа: дополнительные проценты за дни, округление один раз за интервал,
  год всегда 365 дней. День платежа 1–31 с переносом на последний день месяца.

## Заявления на смену дня платежа

- Правила: новый день 1–28, отличается от текущего, не чаще раза в 12 календарных месяцев
  по последнему одобренному заявлению (`app/domain/applications.py`).
- `POST /applications/payment-day` требует заголовок `Idempotency-Key`; повтор с тем же
  ключом и телом возвращает ту же задачу, тот же ключ с другим телом — `409`.
- Статусы `jobs`: `queued`, `waiting_human`, `approved`, `rejected`, `failed`.
- Решение: `POST /applications/{id}/decision` → Temporal update `decide` → activity
  `apply_payment_day_decision` → обновление `jobs` и (при одобрении) `loans.payment_day`.
  Повторное решение — `409`.
- Workflow id: `payment-day-change-{job_id}`.
- Код workflow должен оставаться детерминированным: никакого I/O и случайности в workflow,
  всё побочное — в activities.

## Агент и LLM

- Агент построен на OpenAI Agents SDK; по умолчанию LM Studio (`LLM_BASE_URL=http://localhost:1234/v1`).
- HTTP-эндпоинта для чата с агентом пока нет — код в `app/agents/` и `app/services/agent_responses.py`
  не подключён к `app/main.py`.
- Ответ модели — строго JSON-объект `answer`, `amounts`, `confidence`, `needs_human`
  (JSON может быть окружён текстом). Суммы обязаны быть из результатов инструментов или из
  вопроса клиента; при ошибке — повтор в том же диалоге (максимум 2 попытки), затем
  `needs_human = true`. При `confidence` ниже `CONFIDENCE_THRESHOLD` — тоже `needs_human = true`.

## Соглашения по коду

- **Комментарии и docstring’и — на русском языке.** Сообщения об ошибках и тексты API
  остаются на английском, если тесты или существующий контракт на них завязаны.
- Не переводить и не трогать служебные директивы вида `# type: ignore[...]`.
- Следовать стилю окружения: типизация, `from __future__` не используется, импорты
  сортируются `ruff` (`I`).
- Новые миграции — `uv run alembic revision -m "..."`, затем raw SQL в `upgrade`/`downgrade`.
- Денежные `numeric`/`float`-колонки в БД не добавлять — только целые.
- `.env` не коммитить (он в `.gitignore`); актуальный шаблон — `.env.example`.

## Проверка изменений

- Минимум: `make lint` и `make test`.
- При изменении SQL, миграций, HTTP-контрактов, Temporal-сценариев — также
  `make test-integration` (нужен запущенный PostgreSQL из compose).
- Интеграционные тесты создают и удаляют отдельную БД с `test` в имени; не направляйте
  `TEST_DATABASE_URL` на рабочую базу `mortgage`.
