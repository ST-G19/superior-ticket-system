# Superior Ticket API 文件（精簡版）

適用 [SRS v1.1](../SRS.md)：**主辦方＋顧客、保留公開購票，沒有獨立平台管理者**。主辦方只能管理自己的活動、訂單與報表。

系統同時提供兩套介面，基本網址皆為 `http://127.0.0.1:8000`：

- 第 1–6 節是既有 **HTML／表單介面**，使用 Session Cookie、CSRF 與登入頁 6 位數驗證碼。
- 第 7 節是獨立的 **`/api/v1/` JSON REST API**，使用 Bearer Token，不使用 HTML Session、CSRF 或登入驗證碼。

兩套認證不可混用；HTML 登入不會產生 API Token，Bearer Token 也不會建立 HTML 登入 Session。

## 1. HTML／表單介面呼叫方式

- GET 讀取 HTML；POST 使用 `application/x-www-form-urlencoded`，不接受 JSON body 作為表單資料。路徑保留結尾 `/`。
- 登入使用 `sessionid` Cookie；POST 前先 GET 表單，取得 `csrfmiddlewaretoken`，再用同一 Cookie jar 提交。登入後保留伺服器更新的 Cookie。
- 角色為 `customer`（顧客）、`organizer`（主辦方）；訪客是未登入狀態。
- 時區為 Asia/Taipei，金額為 TWD、最多兩位小數。配置資料 ID 為整數，訂單與票券 ID 為 UUID。

| 狀態碼 | 意義 |
|---|---|
| 200／204 | HTML 頁面或試算成功／無回應內容 |
| 302 | 重新導向，查看 `Location`；也可能是要求登入或付款失敗，不能單憑此碼判定成功 |
| 400 | 欄位或業務規則錯誤，錯誤顯示於頁面 |
| 403／404 | 權限或 CSRF 不符／資源不存在、未公開或管理紀錄不可見 |
| 405 | 使用了不允許的 HTTP 方法 |

## 2. 公開、註冊與登入

下表列出 POST 業務欄位；所有 POST 另需 CSRF。`GET＋POST` 表示 GET 讀取表單、POST 提交。

| 方法 | 路徑 | 用途／欄位 |
|---|---|---|
| GET | `/` | 活動列表；`status=all`（預設）、`available`、`sold_out`、`ended` |
| GET | `/concerts/{concert_id}/` | 活動詳情、場次與主辦方聯絡資料 |
| GET | `/shows/{show_id}/` | 場次、票價與座位；checkbox value 是 seat_id |
| GET | `/faq/` | 購票說明 |
| GET＋POST | `/register/` | 顧客註冊：`name`、`email`、`phone`、`password` |
| GET＋POST | `/organizers/register/` | 主辦方註冊：`name`、`email`、`password`、`organization_name`；`contact_email`／`contact_phone` 至少一項 |
| GET＋POST | `/login/{role}/` | 登入：`email`、`password`、`code`、`token`；選填同站目的地 `next` |
| POST | `/challenge/leave/` | 清除相符的登入驗證碼：`token`；回 204 |
| POST | `/logout/` | 登出，回 302 `/` |
| GET＋POST | `/password/` | 已登入者改密碼：`old`、`new`、`confirm` |
| POST | `/i18n/setlang/` | `language=zh-hant` 或 `en`，`next=/目的頁/`；以 Cookie 保存語言 |

姓名／Email 最多 100 字；電話為 7–15 位數，可有開頭 `+`；密碼為 8–64 字且不可全空白。帳號 Email 同角色內不分大小寫且唯一，顧客電話唯一；主辦方公開 Email／電話各自唯一。註冊成功回 302 到該角色登入頁，不會自動登入。

登入先 GET 取得當頁 **6 位數 `code`（保留前導零）及隱藏欄位 `token`**，隨即 POST；兩者不同於 CSRF token。中間不要瀏覽其他頁面或刷新登入頁。登入失敗回 400，必須使用新 code／token。成功預設回 302 到顧客 `/orders/` 或主辦方 `/manage/`。

## 3. 顧客購票與訂單

除詳情／取消可由該活動主辦方存取外，其餘僅限顧客操作自己的資料。

