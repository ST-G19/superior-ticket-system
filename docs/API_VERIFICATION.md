# API Pre-delivery Verification

## 結論

**符合本階段交接條件。** `/api/v1/` 的 47 個操作已逐項對照文件、實作、schema、測試及實際 OpenAPI；第二輪審查後，修正版 Quickstart 已在乾淨 Bash session 與專用資料庫逐行執行，顧客／主辦方流程皆通過。未發現需要修改 SRS、業務規則、資料模型或重大架構的差異。

## 基線

| 項目 | 值 |
|---|---|
| 驗證日期 | 2026-12-01（Asia/Taipei） |
| API 版本 | 1.0.0 |
| 需求版本 | SRS v1.1 Review Draft |
| 專案版本識別 | 此工作目錄不是 Git working tree，無 commit SHA；以本文件日期、API 版本及 `docs/openapi.json` SHA-256 識別 |
| OpenAPI | 3.1.0，29 paths，47 operations |
| OpenAPI SHA-256 | `72be90eb3f1eab7a13fbb0adbb832c7f893b3189cfa05c1500127d6678d85630` |
| 核對來源 | `SRS.md`, `docs/API.md`, `README.md`, `tickets/api.py`, `tickets/schemas.py`, `tests/test_api_v1.py`, 實際 `GET /api/v1/openapi.json` |

## 文件與實作比對

- 47 個操作的 Method、Endpoint、公開／Bearer 認證、顧客／主辦方角色、成功碼與錯誤碼已逐項列在 [API.md](API.md)。
- Request schema 的必填、選填與預設值已對照 `tickets/schemas.py`；完整型別、nullable、列舉與 response schema 以實際匯出的 [openapi.json](openapi.json) 為準。
- HTML 與 JSON API 的登入方式已明確拆分。HTML 使用 Session／CSRF／6 位數驗證碼；JSON API 使用獨立 Bearer Token，兩者不可互換。
- 實際 OpenAPI 原先未充分列出共通錯誤。修正後，所有受保護操作都列 401，所有角色限制操作都列 403；依個別 path、query、body 與資源查找行為列出 400、404、422，錯誤 schema 統一為 `DetailOut`。
- 管理資源的所有權由 Token 所屬主辦方決定；跨主辦方單筆資源與訂單操作實際回 404，列表只回自己的資料。
- 對 SRS 業務規則的抽查包括限購、占位、付款重試、付款後實名鎖定、取消退款、主辦方只取消／釋放未付款訂單、所有權隔離與五類報表。未發現實作違反 SRS 的已確認差異，因此未修改 `SRS.md`。

## 本次修正

1. 修正 `docs/API.md` 開頭「尚未提供 JSON REST API」的過時描述，明確區分兩套介面。
2. 補上 47 個 API 操作矩陣、request 必填／選填欄位、response schema 與精確成功／錯誤碼。
3. 修正 `README.md` 的 demo 寫入說明：`SUPERIOR_ALLOW_DEMOS`／`--allow-write` 只保護 HTML demo client，不限制正常 JSON API；API 寫入會進入目前資料庫。
4. 在 OpenAPI 生成層補足實際存在的 400、401、403、404、422 response，並加入 `x-required-role=customer|organizer` 供 AI 與測試工具判讀；生成與測試都會拒絕重複 JSON key。
5. 新增 [API_QUICKSTART.md](API_QUICKSTART.md)，涵蓋安裝、啟動、測試帳號、Token、兩角色完整 curl 流程、錯誤碼、隔離／清理及測試指令。
6. 從實際運行系統匯出 `docs/openapi.json`；檔案與該次 HTTP 回應逐位元相同，未手寫規格。
7. `pytest -q` 首次被根目錄內交付副本的同名測試阻擋；在 `pytest.ini` 加入 `testpaths = tests`，固定正式測試根後完整回歸通過。交付副本未刪除。
8. 在既有 API 測試加入 OpenAPI 錯誤碼及 `x-required-role` 的防回歸斷言。

### 第二輪最終審查修正

1. Quickstart 的顧客流程只選擇 `status=available` 且仍有可用座位、剩餘限購額度的 show；沒有合格場次或座位時會明確停止，不會誤用第一筆資料。
2. 補上試算、下單、付款失敗、付款成功、取消退款的預期 HTTP code 與主要狀態；取消後以 `GET /orders/{order_id}` 驗證單筆訂單的 `status`、`payment_state`、`refund_amount` 與 `total`。
3. 在任何寫入前要求專用測試資料庫，並補上 `.env` 還原、Linux／Bash、接收端路徑調整、SSH port forwarding、Swagger UI 操作，以及全新資料庫／既有工作區帳號差異。
4. 修正 `API.md` 表格內未跳脫的列舉分隔符；`README.md` 明定 6 位數驗證碼只屬於 HTML 登入。三份操作文件均說明 OpenAPI paths 已含 `/api/v1`，匯入工具時 server URL 不可重複加前綴。
5. 實際驗證錯誤判定順序，結果如下；這是既有 adapter 查找順序，與 API 合約相符，SRS 未規定 HTTP 判定先後，故未修改實作或 SRS。

