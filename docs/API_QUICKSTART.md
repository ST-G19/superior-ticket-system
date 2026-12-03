# Superior Ticket JSON API Quickstart

本文件給第一次接觸系統的測試人員。指令適用 **Linux／Bash**；Windows 請使用 WSL 或自行換成等效指令。範例專案路徑是本次交付環境，接收端必須改成自己的實際路徑：

```bash
export PROJECT_ROOT='/home/ubuntu/workspace/superior_ticket system'
cd "$PROJECT_ROOT"
```

JSON API 與 HTML 介面並存，但認證流程完全分開：

| 介面 | 登入與寫入保護 |
|---|---|
| HTML／表單 | Session Cookie、CSRF、HTML 登入頁 6 位數驗證碼 |
| `/api/v1/` JSON API | `POST /api/v1/auth/login` 取得 Bearer Token；不使用 Session、CSRF 或 6 位數驗證碼 |

## 1. 安裝

需要 Python 3.12+、PostgreSQL 16+；Docker Compose 可選。

```bash
cd "$PROJECT_ROOT"
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# 編輯 .env；至少確認 PGDATABASE、PGUSER、PGPASSWORD、PGHOST、PGPORT。
docker compose up -d --wait db   # 使用既有 PostgreSQL 時略過
```

本工作區若已備妥 `.venv` 與 PostgreSQL，不需重建 virtual environment。

## 2. 寫入前先建立專用資料庫

> **停止並先確認：** 下方 checkout 與主辦方管理範例都會真的寫入資料庫。不要對正式庫或需要保留的 demo 庫執行。`SUPERIOR_ALLOW_DEMOS` 只限制 `examples/http_client.py` 的 HTML demo，不會讓 JSON API 變成唯讀。

建議在伺服器端另開一個 Bash session（Terminal A）。先載入既有連線設定，再覆寫成明確的專用資料庫名稱；因此不必修改 `.env`：

```bash
cd "$PROJECT_ROOT"
if [[ -f .env ]]; then
  set -a
  . ./.env
  set +a
fi
export PGDATABASE='superior_api_handoff'

# 若名稱已存在，先確認它確實是可刪除的專用測試庫，不要直接覆蓋或沿用不明資料。
createdb "$PGDATABASE"
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py seed_demo

.venv/bin/python manage.py expire_orders --loop \
  >/tmp/superior-api-handoff-expiry.log 2>&1 &
export EXPIRY_PID=$!
export API_PORT="${API_PORT:-8000}"
.venv/bin/python manage.py runserver "127.0.0.1:$API_PORT"
```

`seed_demo` 是 idempotent，不會重設既有密碼或清除交易；這正是必須使用全新專用資料庫的原因。保持 Terminal A 運行，以下 API 指令在 Terminal B 執行。

如果選擇修改 `.env` 的 `PGDATABASE`，請先備份原檔。測完、停止服務並刪除專用資料庫後，務必還原原本 `.env`；否則下次啟動仍可能連到測試庫或重新建立測試資料。

## 3. 入口、遠端連線與 OpenAPI 匯入

本機入口：

- API origin：`http://127.0.0.1:8000`
- Bash 範例 Base URL：`http://127.0.0.1:8000/api/v1`
- Swagger UI：`http://127.0.0.1:8000/api/v1/docs`
- 即時 OpenAPI：`http://127.0.0.1:8000/api/v1/openapi.json`
- 本次交付快照：[openapi.json](openapi.json)

OpenAPI 內每個 path **已包含 `/api/v1` 前綴**。匯入 Postman、Insomnia 或其他測試工具時，server／host 應設為 origin `http://127.0.0.1:8000`，不要再把 `/api/v1` 拼到 OpenAPI path 前面。

伺服器在遠端時，從本機建立 SSH port forwarding，再於本機瀏覽器開 Swagger：

```bash
ssh -N -L 8000:127.0.0.1:8000 user@example-server
```

若伺服器端 8000 已被占用，可在 Terminal A 先設 `export API_PORT=8765`；若只有本機轉送 port 被占用，可改用 `-L 18000:127.0.0.1:8000`。瀏覽器及下方 `BASE_URL` 必須使用實際連接的 port。Swagger UI 操作流程：先用 `/api/v1/auth/login` 取得 `access_token`，點右上角 **Authorize**，貼上 Token 本身（不需手動加 `Bearer `），之後即可直接執行受保護操作。

## 4. 測試帳號：全新資料庫與既有工作區

本 Quickstart 的專用全新資料庫第一次 seed 會建立：

