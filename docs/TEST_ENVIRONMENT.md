# 售票實驗環境

本機實際執行記錄與期末報告用的 AI 協作證據見 [驗證紀錄](TEST_ENVIRONMENT_EVIDENCE.md)。

## 啟動與下一輪

需要 Git、Python 3.12 以上，以及支援 `docker compose up --wait` 的 Docker Compose。第一次建置需要下載 Python、PostgreSQL 16 和 `requirements.txt` 的套件。請在 repo 根目錄執行，PowerShell 和 Bash 都可用。

```sh
python scripts/test_env.py reset --scenario cancel --load-stopped
```

第一次啟動可直接確認 `--load-stopped`。往後每輪先保存上一輪結果，停止 k6 和其他產生請求的工具，等待最後一筆 HTTP 回覆與交易完成，關閉 SQL 查詢連線，再執行同一指令。指令停止 Django、啟動並檢查 PostgreSQL、建置 Django image、驗證資料庫標記、執行 migration 和重置，最後等 Django HTTP 健康檢查通過。失敗時指令回傳非零狀態。

網站預設在 `http://127.0.0.1:18080/`，JSON API 在 `http://127.0.0.1:18080/api/v1`，Swagger 在 `/api/v1/docs`。變更埠號時，在執行指令前設定 `SUPERIOR_TEST_HTTP_PORT`，例如 PowerShell 使用 `$env:SUPERIOR_TEST_HTTP_PORT = '18081'`，Bash 使用 `export SUPERIOR_TEST_HTTP_PORT=18081`。

```sh
python scripts/test_env.py stop
python scripts/test_env.py start
docker compose -p superior-ticket-experiment -f compose.test.yaml logs app db
docker compose -p superior-ticket-experiment -f compose.test.yaml down
```

`stop` 停 Django 並保留資料庫，`start` 恢復原本一輪，`down` 移除容器與網路並保留 volume。開啟獨立測試環境請勿加 `down -v`，它會移除測試資料庫。資料庫只在 Compose 內網開放，HTTP 只綁定主機 loopback。若需模擬既有定期清理，可在專用 Compose 內手動執行 `python manage.py expire_orders --loop`，重置前先停止該程序。既有 API 讀取仍會推導到期狀態，寫入會整理過期訂單。

## 情境

| `--scenario` | 初始狀態 |
| --- | --- |
| `race` | 兩位顧客、一場、A1 可售、零訂單 |
| `limit` | 兩位顧客、一場，A1、A2、A3 都可售 |
| `limit-held` | 甲已付款並持有 A1 和 A2，A3 可售 |
| `cancel` | 兩位顧客、一場、A1 可售，供甲取消後乙購買 |
| `spike` | 預設 500 位顧客、一場、每場 100 個可售座位 |

```sh
python scripts/test_env.py reset --scenario race --load-stopped
python scripts/test_env.py reset --scenario limit-held --load-stopped
python scripts/test_env.py reset --users 500 --shows 3 --seats 100 --load-stopped
```

`--users`、`--shows`、`--seats` 適用於 `spike`，其中 `--seats` 是**每場**座位數。帶任一數量而省略情境時，使用 `spike`；兩者都省略則使用 `race`。每輪建立一場演唱會與指定場次，開演日在重置後約 30 天，各場相隔一分鐘。顧客具備唯一 Email 和電話及有效密碼。每人限購兩張是依場次計算，未到期的待付款訂單和已付款訂單都會計入。待付款最多保留 15 分鐘，開演前可取消，取消已付款訂單會保留退款紀錄並釋放座位。

在已自行建立、獨立且有標記的本機 PostgreSQL 上，也可執行下列入口。應先停止 Django 與其他連線。專用 settings 預設使用 `127.0.0.1:55432`、`superior_ticket_experiment`、角色 `superior_experiment`，可用 `SUPERIOR_TEST_DB_PASSWORD` 設定該獨立角色的密碼。只在新建的專用叢集，以資料庫擁有者執行 `scripts/mark_test_database.sql`。

```sh
python manage.py reset_test_data --settings superior.test_environment_settings --check-only --load-stopped
python manage.py migrate --settings superior.test_environment_settings
python manage.py reset_test_data --settings superior.test_environment_settings --scenario cancel --load-stopped
python manage.py runserver --settings superior.test_environment_settings 127.0.0.1:18080 --noreload
```

## 取得 ID、帳號與結果

重置成功時會印出 `artifacts/experiments/<run_id>/manifest.json`。從 `customers[0]` 取得甲、`customers[1]` 取得乙，從 `concert_id`、`shows[].id` 和 `shows[].seats[]` 取得資源 ID。檔案包含各座位初始狀態、`initial_orders`、來源 Git SHA、工作樹是否有未提交變更、API Base URL 及生成參數。每輪請讀取當次檔案。數量與業務狀態會重建，資料庫識別碼、輪次 ID 及登入密碼會更新。

同輪的 `credentials.json` 只含本機合成帳號的共用隨機密碼。用 manifest 的 `api_base_url` 加 `/auth/login`，POST JSON 欄位 `role: "customer"`、該顧客的 `email` 和本機檔案的 `password`，從回覆讀 `access_token`。後續請求送 `Authorization: Bearer <token>`。網頁登入也可使用這組帳密，並輸入頁面顯示的六位數驗證碼。每輪重新登入，請勿把密碼或 Token 寫進提交檔案或分享用的輸出。

