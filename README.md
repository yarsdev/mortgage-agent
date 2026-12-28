# mortgage-agent

Каркас ипотечного ассистента: FastAPI, PostgreSQL с pgvector, Temporal в Docker Compose
и калькулятор ипотеки в целых минимальных денежных единицах (`minor_units`).

## Быстрый старт

Нужны `uv` и Docker.

```bash
cp .env.example .env   # опционально: значения по умолчанию совпадают с compose
make up                # pgvector PostgreSQL + Temporal
make migrate           # Alembic: расширение vector, таблицы loans и jobs, 5 тестовых кредитов
make run               # http://localhost:8000, документация /docs
make worker            # Temporal worker для заявлений на смену дня платежа
```

Проверка:

```bash
curl http://localhost:8000/health/live
curl http://localhost:8000/health/ready
curl http://localhost:8000/api/loans
```

Temporal UI запускается отдельно: `make up-ui`, затем http://localhost:8233.
Readiness приложения проверяет только PostgreSQL. Для обработки заявлений на смену
дня платежа запустите воркер `make worker`: он выполняет workflow
`PaymentDayChangeWorkflow`, который ждёт решения сотрудника и применяет его через
Temporal update. Клиент LLM и разбор ответов модели находятся в `app/llm` и
`app/services/agent_responses.py`.

## Сервисы compose

| Сервис | Назначение | Порт |
|---|---|---|
| `postgres` | `pgvector/pgvector:pg16`, база приложения `mortgage` | 5432 |
| `temporal-postgres` | отдельная база для Temporal | не публикуется |
| `temporal` | `temporalio/auto-setup` | 7233 |
| `temporal-ui` | UI, профиль `ui` | 8233 |

Порты можно переопределить через `PG_PORT`, `TEMPORAL_PORT`, `TEMPORAL_UI_PORT`.
Для приложения вне compose поправьте `DATABASE_URL` в `.env`.

## Структура

```text
app/
  agents/            агенты и их взаимодействие
  core/              настройки и логирование
  llm/client.py      вызов LLM через OpenAI Agents SDK, таймаут и retry
  agents/tools.py    инструменты агента: проверка и подача заявления
  routes/            HTTP: health, loans, applications, jobs
  routes/schemas.py  Pydantic-схемы запросов и ответов
  services/          use cases; routes не обращаются к SQL напрямую
  temporal/          Temporal workflows, activities и клиент
  workers/           entry point Temporal worker
  repositories/pool.py async-пул psycopg и ping для readiness
  repositories/loans.py, repositories/jobs.py  SQL-запросы
  domain/money.py    точная арифметика и округление
  domain/mortgage.py график, досрочка, сдвиг даты
  domain/applications.py правила смены дня платежа и статусы задач
  llm/               вызов LLM и разбор JSON-ответа модели
migrations/          Alembic-миграции (без ORM)
tests/unit/          расчёты и health без Docker
tests/integration/   чистая тестовая БД, миграции, API
```

## Расчётная модель

- Деньги — целые `minor_units` (`int`). Для рубля это копейки: 1 ₽ = 100 `minor_units`.
  Ставка — целые базисные пункты: 12% = `1200` bp.
- Промежуточные расчёты — точные рациональные числа `Fraction`; `float` не используется.
- Аннуитетный платёж округляется до целой `minor_unit` один раз (`HALF_UP`) и остаётся фиксированным.
- Проценты месяца = остаток на начало месяца × месячная ставка, округление до целой `minor_unit` `HALF_UP`.
- Основной долг = платёж − проценты; последний платёж закрывает точный остаток.
- Досрочка уменьшает основной долг после указанного регулярного платежа.
  - `reduce_term`: платёж сохраняется, срок сокращается.
  - `reduce_payment`: новый аннуитет на оставшийся срок.
- Экономия = проценты исходного графика − проценты графика с досрочкой.
- Смена даты: дополнительные проценты за дни между старой и новой датой платежа,
  округление один раз за весь период. Год всегда считается как 365 дней.
- День платежа `payment_day` может быть от 1 до 31. Если в месяце нет такого дня
  (например, 31-е в феврале или апреле), дата платежа переносится на последний день
  месяца: 28 или 29 февраля, 30 апреля.

## Заявления и агент

- Смена дня платежа: новый день от 1 до 28, не совпадает с текущим, не чаще
  одного раза в 12 календарных месяцев (по последнему одобренному заявлению).
- `POST /applications/payment-day` с обязательным `Idempotency-Key` создаёт задачу
  в `jobs` и запускает Temporal workflow; повтор с тем же ключом возвращает ту же
  задачу, тот же ключ с другим телом — 409.
- `GET /jobs/{id}` возвращает статус задачи, `POST /applications/{id}/decision`
  принимает `{"approved": true|false, "comment": "...", "decided_by": "..."}` и
  передаёт решение в workflow через update. Повторное решение — 409. После решения
  итоговый статус сохраняется в `jobs`, а при одобрении обновляется `loans.payment_day`.
- Ответ модели — JSON-объект `answer`, `amounts`, `confidence`, `needs_human`.
  JSON можно окружать текстом. Ошибки разбора и суммы, которых нет в результатах
  инструментов или вопросе клиента, возвращаются модели в том же диалоге; максимум
  2 попытки, затем `needs_human = true`. Если `confidence` ниже
  `CONFIDENCE_THRESHOLD`, задача тоже помечается `needs_human = true`.
- Инструменты агента: `check_payment_day_change` и `submit_payment_day_change`.

Эталонные значения закреплены тестами:

| Сценарий | Результат |
|---|---|
| 5 млн, 12%, 240 мес. | платёж 5 505 431, последний 5 505 095, проценты 821 303 104 |
| Досрочка 500 000 после 12-го платежа, сократить срок | 177 мес. всего, экономия 298 656 620 |
| То же, уменьшить платёж | платёж 4 947 738, 228 мес. остаётся, экономия 77 153 825 |
| Остаток 1 млн, 12%, сдвиг на 5 дней | проценты 164 384 |

## База данных

Миграции запускаются явно, приложение не меняет схему при старте:

```bash
uv run alembic upgrade head
uv run alembic downgrade -1
uv run alembic revision -m "add ..."
```

`loans` хранит только условия кредита: сумму в `principal_minor_units` (`bigint`), ставку в bp
(`integer`), срок, дату и день платежа. Для рубля `principal_minor_units` — это копейки.
Графики не сохраняются — они детерминированно считаются из условий. Денежных
`numeric`/`float`-колонок нет.

## Тесты

```bash
make test               # unit, без Docker и без вызовов модели
make test-integration   # поднимает отдельную БД mortgage_test и удаляет её после тестов
make lint               # ruff
```

Integration-тесты требуют запущенный `postgres` из compose и права создавать базы.
Другую тестовую базу можно задать через `TEST_DATABASE_URL`.