| 角色 | Email | 預設密碼 |
|---|---|---|
| 主辦方 | `organizer@superior.local` | `OrganizerLive2026!` |
| 顧客 | `fan@superior.local` | `LiveMusic2026!` |

本次既有歷史工作區則可能沿用 `admin@superior.local`／`AdminLive2026!`。既有資料庫必須以實際 `seed_demo` 輸出、README 及資料庫原持有人提供的密碼為準，因 seed 不會重設既有密碼。下方主辦方指令預設使用「全新專用資料庫」帳號；若刻意驗證既有工作區，請先改 `ORGANIZER_EMAIL` 與 `ORGANIZER_PASSWORD`。

Seed 建立 available、sold_out、ended 三種動態活動狀態及真實已付占用。示範顧客可能已在某個可售場次持有一張票；下方選取流程會檢查每場剩餘限購額度，不會直接假設第一個場次可購。

## 5. 準備乾淨的 Bash API session

在 Terminal B 開啟乾淨 Bash（不載入使用者 profile），再貼上本節函式。它會保留最後一次 response 與 HTTP status，後續每一步都會檢查狀態碼。

```bash
env -i HOME="$HOME" PATH="$PATH" \
  PROJECT_ROOT="$PROJECT_ROOT" API_PORT="${API_PORT:-8000}" \
  bash --noprofile --norc
```

在新 shell 內：

```bash
set -euo pipefail
cd "$PROJECT_ROOT"
export BASE_URL="http://127.0.0.1:$API_PORT/api/v1"

api() {
  local method="$1" url="$2" token="${3-}" body="${4-}" output
  local -a options=(-sS -X "$method" -o '')
  output=$(mktemp)
  options[4]="$output"
  options+=(-w '%{http_code}' -H 'Accept: application/json')
  if [[ -n "$token" ]]; then
    options+=(-H "Authorization: Bearer $token")
  fi
  if [[ -n "$body" ]]; then
    options+=(-H 'Content-Type: application/json' --data "$body")
  fi
  HTTP_STATUS=$(curl "${options[@]}" "$url")
  RESPONSE=$(<"$output")
  rm -f -- "$output"
  printf '%s\nHTTP %s\n' "$RESPONSE" "$HTTP_STATUS"
}

expect_status() {
  if [[ "$HTTP_STATUS" != "$1" ]]; then
    printf 'Expected HTTP %s, got %s\n' "$1" "$HTTP_STATUS" >&2
    return 1
  fi
}
```

## 6. 顧客完整購票流程

再次確認 Terminal A 使用 `PGDATABASE=superior_api_handoff`；本節從建立訂單開始會寫入。

登入及確認 Token，預期皆為 HTTP 200：

```bash
api POST "$BASE_URL/auth/login" '' \
  '{"role":"customer","email":"fan@superior.local","password":"LiveMusic2026!"}'
expect_status 200
CUSTOMER_TOKEN=$(python3 -c \
  'import json,sys; print(json.load(sys.stdin)["access_token"])' <<<"$RESPONSE")

api GET "$BASE_URL/auth/me" "$CUSTOMER_TOKEN"
expect_status 200
```

先取得顧客訂單與 available 活動，再逐一篩選 `show.status == "available"` 且有效訂單票數少於 2 的場次。沒有符合場次時會明確停止，不會送出 checkout：

```bash
api GET "$BASE_URL/orders?period=upcoming" "$CUSTOMER_TOKEN"
expect_status 200
ORDERS_JSON="$RESPONSE"

api GET "$BASE_URL/concerts?status=available"
expect_status 200
CATALOG_JSON="$RESPONSE"

export ORDERS_JSON CATALOG_JSON
SHOW_ID=$(python3 - <<'PY'
import json, os

orders = json.loads(os.environ['ORDERS_JSON'])
catalog = json.loads(os.environ['CATALOG_JSON'])
active = {}
for order in orders:
    if order['status'] in {'pending', 'paid'}:
        active[order['show_id']] = active.get(order['show_id'], 0) + len(order['tickets'])
for concert in catalog:
    for show in concert['shows']:
        if show['status'] == 'available' and active.get(show['id'], 0) < 2:
            print(show['id'])
            raise SystemExit(0)
raise SystemExit('No available show with remaining customer ticket allowance; use a fresh database or another customer.')
PY
)

api GET "$BASE_URL/shows/$SHOW_ID"
expect_status 200
SHOW_JSON="$RESPONSE"
export SHOW_JSON
SEAT_ID=$(python3 - <<'PY'
import json, os

show = json.loads(os.environ['SHOW_JSON'])
for zone in show['zones']:
    for seat in zone['seats']:
        if seat['status'] == 'available':
            print(seat['id'])
            raise SystemExit(0)
raise SystemExit('The selected available show has no available seat; refresh the catalog and retry.')
PY
)
```

