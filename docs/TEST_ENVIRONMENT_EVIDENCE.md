# 售票測試環境驗證紀錄

驗證日期為 2026-12-10（Asia/Taipei）。分支為 `cylin`，基礎提交為 `0c15c12820c527ce27f7710a9d9c6fe50373aafe`，測試包含當時工作樹中的新增功能。實際執行環境為原生 Windows、Python 3.12.7、Django 5.2.19、PostgreSQL 16.11。PostgreSQL 綁定 `127.0.0.1:55432`，Django 綁定 `127.0.0.1:18080`。套用 contenttypes、sessions 及 tickets 的 migrations 成功。

最終以專用 settings 及 IPv4 loopback 執行完整測試，輸出 `239 passed, 1 warning in 56.14s`，包含 10 個 Chromium 測試及 11 個新重置測試。警告來自 pytest 對 Playwright 的 fixture 宣告方式提出的棄用提醒。大量資料測試建立 501 位顧客、2 個未開演場次及每場 101 個座位。

## AI 協作證據

| 使用者要求 AI 驗證 | 執行前預期 | 實際執行輸出 | 根據輸出做出的技術決定 |
| --- | --- | --- | --- |
| 開發前先執行一項新增功能測試，實作後重跑 | Django 初次找不到命令，加入 command 後通過 | `test_reset_command_is_registered` 初次輸出 `AssertionError: assert None == 'tickets'`，之後輸出 `1 passed` | 以 Django management command 提供重置入口，保存同一測試的紅綠紀錄 |
| 用實際 API 驗證甲取消後乙可買 A1，並查 PostgreSQL | 登入及查詢 200、下單 201、付款與取消 200，SQL 中甲 cancelled，乙 paid 且唯一持有 A1 | `PASS flow`，HTTP 與 SQL 明細見下表 | 實驗證據同時保存 API 回覆與直接 SQL 快照，並在登入回覆中遮蔽 Token |
| 連續重置兩次，確認業務初始狀態一致 | 每輪 A1 available，帳號 2、訂單 0、票券 0、占位 0 | 兩次 `PASS clean`，比對輸出 `PASS identical initial business state` | 每輪保留獨立 manifest 和結果，使用參數和業務狀態比對輪次 |
| 驗證 Compose 以及既有測試相容性 | Compose 設定可解析，測試只寫獨立資料庫 | 官方 Compose CLI 通過 `config --quiet`，但本機缺少 Docker Engine named pipe。首輪 pytest 發現 migration 子程序繼承了外層設定，Playwright 和 pytest 暫存目錄也遇到沙箱權限限制 | 以原生 PostgreSQL 完成實跑，為既有 migration 測試子程序明確指定會讀取其臨時 `PGDATABASE` 的 settings，在允許 Windows 子程序和暫存目錄的環境重跑 |
| 讓重置測試與瀏覽器測試在同一套件中執行 | 重置測試只操作自己的實體資料庫 | 混合測試的首輪輸出 `Other database clients are connected`，重置安全檢查偵測到 pytest 的 session 級 `live_server` 連線。改用獨立資料庫後，重置和 migration 專項輸出 `13 passed in 14.10s` | 在重置測試模組建立並回收自己的 PostgreSQL 資料庫，保留正式重置的斷線規則 |
| 驗證 Windows 的 IPv4 測試入口 | 用 `127.0.0.1` 啟動 pytest 的 live server 也能跑英文瀏覽器流程 | 回歸發現 3 個原測試仍把英文語言 Cookie 綁定 `localhost`，瀏覽器因此收到預設繁體中文 | 使用實際 `live_server.url` 設置測試 Cookie，並在操作文件提供 IPv4 loopback 指令 |

## 實際 API 與 SQL

測試輪次 `f601b99a8f2545b2a4bb7c4912b664da`，場次 ID 2，座位 A1 ID 2。

| 操作 | HTTP／SQL 結果 |
| --- | --- |
| 甲、乙登入 | 各 HTTP 200，顧客 ID 3、4 |
| 甲查詢 A1 | HTTP 200，`available` |
| 甲訂票並付款 | 下單 HTTP 201，`pending`，UUID `180d1cd9-5812-41d5-8c85-f99cca8d8506`。付款 HTTP 200，`paid` |
| 甲取消並查詢座位 | 取消 HTTP 200，`cancelled/refunded`，退款 1000.00。查詢 HTTP 200，A1 `available` |
| 乙訂票、付款並查詢座位 | 下單 HTTP 201，`pending`，UUID `0a0c062c-024f-4a1f-b3a8-c0d2f0daa18b`。付款 HTTP 200，`paid`。查詢 HTTP 200，A1 `sold` |
| PostgreSQL | 甲的訂單已取消並保存退款，乙的訂單為 paid。共 2 筆訂單、2 筆歷史票券、1 筆 Claim，A1 的 Claim 指向乙的 UUID |
| 重置一次 | `3ad3742c657d492cb9d394a6e7fcd45c`，兩人各登入 200，A1 查詢 200、available，兩人查詢訂單各 200、`[]`。SQL 確認 0 筆訂單、票券、占位 |
| 重置兩次 | `e2e45c9cae1844e4acffcf1f21d7e28f`，兩人各登入 200，A1 查詢 200、available，兩人查詢訂單各 200、`[]`。SQL 確認 0 筆訂單、票券、占位 |