| 方法 | 路徑 | 用途／欄位 |
|---|---|---|
| GET＋POST | `/profile/` | 個資：`name`、`email`、`phone`；不回寫舊訂單 |
| GET＋POST | `/shows/{show_id}/checkout/` | GET 用 `?seats=1&seats=2`；POST 欄位見下表 |
| GET | `/orders/` | 自己的訂單；`period=upcoming`（預設）或 `past` |
| GET | `/orders/{order_id}/` | 訂單、票券、金額、付款及退款狀態 |
| GET＋POST | `/orders/{order_id}/edit/` | `name`、`email`、`phone`；未付款另傳 `holder_{seat_id}`，與結帳一致 |
| POST | `/orders/{order_id}/pay/` | `result=success` 或 `failure`，回 302 訂單詳情 |
| GET＋POST | `/orders/{order_id}/cancel/` | GET 核對訂單與後果，POST `confirmed=yes` |

結帳 POST：

| 欄位 | 說明 |
|---|---|
| `seats` | 每個 seat_id 一個同名 key，例如 `seats=1&seats=2`；POST 須放 body |
| `name`、`email`、`phone` | 必填訂單聯絡人 |
| `holder_{seat_id}` | 建單時每席必填實名，最多 100 字 |
| `promo_code` | 選填，最多 50 字，只查該活動主辦方的優惠碼 |
| `action` | 必填 `preview` 試算（200）或 `create` 建單（302 到新訂單詳情）；缺漏／其他值回 400，不建單 |

購票規則：

- 每單 1–2 個同場不同座位；同顧客同場有效保留＋已付款合計最多 2 張。試算不占位，建單才保留。
- 付款期限為「建單後 15 分鐘」與「開演」中較早者；到期自動取消釋位，失敗重試不延長期限。
- 付款成功永久鎖定實名。未開演且有效的訂單可改聯絡資料，未付款另可改實名；不可改座位、場次或金額。
- 顧客開演前可整單取消，已付則模擬全額退款；主辦方只可取消自己活動的未付款單。
- 付款後請讀取訂單詳情確認結果。原始訂單狀態為 `pending`／`paid`／`cancelled`，付款狀態為 `unpaid`／`paid`／`refunded`；畫面顯示對應中文或英文。

## 4. 主辦方管理

以下僅限主辦方自己的資料。父層 ID 也必須屬於自己，不能傳 `organizer`、`organizer_id`、`owner`、`owner_id` 指定或移轉歸屬。

| 方法 | 路徑 | 用途／欄位 |
|---|---|---|
| GET | `/manage/` | 管理總覽 |
| GET＋POST | `/manage/profile/` | 公開資料：`name`，以及至少一項有效 `email`／`phone` |
| GET | `/manage/orders/` | 自己活動的全部訂單 |
| GET | `/manage/reports/` | 銷售、營收、票券狀態、場次表現、優惠碼使用五類 HTML 報表 |
| GET＋POST | `/manage/orders/{order_id}/release/` | GET 確認；POST `confirmed=yes`，未付款整單取消，已付款禁止釋位 |
| GET＋POST | `/manage/{kind}/` | 清單與新增；成功回 302 同清單 |
| GET＋POST | `/manage/{kind}/{id}/edit/` | 編輯；成功回 302 kind 清單 |
| GET＋POST | `/manage/{kind}/{id}/remove/` | GET 確認；POST 必須 `confirmed=yes`，成功回 302 kind 清單 |

kind 與新增／編輯欄位如下；未標選填者必填，編輯須送完整必填欄位。

| kind | 欄位 |
|---|---|
| `concert` | `name`（≤150 字）；選填 `description` |
| `show` | `concert`、`starts_at`（例如 `2030-12-31T19:30`，台北時間）、`location`（≤150 字） |
| `zone` | `show`、`name`（≤50 字）、`price`（非負、最多兩位小數） |
| `seat` | `zone`、`number`（≤50 字） |
| `promo` | `code`（≤50 字）、`kind=fixed` 或 `percent`、`value`；選填 `enabled=on`、`start_date`／`end_date`（YYYY-MM-DD） |

fixed 為正數折抵金額；percent 為 1–100 整數，10 代表折抵 10%。省略 enabled 代表停用，省略日期代表該側不限；起日不可晚於迄日。同主辦方優惠碼不分 ASCII 英文大小寫且唯一，不得改名；移除保留歷史。

至少配置一個已定價座位，場次才公開。有交易／引用歷史的配置會限制修改與刪除；主辦方公開資料只能編輯自己的資料，不提供獨立 organizer CRUD 或帳號刪除。詳見 [SRS RR-15a–c](../SRS.md)。

## 5. 最短呼叫範例

在專案根目錄執行；先依 [README](../README.md) 啟動本機服務。