如果在選取後有其他使用者先占位，preview 或 checkout 仍可能回 400；重新取得 catalog、show 與座位即可，不能重用舊的可用性快照。

試算預期 HTTP 200，回傳金額但不占位：

```bash
api POST "$BASE_URL/shows/$SHOW_ID/checkout/preview" "$CUSTOMER_TOKEN" \
  "{\"seats\":[$SEAT_ID],\"promo_code\":\"\"}"
expect_status 200
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert set(d)=={"subtotal","discount","total"}' \
  <<<"$RESPONSE"
```

建立訂單預期 HTTP 201、`status=pending`、`payment_state=unpaid`：

```bash
api POST "$BASE_URL/shows/$SHOW_ID/checkout" "$CUSTOMER_TOKEN" \
  "{\"seats\":[$SEAT_ID],\"name\":\"API Tester\",\"email\":\"api-tester@example.tw\",\"phone\":\"0912345678\",\"holders\":{\"$SEAT_ID\":\"API Tester\"},\"promo_code\":\"\"}"
expect_status 201
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="pending" and d["payment_state"]=="unpaid"' \
  <<<"$RESPONSE"
ORDER_ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' \
  <<<"$RESPONSE")
```

模擬付款失敗預期 HTTP 200，訂單仍為 `pending/unpaid`，且可重試：

```bash
api POST "$BASE_URL/orders/$ORDER_ID/pay" "$CUSTOMER_TOKEN" \
  '{"result":"failure"}'
expect_status 200
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="pending" and d["payment_state"]=="unpaid"' \
  <<<"$RESPONSE"
```

模擬付款成功預期 HTTP 200、`status=paid`、`payment_state=paid`：

```bash
api POST "$BASE_URL/orders/$ORDER_ID/pay" "$CUSTOMER_TOKEN" \
  '{"result":"success"}'
expect_status 200
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="paid" and d["payment_state"]=="paid"' \
  <<<"$RESPONSE"
```

取消已付訂單預期 HTTP 200、`cancelled/refunded`，退款等於原實付。POST cancel 本身就是 API 用戶對取消的明確確認：

```bash
api POST "$BASE_URL/orders/$ORDER_ID/cancel" "$CUSTOMER_TOKEN"
expect_status 200
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="cancelled" and d["payment_state"]=="refunded" and d["refund_amount"]==d["total"]' \
  <<<"$RESPONSE"
```

最後以**單筆訂單端點**重新讀取並驗證，不以訂單列表冒充單筆回應。預期 HTTP 200，且四個欄位一致：

```bash
api GET "$BASE_URL/orders/$ORDER_ID" "$CUSTOMER_TOKEN"
expect_status 200
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert d["status"]=="cancelled" and d["payment_state"]=="refunded" and d["refund_amount"]==d["total"]; print({k:d[k] for k in ("status","payment_state","refund_amount","total")})' \
  <<<"$RESPONSE"
```

## 7. 主辦方完整管理流程

本節會建立活動、場次、票區與座位，必須繼續使用專用資料庫。全新 seed 使用以下帳密；既有工作區需依第 4 節調整：

```bash
export ORGANIZER_EMAIL='organizer@superior.local'
export ORGANIZER_PASSWORD='OrganizerLive2026!'

LOGIN_BODY=$(python3 -c \
  'import json,os; print(json.dumps({"role":"organizer","email":os.environ["ORGANIZER_EMAIL"],"password":os.environ["ORGANIZER_PASSWORD"]}))')
api POST "$BASE_URL/auth/login" '' "$LOGIN_BODY"
expect_status 200
ORGANIZER_TOKEN=$(python3 -c \
  'import json,sys; print(json.load(sys.stdin)["access_token"])' <<<"$RESPONSE")
```

建立活動預期 HTTP 201：

```bash
api POST "$BASE_URL/manage/concerts" "$ORGANIZER_TOKEN" \
  '{"name":"API Quickstart Concert","description":"Disposable verification data"}'
expect_status 201
CONCERT_ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' \
  <<<"$RESPONSE")
```

使用目前時間 30 天後建立場次，預期 HTTP 201：

