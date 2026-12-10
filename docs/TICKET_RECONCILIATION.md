# 第 3 位組員的票務自動化測試

我們驗證「顧客收到的承諾是否對得上帳本」。同一座位只有一位有效持有人、每人每場最多兩張、取消能再賣，三件事都要用實際回覆與 PostgreSQL 明細驗證。

## 最快重跑方式

先依 [測試環境](TEST_ENVIRONMENT.md) 啟動專用 PostgreSQL。pytest 自行建立 `test_superior_ticket_experiment`，測試場次由 fixture 建立，結束後清除。一次執行一個 pytest 程序。原生環境執行下列指令；若資料庫埠不同，先設定 `SUPERIOR_TEST_DB_PORT`。

```sh
python -m pytest --ds=superior.test_environment_settings --liveserver=127.0.0.1:0 -q tests/test_reconciliation.py tests/test_ticket_scenarios.py
```

Compose 模式執行下列指令。

```sh
docker compose -p superior-ticket-experiment -f compose.test.yaml run --rm app python -m pytest --liveserver=127.0.0.1:0 -q tests/test_reconciliation.py tests/test_ticket_scenarios.py
```

原生 pytest 預設把資料寫入本輪 pytest 暫存目錄。設定 `TICKET_EVIDENCE_DIR=artifacts/reconciliation-evidence/http` 可保留每輪 manifest、requests.jsonl、snapshot.json 和 report.json。全部是測試用合成帳號，登入 Token 和密碼不會寫入請求紀錄。

Windows 跑既有完整測試時先設定 `$env:PYTHONUTF8 = '1'`，讓既有文件測試以 UTF-8 讀取中文。這次原生驗證使用 uv 提供的 Python 3.14 和臨時 PostgreSQL 16.6，埠號為 55433。

## 對已啟動的實驗場次執行

第 2 位先重建場次，停止其他負載工具。從 reset 輸出取得這一輪 manifest 路徑，執行以下其中一個案例。每個案例都需要自己的全新場次。

| reset 情境 | 測試指令的 scenario | 期待結果 |
| --- | --- | --- |
| race | race | 兩個不同顧客搶 A1，一個 201，一個因占位被拒的 400 |
| limit | limit-pending | 甲先保留 A1，再同時訂 A2、A3，只能再成功一筆 |
| limit | limit-paid | 同上一題，但甲先付款 A1，證明已付款也計入上限 |
| cancel | cancel | 甲付款後取消，乙重新購買並付款，最後 A1 有效持有人是乙 |

```sh
python -m scripts.run_ticket_scenario artifacts/experiments/<run_id>/manifest.json --scenario race
```

Compose 中可在同一 project 的 `exec app` 後加上上述 `python -m ...` 指令。程式會使用容器內的 API 位址。結果另建在本輪 `reconciliation-<id>` 目錄，重複執行會保留前次紀錄。若場次已有訂單，會要求使用新一輪。兩個請求沒有時間重疊會標成證據不足，請先保留結果、reset，再試一次。起訖重疊證明客戶端同時等待回覆，資料庫內的處理順序仍由服務決定。

## 第 4 位要交什麼

請在下一輪 reset 前保存本輪所有完成與逾時的操作。`requests.jsonl` 每行是一個 JSON 物件，欄位如下。可以參考 `examples/reconciliation/broken-requests.jsonl`，其中資料是刻意做錯的示範。

| 欄位 | 寫什麼 |
| --- | --- |
| run_id | manifest 中的本輪識別碼 |
| request_id | 本輪唯一的請求編號 |
| operation | checkout、pay、cancel 或 query |
| customer_id、show_id | 顧客和場次的實際 ID |
| seat_ids | 本次操作涉及的座位 ID 陣列；付款、取消也帶原訂單座位 |
| started_at、finished_at | 含時區的 ISO 8601 起訖時間 |
| http_status | HTTP 數字，逾時或沒收到回應用 null |
| order_id | 建單成功的回覆 ID，或付款、取消的目標訂單 ID；未取得時用 null |
| body | API JSON 回覆，保留成功訂單和拒絕原因；登入紀錄請排除 |

停止送出新操作、等待 HTTP 與交易結束，在相同專用資料庫環境執行以下指令。讀取的訂單以 manifest 的場次為範圍，資料庫快照在一個 repeatable-read 唯讀交易中取得，直接讀 Order、Ticket、Claim，獨立於應用程式的購票判定。

```sh
python -m scripts.reconcile_tickets artifacts/experiments/<run_id>/manifest.json <requests.jsonl>
```

指令保存 `<requests>.snapshot.json` 和 `<requests>.report.json`。離線重播使用以下指令，不需要 PostgreSQL。

```sh
python -m scripts.reconcile_tickets <manifest.json> <requests.jsonl> --snapshot <snapshot.json> --output <replay-report.json>
```

| 判定 | 意義 | 結束碼 |
| --- | --- | --- |
| PASS | 本輪已記錄的承諾與快照符合已實作規則 | 0 |
| FAIL | 有確定錯帳、超額持票、非預期 HTTP 錯誤或無法追溯的訂單 | 1 |
| INCONCLUSIVE | 輪次不符、請求重複、時間資料不符、逾時待追查或資料不足 | 2 |

同時有 FAIL 與 INCONCLUSIVE 時，以 FAIL 為整輪結論，報告仍保留各項明細。通用對帳工具檢查資料與 HTTP 回覆的關聯；三個案例的「一定一人成功」與「兩次呼叫有無重疊」等額外條件，由 scenario runner 另行檢查，寫在案例 report.json。離線通用對帳重播的是帳務部分。

每張有效票都必須有一筆正確 Claim。待付款票只在 deadline 與開演時間都未到時有效，已付款票維持有效。已取消的歷史 Ticket 仍保留，不計入占用；逾期 pending 的殘留 Claim 也不計入有效票數。每筆成功建單須對回相同顧客、場次、完整座位組；新訂單須能對回成功或逾時請求。快照時間不適合單獨證明所有過程中的中間狀態，取消案例會另外在轉售前查公開座位狀態。

通用工具保存 400 的實際原因，但混合負載中的每個拒絕原因需要配合當時情境判讀。三個固定案例會檢查特定占位或限購原因。逾時紀錄會列出可能已落庫的訂單，仍維持 INCONCLUSIVE，因為資料庫已建單和顧客收到回覆是兩個不同的事實。

## 上台展示抓錯帳

```sh
python -m scripts.reconcile_tickets examples/reconciliation/manifest.json examples/reconciliation/broken-requests.jsonl --snapshot examples/reconciliation/snapshot.json --output artifacts/broken-demo-report.json
```

這份**合成示範**讓甲、乙都收到 A1 成功，資料庫只有甲的 `one` 訂單。預期回傳 FAIL、結束碼 1，指出乙的 request_id `b` 與不存在的訂單 `missing`。真正系統的結果放在每次實驗目錄。TDD 第一次在模組尚未實作時執行該測試，保存缺模組的失敗輸出；實作後同一測試通過，接著補上取消轉售、錯持有人、超額持票、期限與逾時等測試。