```bash
# 只讀公開活動 HTML
curl -sS 'http://127.0.0.1:8000/?status=available'
.venv/bin/python examples/http_client.py browse

# 開發服務須以 SUPERIOR_DEBUG=1、SUPERIOR_ALLOW_DEMOS=1 啟動才允許 demo。
# 建立新主辦方與一場可售活動，輸出 show_id、seat_id 等摘要
.venv/bin/python examples/http_client.py organizer-demo --allow-write

# 用上一步的實際 ID 替換 123、456：註冊顧客→試算→下單→模擬付款→取消退款
.venv/bin/python examples/http_client.py customer-demo \
  --allow-write --show-id 123 --seat-id 456 --promo-code EXAMPLE10
```

**兩個 demo 會保留帳號、活動與交易歷史，必須明確加 `--allow-write`，且伺服器允許開發 demo；預設拒絕寫入。** 希望自動清除測試資料時，直接執行下方 pytest：它會建立並銷毀隔離測試庫。密碼由隱藏提示或 `TICKET_EXAMPLE_PASSWORD` 取得；指令輸出的 JSON 是本機摘要。

既有帳號可直接使用 [Python client](../examples/http_client.py)，自動處理 Cookie、CSRF、登入驗證碼，並保留原始 302：

```python
from getpass import getpass
from examples.http_client import TicketClient

client = TicketClient('http://127.0.0.1:8000')
client.login('organizer', input('Email: '), getpass('Password: '))
client.set_language('zh-hant')
print(client.expect(client.get('/manage/reports/'), 200).html)
```

## 6. 機器可讀結果與驗證

- 管理新增／編輯的 302 回應帶 `X-Record-ID`，client 直接取得該次寫入 ID，不比較列表、不受列表分頁或其他人新增影響。驗證碼仍以 `id="challenge-code"` 定位，但解析不依賴 strong／span／div 標籤。
- 訂單詳情 GET 帶 `X-Order-ID`、`X-Order-Status`、`X-Payment-State`、`X-Order-Total`、`X-Refund-Amount`。這些 header 與 HTML 使用同一份已授權快照，回應不快取。client 在建單、失敗付款、成功付款及取消後逐步檢查狀態，並確認退款等於實付；不符就報錯，不會輸出成功摘要。
- GET 不寫入訂單／票券／占位；到期保留在讀取快照中視為已取消且不占位。背景 `.venv/bin/python manage.py expire_orders --loop` 每 5 秒落實取消與釋位；寫入操作亦會先清理並重新驗證。`scripts/dev.sh` 已自動啟動及停止此 worker；即使 worker 延遲，過期座位仍不算有效保留。

自動清除的範例驗證：`.venv/bin/pytest tests/test_http_examples.py tests/test_review_fixes.py -q`。測試涵蓋中英文流程、實際業務失敗、操作防呆、唯讀查詢及 demo 保護；不動示範訂單。

維護依據：[路由](../superior/urls.py)、[表單](../tickets/forms.py)、[HTTP 行為](../tickets/views.py)、[業務規則](../tickets/services.py)。

## 7. `/api/v1/` JSON REST API

上述 HTML／表單介面與 Session、CSRF、6 位數驗證碼登入全部保留。另有一套獨立的 JSON API：

- Swagger UI：`GET /api/v1/docs`
- OpenAPI 3 文件：`GET /api/v1/openapi.json`
- OpenAPI 的每個 path 已包含 `/api/v1` 前綴；匯入測試工具時 server／host 設為 origin（例如 `http://127.0.0.1:8000`），不要再重複拼接 `/api/v1`。
- API 路徑不加結尾 `/`；request 與 response 使用 `application/json`。
- 日期時間輸出為 ISO 8601 Asia/Taipei（例如 `2030-12-31T19:30:00+08:00`）；金額輸出為保留兩位小數的字串。
- 所有 GET 都是唯讀快照。逾期未付款單會在輸出中投影為已取消，但 GET 不會修改訂單或釋放資料庫占位；後續寫入與背景 worker 仍負責落實清理。

### Bearer Token

API 登入不使用 HTML 登入頁的 Session 或驗證碼。先呼叫 `POST /api/v1/auth/login`，再傳送：

```http
Authorization: Bearer <access_token>
```

Token 由 Django `SECRET_KEY` 簽章，預設有效 24 小時、不建立伺服器端 Token session，並綁定帳號角色與目前密碼；改密碼後舊 Token 自動失效。可用 `SUPERIOR_API_TOKEN_MAX_AGE` 設定秒數。Swagger UI 可在右上角 **Authorize** 貼上 Token 後直接測試受保護端點。