```bash
STARTS_AT=$(python3 -c \
  'from datetime import datetime,timedelta,timezone; print((datetime.now(timezone.utc)+timedelta(days=30)).replace(microsecond=0).isoformat())')
export CONCERT_ID STARTS_AT
SHOW_BODY=$(python3 -c \
  'import json,os; print(json.dumps({"concert":int(os.environ["CONCERT_ID"]),"starts_at":os.environ["STARTS_AT"],"location":"API Hall"}))')
api POST "$BASE_URL/manage/shows" "$ORGANIZER_TOKEN" "$SHOW_BODY"
expect_status 201
MANAGED_SHOW_ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' \
  <<<"$RESPONSE")
```

建立票區與座位各預期 HTTP 201：

```bash
export MANAGED_SHOW_ID
ZONE_BODY=$(python3 -c \
  'import json,os; print(json.dumps({"show":int(os.environ["MANAGED_SHOW_ID"]),"name":"VIP","price":"800.00"}))')
api POST "$BASE_URL/manage/zones" "$ORGANIZER_TOKEN" "$ZONE_BODY"
expect_status 201
ZONE_ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' \
  <<<"$RESPONSE")

export ZONE_ID
SEAT_BODY=$(python3 -c \
  'import json,os; print(json.dumps({"zone":int(os.environ["ZONE_ID"]),"number":"A01"}))')
api POST "$BASE_URL/manage/seats" "$ORGANIZER_TOKEN" "$SEAT_BODY"
expect_status 201
MANAGED_SEAT_ID=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' \
  <<<"$RESPONSE")
```

查詢自己的訂單與五類報表，兩者皆預期 HTTP 200：

```bash
api GET "$BASE_URL/manage/orders" "$ORGANIZER_TOKEN"
expect_status 200

api GET "$BASE_URL/manage/reports" "$ORGANIZER_TOKEN"
expect_status 200
python3 -c \
  'import json,sys; d=json.load(sys.stdin); assert set(d)=={"sales","revenue","ticket_status","performance","promos"}' \
  <<<"$RESPONSE"
```

主辦方只能取得及修改自己的資源；另一主辦方 Token 的列表不含這些資料，單筆資源與訂單操作回 404。顧客 Token 呼叫管理端點回 403。

## 8. 常見錯誤與判定順序

| 狀態碼 | 意義與處理方式 |
|---|---|
| 400 | JSON 無法解析，或業務規則拒絕；讀取 `detail` |
| 401 | Token 缺少、無效、過期或因改密碼失效；重新登入 |
| 403 | Token 有效、目標資源已解析，但角色不符 |
| 404 | 資源不存在、未公開、不是自己的資源或訂單，或訂單 ID 無法解析 |
| 422 | Request body、整數 path 或 query 的型別／必填／列舉驗證失敗 |

現行 adapter 的可觀察判定順序：

- Checkout／preview 先解析公開 show，再檢查顧客角色。因此主辦方 Token 加「不存在的 show_id」回 404；若 show 存在且公開，才回 403。
- `{order_id}` 在 path schema 是字串，再由 service 解析 UUID。格式不合法與不存在／不可見訂單都回 404，不是 422。PATCH 或 pay 若 request body 本身不合法，body 的 422 可能先於訂單查找。

以上只說明既有錯誤判定順序，不改變購票、權限或 SRS 業務規則。預期錯誤 body 為 `{"detail":"..."}`；每個操作的完整成功／失敗碼見 [API.md](API.md) 與 [openapi.json](openapi.json)。

## 9. 停止、清理與還原環境

先在 Terminal A 對 runserver 按 `Ctrl-C`，再執行：

```bash
kill "$EXPIRY_PID" 2>/dev/null || true
wait "$EXPIRY_PID" 2>/dev/null || true

# 再次確認變數只指向本次專用測試庫。
test "$PGDATABASE" = 'superior_api_handoff'
dropdb "$PGDATABASE"
unset PGDATABASE EXPIRY_PID
```

專用資料庫刪除後不可復原。若測試期間曾修改 `.env`，此時還原測試前備份；若 `.env` 是為本次測試才建立，確認不再需要後移除。恢復一般開發前，重新開 shell 或重新載入已還原的 `.env`，避免殘留 `PGDATABASE=superior_api_handoff`。

pytest 會另外建立及銷毀 `test_<PGDATABASE>`，不會使用示範訂單。同一個設定的測試資料庫一次只執行一個 pytest process。

## 10. 自動化驗證

```bash
# JSON API 合約與完整角色流程
.venv/bin/pytest tests/test_api_v1.py -q

# 完整回歸（只有修改實際程式碼時才需在本階段重跑）
.venv/bin/python -m playwright install chromium
.venv/bin/pytest -q

# 框架、migration 與需求追蹤
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
.venv/bin/python scripts/check_traceability.py
```