## 原始檔案

以下是本機 `artifacts/` 內的實際輸出。此路徑由 Git 忽略，提供給組員或報告前請選取要分享的檔案，避免複製同輪的 `credentials.json`。

- `experiment-evidence/tdd-red.txt`、`tdd-green.txt` 保存同一測試的紅綠終端輸出。
- `experiment-evidence/postgres-version.txt`、`postgres-init.txt`、`migrate.txt` 保存資料庫版本、初始化與 migration。
- `experiment-evidence/compose-config.txt`、`docker-engine.txt` 保存 Compose 設定與 daemon 檢查結果。
- `experiment-evidence/pytest-first.txt`、`pytest-final.txt`、`pytest-verified.txt` 保存初次、本機 localhost 全套件通過，以及最終以 IPv4 loopback 全套件通過的輸出。
- `experiment-evidence/pytest-with-live-server.txt`、`pytest-isolated.txt` 保存連線隔離調整前的混合測試與調整後的專項結果。
- `experiment-evidence/pytest-ipv4-full.txt` 保存修正 Cookie 網域之前的 IPv4 回歸證據。
- `experiments/f601b99a8f2545b2a4bb7c4912b664da/verify-flow.jsonl` 包含真實 HTTP 回覆與 SQL 結果。
- `experiments/3ad3742c657d492cb9d394a6e7fcd45c/verify-clean.jsonl` 和 `experiments/e2e45c9cae1844e4acffcf1f21d7e28f/verify-clean.jsonl` 包含兩輪重置後的 HTTP 回覆與 SQL 結果。
- `experiment-evidence/reset-round-1.txt`、`reset-round-2.txt`、`reset-round-3.txt`、`compare-resets.txt` 保存重置及輪次比對終端輸出。
- `experiment-evidence/reset-refused-lock.txt` 保存使用真實 PostgreSQL advisory lock 阻擋重置的輸出，命令回傳 exit code 1。
- `experiment-evidence/project-checks.txt` 保存 Django check、migration diff、需求追蹤及 Git whitespace 檢查。
- `experiment-evidence/handoff-server.json` 保存最後一輪本機啟動的 PID、manifest 路徑與 API 可售查詢結果。

## Docker Compose 實跑補驗

在這台 Windows 主機以 QEMU 啟動隔離的 Ubuntu 24.04.5 虛擬機，使用 Docker Engine 29.1.3、Compose 2.40.3 及 PostgreSQL 16.16，從本機工作樹副本執行既有 `compose.test.yaml` 與 `scripts/test_env.py`。Django 映像建置、全新資料庫 migration、專用資料庫標記及兩個容器的健康檢查均通過。Django 埠只發布到虛擬機的 `127.0.0.1:18080`，PostgreSQL 的 5432 埠只供 Compose 網路使用。

| 驗證 | 實際結果 |
| --- | --- |
| 取消後重購 | 輪次 `52db3a566e724fa48093d7d72134b818`。甲下單 HTTP 201，訂單 `b9074310-b03c-4ec0-9813-5de3e6a5de80`，取消 HTTP 200 並退款。乙下單 HTTP 201，訂單 `19e8266e-b8a0-4c5c-851b-7ad895b71307`，付款 HTTP 200。SQL 確認唯一的 A1 占位屬於乙 |
| 連續重置兩次 | 輪次 `f5ba7971bb5e4dea9e326e1957768872`、`5c4fcf5d1f4647598d3ebfe7be298123` 均通過。HTTP 確認 A1 可售、甲乙訂單列表皆是 `[]`，SQL 確認訂單、票券、占位皆為 0，並比對兩輪初始業務狀態一致 |
| 容器內重置測試 | `11 passed in 1.68s`，包含大量資料、錯誤資料庫拒絕與交易回滾 |
| 容器內非瀏覽器回歸 | `229 passed, 10 deselected in 37.77s` |

本機 `artifacts/compose-validation.zip` 保存三輪 manifest、HTTP 和 SQL 原始結果、容器輸出、重置及 pytest 紀錄。登入 Token 已遮蔽，壓縮檔排除了 `credentials.json`。
