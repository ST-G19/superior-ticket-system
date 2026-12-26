# Superior Ticket

票務自動化測試與第 4 位組員的紀錄格式見 [第 3 位測試說明](docs/TICKET_RECONCILIATION.md)，實際輸出見 [測試證據](docs/evidence/ticket-reconciliation/README.md)。

A concert booking system built from `SRS.md` with Django, PostgreSQL and test-driven development. Customer and organizer interfaces cover accounts, public concert browsing, manual individual-seat selection, real-name ordering, promotions, simulated payment/refunds, order management, five owned configuration CRUD groups plus a self-service organizer profile and five reports.

## 介面語言：繁體中文 / English

首次開啟預設為繁體中文。頁面上方的「繁體中文 / English」按鈕可隨時切換語言，並返回目前頁面。語言選擇會由瀏覽器 Cookie 保存一年，登入、登出後也會保留。顧客與主辦方介面、表單、驗證訊息、訂單狀態、FAQ、五類報表及選位提示均支援兩種語言。

語言切換不會翻譯或修改活動名稱、主辦方資料、姓名、座位編號、優惠碼、訂單金額或付款期限等使用者輸入及交易資料。台北時區與新臺幣計價維持一致。

翻譯原始檔與已編譯檔位於 `locale/zh_Hant/LC_MESSAGES/django.po` 及 `django.mo`，正常啟動不需額外安裝套件。修改翻譯時需有 GNU gettext 工具，再執行：

```bash
.venv/bin/python manage.py makemessages -l zh_Hant --ignore=.venv --ignore=staticfiles --ignore=artifacts --no-wrap
# 編輯 django.po，填妥翻譯並確認 fuzzy 項目。
.venv/bin/python manage.py compilemessages -l zh_Hant --ignore=.venv
.venv/bin/pytest tests/test_i18n.py tests/test_i18n_catalog.py tests/test_i18n_browser.py -q
```

The UI defaults to Traditional Chinese. Use the header language buttons to switch to English; your choice persists across sign-in and sign-out. Translations affect presentation, not stored activity or transaction data.

## Run in this workspace

The virtual environment and PostgreSQL database have been prepared on this computer. From a terminal:

```bash
cd '/home/ubuntu/workspace/superior_ticket system'
./scripts/dev.sh
```

Open http://127.0.0.1:8000. The script migrates and seeds idempotently; existing concerts and transaction history are preserved.

| Local demo role | Email | Default password |
|---|---|---|
| 主辦方（本工作區沿用帳號） | admin@superior.local | AdminLive2026! |
| Customer | fan@superior.local | LiveMusic2026! |

主辦方入口為 `/login/organizer/`；新主辦方可由 `/organizers/register/` 自助註冊。既有示範帳號 `admin@superior.local` 已轉為主辦方角色，原 Email 與密碼保留；系統沒有平台管理者角色或登入入口。

全新資料庫執行 seed 時，預設主辦方帳號為 `organizer@superior.local` / `OrganizerLive2026!`，可用 `DEMO_ORGANIZER_PASSWORD` 覆寫。既有帳號的密碼不會被 seed 重設。

Every HTML/form login requires the six-digit code displayed on that login form; leading zeros matter. JSON API login is separate and uses email, password, role, and the returned Bearer Token without this code. The initial promo codes are `LIVE10` (10% off) and `FIRST200` (TWD 200 off). The demo customer already has one ticket to the first available show; its remaining allowance is one ticket for that show. Other shows have independent limits. You can also register a new customer.

## Run with Docker Compose (Production)

`compose.yaml` runs the full production stack: PostgreSQL (`db`, internal only — not published to host ports), one-shot migration runner (`migrate`), Gunicorn + WhiteNoise web server (`app`), and the background reservation-expiry worker (`worker`).

```bash
cp .env.example .env
# Edit .env: set a unique SUPERIOR_SECRET_KEY, strong PGPASSWORD, BIND_ADDRESS,
# SUPERIOR_ALLOWED_HOSTS, and any HTTPS/cookie/Django settings you need.
docker compose up -d --build --wait
```

- **Bind address**: Set `BIND_ADDRESS` in `.env` (default `127.0.0.1:8000`, e.g. `0.0.0.0:8080` or `[::1]:8000`).
- **Django settings from `.env`**: `compose.yaml` loads `.env` automatically into `migrate`, `app`, and `worker` (while routing container DB connections to `db:5432`). Most Django settings can be overridden via `SUPERIOR_*` variables documented in `.env.example`. For standalone commands without shell sourcing, you can also pass `SUPERIOR_ENV_FILE=.env`.
- **Optional demo data**: Demo seeding is off by default in production (`SUPERIOR_SEED_DEMO=0`). Set `SUPERIOR_SEED_DEMO=1` if you want `migrate` to run idempotent `seed_demo`.
- **Logs and shutdown**:

```bash
docker compose ps
docker compose logs -f app worker
docker compose down
```

## Set up on another computer (Local Development)

See [ticket reliability and replay](docs/RELIABILITY.md) for checkout recovery, the batch switch and repeatable load tests.

