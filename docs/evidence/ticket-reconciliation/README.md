# 票務測試實際證據

執行日期為 2026-12-10。使用 Windows、uv CPython 3.14.9、獨立臨時 PostgreSQL 16.6，原生資料庫埠 55433。這些檔案來自真實執行，帳號與演唱會由測試建立。

| 證據 | 實際結果 |
| --- | --- |
| tdd-red.txt | 先寫測試並執行，因對帳模組尚未建立而收集失敗 |
| tdd-green-final.txt | 原測試與後續補充的對帳案例，21 passed |
| regression-final.txt | 非瀏覽器回歸測試，254 passed，10 deselected |
| race/ | 真實 HTTP 兩人搶同座，一筆成功、一筆座位占用拒絕，帳本唯一持有人，PASS |
| limit-pending/ | 已有一張待付款票，再同時買兩席，只一筆成功，PASS |
| limit-paid/ | 已有一張已付款票，再同時買兩席，只一筆成功，PASS |
| cancel/ | 付款、取消退款、查詢釋位、另一人訂票並付款，PASS |
| broken-report.json | 手造錯帳的 FAIL 示範，識別乙的請求 b 和不存在的訂單 missing |

每個真實案例目錄包含 manifest、逐筆回覆 requests.jsonl、獨立 SQL 快照 snapshot.json、案例判定 report.json。檔案保留實際 ID 和時間，所以會隨每次重跑改變。pytest 的 manifest 版本欄位標示 pytest-working-tree；各測試來源檔案的 SHA-256 另記在 source-hashes.json，可與此提交的來源核對。

首次較廣回歸遇到既有文件測試以 cp950 讀 UTF-8 中文，以及新增對帳測試對重複紀錄的判定有誤。最終執行設定 PYTHONUTF8=1，並修正為同請求重複記錄回報證據不足、不同請求卻收到同一建單 ID 回報錯帳，再取得上述結果。瀏覽器測試由本次命令排除。

另外使用專用資料庫的正常 reset、runserver 與 CLI 入口實測一輪 race，得到 PASS；保存快照離線重播也得到 PASS。該輪完整資料保存在本機 artifacts/experiments/4180f6c0b6924a7dae6957bd80064cc2。機器上可重新建立新的輪次，依測試說明重跑。

重播這裡的真實資料可執行以下指令。

```sh
python -m scripts.reconcile_tickets docs/evidence/ticket-reconciliation/race/manifest.json docs/evidence/ticket-reconciliation/race/requests.jsonl --snapshot docs/evidence/ticket-reconciliation/race/snapshot.json --output artifacts/race-replay.json
```

通用對帳會重播帳務關聯。完整情境的成功人數、拒絕原因、時間重疊等條件由 runner 產生的 report.json 保存。