```bash
curl -sS http://127.0.0.1:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"role":"customer","email":"fan@superior.local","password":"LiveMusic2026!"}'

curl -sS http://127.0.0.1:8000/api/v1/auth/me \
  -H "Authorization: Bearer $ACCESS_TOKEN"
```

認證端點：

| 方法 | 路徑 | JSON body／用途 |
|---|---|---|
| POST | `/api/v1/auth/register/customer` | `name`、`email`、`phone`、`password` |
| POST | `/api/v1/auth/register/organizer` | `name`、`email`、`password`、`organization_name`；`contact_email`／`contact_phone` 至少一項 |
| POST | `/api/v1/auth/login` | `role=customer` 或 `role=organizer`、`email`、`password`；回 `access_token`、期限與帳號資料 |
| GET | `/api/v1/auth/me` | 目前 Token 的帳號資料 |

### 公開與顧客端點

| 方法 | 路徑 | 用途 |
|---|---|---|
| GET | `/api/v1/concerts` | 查詢參數 `status` 可為 `all`、`available`、`sold_out`、`ended` |
| GET | `/api/v1/concerts/{concert_id}` | 活動詳情 |
| GET | `/api/v1/shows/{show_id}` | 場次、票區價格、每席 `available`、`reserved` 或 `sold` 狀態 |
| GET／PUT | `/api/v1/profile` | 讀取／完整更新顧客 `name`、`email`、`phone` |
| POST | `/api/v1/shows/{show_id}/checkout/preview` | `seats`、選填 `promo_code`；只試算，不占位 |
| POST | `/api/v1/shows/{show_id}/checkout` | `seats`、`name`、`email`、`phone`、`holders`、選填 `promo_code`；建單回 201 |
| GET | `/api/v1/orders` | 顧客自己的訂單；查詢參數 `period` 可為 `upcoming` 或 `past` |
| GET／PATCH | `/api/v1/orders/{order_id}` | 詳情／修改聯絡人；未付款可修改實名 |
| POST | `/api/v1/orders/{order_id}/pay` | `result=success` 或 `result=failure` 模擬付款 |
| POST | `/api/v1/orders/{order_id}/cancel` | 取消；已付款則模擬全額退款 |

`holders` 建議使用 `{ "<seat_id>": "實名" }`；也接受與 `seats` 同順序的姓名陣列。PATCH 可只送要改的聯絡欄位，且 `holders` 物件可只列要改的座位。座位、金額與場次不能透過 PATCH 變更。

### 主辦方端點

| 方法 | 路徑 | 用途 |
|---|---|---|
| GET／PUT | `/api/v1/manage/profile` | 自己的公開主辦方資料 |
| GET | `/api/v1/manage/orders` | 自己活動的訂單 |
| POST | `/api/v1/manage/orders/{order_id}/release` | 釋放未付款訂單 |
| POST | `/api/v1/manage/orders/{order_id}/cancel` | 取消自己活動的未付款訂單 |
| GET | `/api/v1/manage/reports` | `sales`、`revenue`、`ticket_status`、`performance`、`promos` 五類結構化報表 |

`concerts`、`shows`、`zones`、`seats`、`promos` 五組管理資源均有以下路由，並嚴格限制為 Token 所屬主辦方：

| 方法 | 路徑 | 用途 |
|---|---|---|
| GET／POST | `/api/v1/manage/{resources}` | 清單／新增（201） |
| GET／PUT／DELETE | `/api/v1/manage/{resources}/{id}` | 單筆／完整更新／移除（204） |

欄位與上方 HTML 管理介面相同；關聯欄位分別為 `show.concert`、`zone.show`、`seat.zone`。刪除 promo 為保留歷史的軟刪除，列表可用 `?include_removed=true` 查詢；其餘歷史資料保護規則直接由既有 `tickets/services.py` 套用。

### JSON 錯誤

API 操作的預期錯誤均為 `{"detail":"錯誤訊息"}`：未認證為 401、角色不符為 403、資源不存在或不屬於該主辦方為 404、JSON 欄位／路徑／查詢型別或列舉不符為 422、JSON 無法解析或既有業務規則拒絕為 400。未定義路徑或不支援的方法仍由框架處理，不屬於下表的正常操作結果。