Requires Python 3.12+ and PostgreSQL 16+. Use a PostgreSQL user with permission to create a test database when running pytest.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# Edit .env for your local PostgreSQL instance (PGDATABASE/PGUSER/PGPASSWORD/PGHOST/PGPORT)
# and set SUPERIOR_DEBUG=1 for local development.
set -a
. ./.env
set +a
./scripts/dev.sh
```

Without overrides, this workspace uses database `superior_ticket`, user `ubuntu`, a local Unix socket and peer authentication. Avoid starting a second database on an occupied port.

Demo password overrides apply only when creating new accounts. Seeding never resets existing passwords. It creates three concerts, two distinct dates each and real paid occupancy for sold-out shows. Public status derives from time and occupancy, so the initial distribution can naturally change over time.

## Test

Run one pytest process at a time against the same configured test database. Tests create and destroy `test_<PGDATABASE>` and never use demonstration orders.

```bash
.venv/bin/python -m playwright install chromium
.venv/bin/pytest -q
# Domain, HTTP and real PostgreSQL concurrency checks without browser tests:
.venv/bin/pytest -m 'not browser' -q
# Coverage:
.venv/bin/pytest --cov=tickets --cov-report=term-missing
# Framework, migration and requirement-map checks:
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python scripts/check_traceability.py
```

On a Linux machine missing Chromium system libraries, use `playwright install --with-deps chromium` through the virtual environment. Browser tests save screenshots to ignored `artifacts/`. The pytest process alone enables Django's synchronous ORM override because Playwright's sync API owns an idle event loop in the test thread; application processes do not use that override.

## Project documents

- [售票實驗環境與重置](docs/TEST_ENVIRONMENT.md) 提供獨立 PostgreSQL、情境資料、輪次 JSON、操作指令和查詢範例。
- [API 文件與範例](docs/API.md)：既有 HTML／表單 HTTP 介面，以及 `/api/v1/` JSON REST API、Bearer Token、Swagger UI、curl 與[可執行 Python 流程](examples/http_client.py)。
- [API Quickstart](docs/API_QUICKSTART.md)：測試人員安裝、隔離資料、Bearer Token 與顧客／主辦方完整 JSON 呼叫流程。
- [API 驗證報告](docs/API_VERIFICATION.md)與[匯出 OpenAPI](docs/openapi.json)：本次交接結果及機器可讀合約快照。
- [SRS](SRS.md): v1.1 Review Draft for the approved organizer/customer role change; original [v1.0](docs/archive/SRS_v1.0.md) is archived.
- [Architecture](docs/ARCHITECTURE.md): service boundaries, locking, time, money and state transitions.
- [ER diagram](docs/ERD.md): actual model fields and relationships.
- [Requirement traceability](docs/TRACEABILITY.md): all 63 original IDs and 33 refined rules mapped to tests.
- [TDD evidence](docs/TDD.md): observed failing and passing development runs and verification limits.

Payment/refunds are simulated; organizer links use external email/phone apps. GET projects expired reservations as cancelled without business writes. `scripts/dev.sh` runs an expiry worker for database cleanup; independent server deployments should also run `.venv/bin/python manage.py expire_orders --loop`. Mutations reconcile expiry before writing, so worker delays cannot make expired seats valid. The global transaction lock favors correctness and has not been load-tested. This delivery includes no public deployment.

JSON API 的互動式 Swagger UI 位於 `http://127.0.0.1:8000/api/v1/docs`，OpenAPI 文件位於 `/api/v1/openapi.json`。它使用獨立的無狀態 Bearer Token，不使用 HTML 登入所需的 6 位數驗證碼，也不改動 HTML Session 或 CSRF 流程。OpenAPI paths 已包含 `/api/v1`；匯入工具時以 `http://127.0.0.1:8000` 為 origin，避免再次拼接 `/api/v1`。

`SUPERIOR_ALLOW_DEMOS` 與 CLI 的 `--allow-write` **只保護 `examples/http_client.py` 的 HTML／表單 demo 指令**，不是 JSON API 的全域唯讀開關。`/api/v1/` 寫入由 Bearer Token、角色、所有權及業務規則控制；在有效授權下會真的寫入目前設定的資料庫。測試寫入請使用獨立資料庫，或執行會自動建立及銷毀測試庫的 `.venv/bin/pytest tests/test_api_v1.py -q`。完整啟動與 API 流程見 [API Quickstart](docs/API_QUICKSTART.md)。

## 主辦方資料範圍與資料遷移

每位主辦方只能查看及管理自己的演唱會、場次、票區／票價、座位、優惠碼、相關訂單及五類報表；活動與優惠碼不可移轉給其他主辦方。公開前台仍展示所有公開活動，顧客可正常跨主辦方購票。優惠碼以主辦方為範圍，同碼可以由不同主辦方獨立使用。主辦方公開資料在註冊時建立，後台只提供自己的資料編輯，不提供代建帳號、另建其他主辦方、移除主辦方帳戶或團隊邀請。

`0002_organizer_ownership` 保留帳號識別、密碼雜湊、活動、訂單、付款、票價及逐票實名，將原管理者改為有歸屬的主辦方。舊的全域優惠碼會在既有主辦方內各自保留，歷史訂單仍連到正確的主辦方代碼副本。

本工作區遷移前備份為 `artifacts/backups/pre-organizer-ownership.dump`。此資料遷移為單向；需要回到舊版時應使用遷移前備份及對應程式版本，不能直接反向執行該遷移。多筆歷史主辦資料若無法明確匹配原帳號，遷移不會任意授予其他主辦方，而會保留無法登入的歷史身分，需由資料庫營運者另外確認歸屬後配置。全新安裝與目前這個可明確歸屬的工作區不需此步驟。