把 k6 輸出、SQL 查詢結果與 HTTP 記錄保存於該輪資料夾。保留舊輪目錄即可比對，`artifacts/` 已由 Git 忽略。需要分享時只挑選已遮蔽憑證的檔案。完整取消測試可在原生 PostgreSQL 模式用下列指令重跑，其中 `flow` 實際建立訂單並付款，`clean` 使用 HTTP 與 PostgreSQL 檢查重置後狀態。每個模式在同一輪使用唯一的 JSONL 檔，保留當次狀態碼和回覆，登入 Token 會遮蔽。

```sh
python -m scripts.verify_test_environment flow artifacts/experiments/<run_id>/manifest.json
python -m scripts.verify_test_environment clean artifacts/experiments/<new_run_id>/manifest.json
```

Compose 模式在 Django 啟動後可執行相同驗證器，檔案會寫回主機。

```sh
docker compose -p superior-ticket-experiment -f compose.test.yaml exec app python -m scripts.verify_test_environment flow artifacts/experiments/<run_id>/manifest.json
docker compose -p superior-ticket-experiment -f compose.test.yaml exec app python -m scripts.verify_test_environment clean artifacts/experiments/<new_run_id>/manifest.json
```

## PostgreSQL 查詢

用下列指令進入 Compose 的 `psql`，執行完成用 `\q` 離開，重置會檢查其他資料庫連線是否已關閉。把查詢中的場次 ID 改為 manifest 的 `shows[].id`。

```sh
docker compose -p superior-ticket-experiment -f compose.test.yaml exec db psql -U superior_experiment -d superior_ticket_experiment
```

```sql
\set show_id 123
SELECT id, customer_id, status, deadline, cancelled_at, refunded_at, refund_amount
FROM tickets_order WHERE show_id = :show_id ORDER BY created_at;

SELECT s.id, s.number, o.id AS order_id, o.customer_id,
       CASE WHEN o.status = 'paid' THEN 'sold'
            WHEN o.status = 'pending' AND o.deadline > now() AND sh.starts_at > now() THEN 'reserved'
            ELSE 'available' END AS seat_status
FROM tickets_seat s JOIN tickets_zone z ON z.id = s.zone_id
JOIN tickets_show sh ON sh.id = z.show_id
LEFT JOIN tickets_claim c ON c.seat_id = s.id
LEFT JOIN tickets_order o ON o.id = c.order_id
WHERE sh.id = :show_id ORDER BY s.id;

SELECT pid, application_name, state, wait_event_type, wait_event,
       pg_blocking_pids(pid) AS blockers, now() - xact_start AS transaction_age
FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid();

SELECT pid, locktype, mode, granted, classid, objid, relation::regclass AS relation
FROM pg_locks WHERE database = (SELECT oid FROM pg_database WHERE datname = current_database())
ORDER BY granted, pid;
```

`wait_event_type = 'Lock'` 和 `blockers` 可找出等待方與阻塞方。售票服務使用交易級 advisory lock，對應 `locktype = 'advisory'`、`objid = 73140211`。

## 自動化測試

```sh
docker compose -p superior-ticket-experiment -f compose.test.yaml run --rm app python -m pytest -p no:cacheprovider -q -m "not browser"
docker compose -p superior-ticket-experiment -f compose.test.yaml run --rm app python -m pytest -p no:cacheprovider -q tests/test_reset_test_data.py
```

pytest 使用獨立的 `test_superior_ticket_experiment`。重置測試另建並回收專用的 `superior_reset_<id>`，讓 reset 的連線檢查與瀏覽器測試的 session 級伺服器共存。一次執行一個 pytest 程序。原生環境可執行下列指令，Linux 缺少 Chromium 系統函式庫時改用 `playwright install --with-deps chromium`。

```sh
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m pytest --ds=superior.test_environment_settings --liveserver=127.0.0.1:0 -q
python manage.py check --settings superior.test_environment_settings
python manage.py makemigrations --check --dry-run --settings superior.test_environment_settings
```

## 安全機制與排錯

測試 Compose 有專用專案名稱、內部網路、volume、帳號和資料庫。重置要求專用 settings、固定資料庫名稱與角色、實際 PostgreSQL catalog 標記及 `--load-stopped`。程式以既有售票 advisory lock 檢查是否有交易進行，檢查其他 client 和 prepared transaction，再按外鍵順序清除 Claim、Ticket、Order、Promo、活動結構、帳號及 Django Session。新資料與舊資料刪除在同一交易內。新增 `limit-held` 的占位走既有訂單和付款服務。檔案先寫到本輪暫存路徑，提交後公布 `manifest.json`。舊輪結果留在主機目錄。

| 狀況 | 處理方式 |
| --- | --- |
| 找不到 `docker` 或無法連 daemon | 啟用 Docker Desktop 或 Docker Engine，確認 `docker compose version` 和 `docker info` |
| HTTP 埠被占用 | 設定 `SUPERIOR_TEST_HTTP_PORT` 後重新啟動，確認實驗工具讀到新 manifest |
| 資料庫未標記 | 檢查是否使用新的專用 Compose volume，初始化腳本只在首次建庫執行；來源不明的資料庫不要補標記 |
| 重置回報 client、lock 或 prepared transaction | 等待上輪工作結束、停止 API／worker、離開 SQL client，再重試 |
| 資料庫已提交但公布 manifest 失敗 | 依終端機指定的同輪 `manifest.pending` 恢復為 `manifest.json`，確認該輪目錄可寫後再啟動 app |
| 401 或座位 ID 找不到 | 確認以同一輪帳號、密碼和 ID 開始，重新取得 Token |