錯誤判定有固定順序：checkout／preview 先解析公開 show，再檢查顧客角色，所以主辦方 Token 配不存在的 `show_id` 回 404；存在且公開的 show 才回 403。`order_id` path 目前先以字串接收，再交由 service 解析 UUID，因此格式不合法與不存在／不可見訂單均回 404，而不是 path 422；PATCH／pay 的 body 若先驗證失敗仍可回 422。這是既有 adapter 合約，不改變 SRS 業務規則。

### 完整操作與狀態碼

`公開` 不需 Token；`任一` 只需有效 Token；`顧客`／`主辦方` 除有效 Token 外還會檢查角色。下表是實際匯出 OpenAPI 的 47 個操作；錯誤碼只列該操作可能發生者。

| 方法 | 路徑 | 認證／角色 | 成功 | 錯誤 |
|---|---|---|---|---|
| POST | `/api/v1/auth/register/customer` | 公開 | 201 | 400, 422 |
| POST | `/api/v1/auth/register/organizer` | 公開 | 201 | 400, 422 |
| POST | `/api/v1/auth/login` | 公開 | 200 | 400, 401, 422 |
| GET | `/api/v1/auth/me` | 任一 | 200 | 401 |
| GET | `/api/v1/concerts` | 公開 | 200 | 422 |
| GET | `/api/v1/concerts/{concert_id}` | 公開 | 200 | 404, 422 |
| GET | `/api/v1/shows/{show_id}` | 公開 | 200 | 404, 422 |
| GET | `/api/v1/profile` | 顧客 | 200 | 401, 403 |
| PUT | `/api/v1/profile` | 顧客 | 200 | 400, 401, 403, 422 |
| POST | `/api/v1/shows/{show_id}/checkout/preview` | 顧客 | 200 | 400, 401, 403, 404, 422 |
| POST | `/api/v1/shows/{show_id}/checkout` | 顧客 | 201 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/orders` | 顧客 | 200 | 401, 403, 422 |
| GET | `/api/v1/orders/{order_id}` | 顧客 | 200 | 401, 403, 404 |
| PATCH | `/api/v1/orders/{order_id}` | 顧客 | 200 | 400, 401, 403, 404, 422 |
| POST | `/api/v1/orders/{order_id}/pay` | 顧客 | 200 | 400, 401, 403, 404, 422 |
| POST | `/api/v1/orders/{order_id}/cancel` | 顧客 | 200 | 400, 401, 403, 404 |
| GET | `/api/v1/manage/profile` | 主辦方 | 200 | 401, 403 |
| PUT | `/api/v1/manage/profile` | 主辦方 | 200 | 400, 401, 403, 422 |
| GET | `/api/v1/manage/orders` | 主辦方 | 200 | 401, 403 |
| POST | `/api/v1/manage/orders/{order_id}/release` | 主辦方 | 200 | 400, 401, 403, 404 |
| POST | `/api/v1/manage/orders/{order_id}/cancel` | 主辦方 | 200 | 400, 401, 403, 404 |
| GET | `/api/v1/manage/reports` | 主辦方 | 200 | 401, 403 |
| GET | `/api/v1/manage/concerts` | 主辦方 | 200 | 401, 403 |
| POST | `/api/v1/manage/concerts` | 主辦方 | 201 | 400, 401, 403, 422 |
| GET | `/api/v1/manage/concerts/{record_id}` | 主辦方 | 200 | 401, 403, 404, 422 |
| PUT | `/api/v1/manage/concerts/{record_id}` | 主辦方 | 200 | 400, 401, 403, 404, 422 |
| DELETE | `/api/v1/manage/concerts/{record_id}` | 主辦方 | 204 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/shows` | 主辦方 | 200 | 401, 403 |
| POST | `/api/v1/manage/shows` | 主辦方 | 201 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/shows/{record_id}` | 主辦方 | 200 | 401, 403, 404, 422 |
| PUT | `/api/v1/manage/shows/{record_id}` | 主辦方 | 200 | 400, 401, 403, 404, 422 |
| DELETE | `/api/v1/manage/shows/{record_id}` | 主辦方 | 204 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/zones` | 主辦方 | 200 | 401, 403 |
| POST | `/api/v1/manage/zones` | 主辦方 | 201 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/zones/{record_id}` | 主辦方 | 200 | 401, 403, 404, 422 |
| PUT | `/api/v1/manage/zones/{record_id}` | 主辦方 | 200 | 400, 401, 403, 404, 422 |
| DELETE | `/api/v1/manage/zones/{record_id}` | 主辦方 | 204 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/seats` | 主辦方 | 200 | 401, 403 |
| POST | `/api/v1/manage/seats` | 主辦方 | 201 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/seats/{record_id}` | 主辦方 | 200 | 401, 403, 404, 422 |
| PUT | `/api/v1/manage/seats/{record_id}` | 主辦方 | 200 | 400, 401, 403, 404, 422 |
| DELETE | `/api/v1/manage/seats/{record_id}` | 主辦方 | 204 | 400, 401, 403, 404, 422 |
| GET | `/api/v1/manage/promos` | 主辦方 | 200 | 401, 403, 422 |
| POST | `/api/v1/manage/promos` | 主辦方 | 201 | 400, 401, 403, 422 |
| GET | `/api/v1/manage/promos/{record_id}` | 主辦方 | 200 | 401, 403, 404, 422 |
| PUT | `/api/v1/manage/promos/{record_id}` | 主辦方 | 200 | 400, 401, 403, 404, 422 |
| DELETE | `/api/v1/manage/promos/{record_id}` | 主辦方 | 204 | 400, 401, 403, 404, 422 |

### Request schema 與必填欄位

未列為選填者皆必填。PUT 是完整更新；PATCH 只更新有提供的欄位。所有有 body 的操作都使用 `application/json`。

| Schema／操作 | 必填 | 選填／預設 |
|---|---|---|
| `CustomerRegisterIn` | `name`, `email`, `phone`, `password` | — |
| `OrganizerRegisterIn` | `name`, `email`, `password`, `organization_name` | `contact_email=null`, `contact_phone=null`；業務規則要求至少一項聯絡方式 |
| `LoginIn` | `role`（`customer` 或 `organizer`）, `email`, `password` | — |
| `CustomerProfileIn` | `name`, `email`, `phone` | — |
| `PreviewIn` | `seats` | `promo_code=""` |
| `CheckoutIn` | `seats`, `name`, `email`, `phone`, `holders` | `promo_code=""` |
| `OrderUpdateIn` | — | `name`, `email`, `phone`, `holders`，均預設 `null` |
| `PaymentIn` | `result`（`success` 或 `failure`） | — |
| `OrganizerProfileIn` | `name` | `email=null`, `phone=null`；業務規則要求更新後至少一項聯絡方式 |
| `ConcertIn` | `name` | `description=""` |
| `ShowIn` | `concert`, `starts_at`, `location` | — |
| `ZoneIn` | `show`, `name`, `price` | — |
| `SeatIn` | `zone`, `number` | — |
| `PromoIn` | `code`, `kind`（`fixed` 或 `percent`）, `value` | `enabled=false`, `start_date=null`, `end_date=null` |

查詢參數：`GET /concerts` 的 `status` 選填、預設 `all`；`GET /orders` 的 `period` 選填、預設 `upcoming`；`GET /manage/promos` 的 `include_removed` 選填、預設 `false`。所有 `{concert_id}`、`{show_id}`、`{record_id}` 為整數；`{order_id}` 為 UUID 字串。取消與釋放 POST 沒有 request body。

### Response schema

| 操作類型 | Response schema |
|---|---|
| 註冊／目前帳號 | `AccountOut` |
| 登入 | `AuthOut`（`access_token`, `token_type`, `expires_in`, `account`） |
| 活動列表／詳情 | `ConcertOut[]`／`ConcertOut` |
| 場次詳情 | `ShowOut` |
| 顧客／主辦方 profile | `CustomerProfileOut`／`OrganizerProfileOut` |
| 試算 | `MoneySummaryOut` |
| 訂單列表／詳情／付款／取消 | `OrderOut[]`／`OrderOut` |
| 釋位 | `ReleaseOut`（`released_seats`, `order`） |
| 五類報表 | `ReportsOut` |
| 管理資源 | `ManagedConcertOut`, `ManagedShowOut`, `ManagedZoneOut`, `ManagedSeatOut`, `ManagedPromoOut`；列表為對應陣列 |
| 預期錯誤 | `DetailOut`（`detail`） |
| DELETE 成功 | 無 body（204） |

精確欄位型別、nullable、日期與列舉值以實際匯出的 [OpenAPI 規格](openapi.json) 為準；測試人員的端到端指令見 [API Quickstart](API_QUICKSTART.md)。

API 回歸測試：`.venv/bin/pytest tests/test_api_v1.py -q`；完整驗證仍使用 `.venv/bin/pytest -q`。