| 實際 HTTP 情境 | 回應 | 合約判定 |
|---|---|---|
| 主辦方 Token，`POST /shows/999999999/checkout/preview` | 404，`找不到指定的場次。` | 符合 API.md／OpenAPI 的 404 |
| 主辦方 Token，`POST /shows/999999999/checkout` | 404，`找不到指定的場次。` | 符合 API.md／OpenAPI 的 404 |
| `order_id=not-a-uuid`：顧客 GET、PATCH、pay、cancel；主辦方 release、cancel | 全部 404，`找不到指定的訂單。` | 符合 API.md／OpenAPI 的 404 |

## 實際執行結果

以下均為本次驗證實際執行，不沿用舊紀錄。

| 指令／動作 | 結果 |
|---|---|
| `createdb superior_api_verify_20261201` | 成功建立專用資料庫 |
| `PGDATABASE=superior_api_verify_20261201 .venv/bin/python manage.py migrate --noinput` | 全部 migration 成功 |
| `PGDATABASE=superior_api_verify_20261201 .venv/bin/python manage.py seed_demo` | 成功建立三種狀態、每活動兩場次及示範帳號 |
| `PGDATABASE=superior_api_verify_20261201 ... manage.py runserver 127.0.0.1:8765 --noreload` | 啟動成功，Django system check 0 issues |
| `GET /api/v1/docs` | 200，HTML 含 Swagger UI |
| `GET /api/v1/openapi.json` | 200 `application/json`；OpenAPI 3.1.0、29 paths、47 operations |
| 隔離 HTTP 流程腳本 | PASS；註冊／登入、公開查詢、建活動／場次／票區／3 座位、試算、下單、付款失敗、付款成功、顧客退款、主辦方釋位／取消、訂單與五報表均符合預期 |
| 認證／權限／錯誤抽查 | 401 缺 Token、403 錯角色、404 跨主辦方、400 業務拒絕、422 query 驗證均符合 `DetailOut` |
| `.venv/bin/pytest tests/test_api_v1.py -q` | **9 passed in 2.31s**（最終 OpenAPI 修正後重跑） |
| `.venv/bin/pytest -q`（首次） | 收集失敗：交付副本與正式測試同名；未執行測試，已修正 `testpaths` |
| `.venv/bin/pytest -q`（最終程式碼） | **228 passed, 1 warning in 60.28s** |
| `.venv/bin/python manage.py check` | 0 issues |
| `.venv/bin/python manage.py makemigrations --check --dry-run` | No changes detected |
| `.venv/bin/python scripts/check_traceability.py` | 96 SRS IDs mapped；所有引用測試函式存在 |
| `cmp docs/openapi.json /tmp/superior-openapi-final-v2.json` | 相同；JSON key 唯一，SHA-256 如上 |
| `dropdb superior_api_verify_20261201` | 已停止伺服器並成功移除專用資料庫；不可復原，但不含既有 demo 資料 |

第二輪最終審查另外使用 `env -i ... bash --noprofile --norc` 開啟乾淨 Bash session，直接照修正版 [API_QUICKSTART.md](API_QUICKSTART.md) 執行，而非以相似腳本替代：

| 指令／動作 | 結果 |
|---|---|
| `createdb superior_api_handoff`、migrate、`seed_demo` | PASS；專用資料庫成功初始化 |
| `.venv/bin/python manage.py runserver "127.0.0.1:$API_PORT"` | PASS；因既有工作區的 8000 port 已使用，依 Quickstart 設 `API_PORT=8765` |
| Quickstart 顧客段落 | PASS；取得 Token／show／seat／order ID，試算 200、下單 201、付款失敗 200、付款成功 200、取消 200、單筆查詢 200，最終為 `cancelled`／`refunded` 且退款等於總額 |
| Quickstart 主辦方段落 | PASS；取得 Token，建立活動／場次／票區／座位皆 201，訂單與五報表查詢皆 200 |
| 指定錯誤情境的實際 HTTP 呼叫 | PASS；兩個不存在 show 情境與六個格式錯誤 order ID 情境均回上述 404 |
| `.venv/bin/pytest tests/test_api_v1.py -q` | **9 passed in 2.41s**（第二輪最終文件修正後） |
| 停止 worker／server、`dropdb superior_api_handoff` | PASS；8765 port 已關閉，專用資料庫已移除 |

第二輪只修改文件與交付封裝，未修改實際程式碼，因此依任務要求不重跑完整回歸、也不重新匯出未變更的 OpenAPI；上表前段的 **228 passed** 與 OpenAPI SHA-256 為同一最終程式碼的本次交接基線。

完整回歸唯一 warning 是 pytest-playwright 使用 instance method 的 session-scoped fixture 將在 pytest 10 移除。它不影響本次 228 項測試結果，且不屬於 API 交接阻礙。

## 未修復或未驗證

- 未驗證公開部署、TLS、反向代理、非本機 `ALLOWED_HOSTS`、備援／還原及正式環境機密管理；本交付仍是本機開發部署。
- 未做負載、壓力或長時間 soak test；既有全域 transaction lock 的吞吐量未量測。
- 付款／退款本來就是模擬；外部 Email／電話工具的送達不在系統承諾內。
- 未逐一手動觸發每一種業務規則文案；完整 pytest 已覆蓋需求追蹤中的 96 個 SRS ID。
- pytest 10 fixture deprecation warning 尚未修正；不影響目前 pytest 9.2.0。

上述項目不阻礙本階段「本機啟動、呼叫 JSON API、取得正確 OpenAPI」的交接目標。
