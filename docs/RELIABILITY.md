# 結帳復原與可重跑實驗

## 顧客看不到結帳結果時

結帳建立一張待付款訂單並短暫保留座位。付款成功後票才生效。瀏覽器逾時只能說明顧客沒收到回覆，資料庫可能已經建單。

1. 切換到包含此變更的分支，依根目錄 README 安裝相依套件並設定測試資料庫。執行 `python manage.py migrate` 套用 0003。舊訂單保留，沒有新編號。
2. 網頁結帳表單預先產生一次購買用的 UUID。送出後若瀏覽器逾時，回到原表單使用查詢連結，或查看「我的訂單」。新開的結帳頁會產生另一個編號。查到待付款訂單後可繼續付款。
3. API 客戶端在第一次 POST 前保存 UUID，在 `POST /api/v1/shows/{show_id}/checkout` 帶入 `Idempotency-Key` 標頭。原先的內容格式不變，舊客戶端省略標頭時沒有這項重送保障。
4. 首次建單回 201。用同一顧客登入，向 `GET /api/v1/checkouts/{key}` 查詢。200 回傳現有訂單。404 代表尚未找到本人訂單，原請求可能在排隊。短暫等待後，可用相同的編號、場次、座位順序、持票人、聯絡資料與優惠碼再次送出。已建單會回 200，不會展延期限。改變內容卻沿用已建單的編號會回 409。取消、過期後想重新購買時要換新編號。

同一顧客與編號有資料庫唯一限制。交易鎖內比對原始內容的摘要，付款仍由原本的付款端點執行。測試會捨棄第一次成功回覆，再並行送出兩次並核對訂單、票與占位數量。這個測試模擬客戶端遺失回覆，未切斷實體網路。

## 可分開啟用的設定

- `SUPERIOR_BATCH_SEAT_LOOKUP=1` 在讀取座位圖時一次取回該場所有有效占位。預設 0 逐席查詢。交易鎖與建單時的座位檢查保留。
- `SUPERIOR_CHECKOUT_IN_FLIGHT` 預設 0 關閉。正整數限制每個應用程式行程同時處理幾筆新結帳，額滿回 429 和 `Retry-After: 1`。稍後用同一編號重試。此限制不涵蓋其他行程、代理伺服器的排隊或查單。測試應使用支援多執行緒的伺服器並依量測決定上限。
- 改動後須重啟應用程式。回復原設定可將兩者設為 0。實驗室每輪會另外指定查詢模式。

## 自動檢查

在本機的獨立 PostgreSQL 測試環境執行。安裝瀏覽器後可跑完整套件。Windows 已有 Edge 時可在最後一行加 `--browser-channel msedge`。

```sh
python manage.py makemigrations --check --dry-run
python -m pytest -q tests/test_checkout_retry.py tests/test_admission.py tests/test_evidence_guards.py perf/run_01/tests
python -m playwright install chromium
python -m pytest -q --liveserver=127.0.0.1:0
```

推上啟用 Actions 的 GitHub 分支後，push、PR 與手動啟動會跑回歸測試。只執行 pytest 不會啟動壓測、重啟伺服器或清空實驗環境。

## 另行執行負載實驗

從專案根目錄依 [實驗室說明](../perf/run_01/README.md) 建立專用 Linux Compose 環境，完成至 `labcompose create app worker`。只用隔離的 st26lab 及全新 LOAD_OUT。每輪重設測試資料。先預覽，再選需要的組別。

```sh
python3 -m perf.run_01.campaign
python3 -m perf.run_01.campaign --only flash --run
python3 -m perf.run_01.campaign --only normal --run
python3 -m perf.run_01.load_lab long_control control 110 2 batch
python3 -m perf.run_01.load_lab long_app app 110 2 batch
python3 -m perf.run_01.sustained "$LOAD_OUT/runs/long_control" "$LOAD_OUT/runs/long_app"
```

- 搶票 12 輪，每組 3 次。100 人搶 20 席，逐席與批次交替先後。另以批次版比較 500 人分 10 或 25 秒送達。這是控制到達速度的實驗，與應用程式的 429 限制分開評估。
- 日常 12 輪，每秒啟動 1 或 4 個使用者流程，兩版各跑三次。先暖機 60 秒，接著量 180 秒。資料檢查涵蓋全程，統計按流程開始時間排除暖機。每秒取 Linux 主機 CPU 累積計數與可用記憶體。CPU 使用率約為 1 減去閒置增量除以總增量。
- 復原實驗每秒讀取兩次，每兩秒以新顧客建單、付款、查單。從恢復指令後第一個完整秒起，每秒檢查一組連續三段 30 秒。每段要求 15 次購票檢查全成功、60 次排定的讀取成功、購票完成量至少為對照的 95%、讀取 p95 至多為對照的 120%，且兩端待完成數未增加。按排定時間分組，待完成數包括排隊與執行中的操作。sustained_s 計到第三段結束，空值只能表示觀察期間未證實。即使恢復了，也須另外檢查中斷期間的錯誤和帳目。
- 結束後依實驗室說明停掉專用服務。不可將重設或中斷操作指向共用主機。

## 保存與複核

```sh
python3 -m perf.run_01.evidence "$LOAD_OUT/runs" evidence.zip --count 26
python3 -m perf.run_01.load_replay extracted/runs
```

第一行的 26 是上述 12 + 12 + 2 全跑完的預期數量，只跑一部分時請改成實際輪數。用全新檔名。處理舊資料時另加 `--regrade`，保留原判定並在副本上重算。僅封裝實驗假資料，禁止放入真人資料、密碼或其他伺服器日誌。解壓縮到 extracted 後，在包含這份程式的目錄執行第二行，只需 Python 標準函式庫。可用 SHA256SUMS 比對檔案是否改變。

每輪的 plan 記錄條件，manifest 記錄起始帳號與座位，traffic 是顧客端紀錄，requests 是其中的訂單操作，server 是伺服器量測，snapshot 是結束時的資料庫狀態。ledger 核對帳目，audit 補查退款、回應與特定情境。查詢不能解釋新訂單，逾時建單須核對顧客、場次、完整座位、時間及是否為既有訂單。多筆可能結果或尚未排空時保留不確定性。

PASS 只代表檢查通過，不保證夠快。FAIL 要看 findings。INCONCLUSIVE 代表欠缺足夠證據。離線重跑成功只表示判定可重現。

## 完整比較實驗（Windows 或 Linux）

需有完整 Git 歷史、乾淨的工作目錄、Python 3.12+、Docker Linux 引擎及 Compose。從專案根目錄執行。第一次可只預覽，再用全新輸出路徑跑 3 輪小型限制組或全套 62 輪。

```sh
python -m perf.run_01.compare
python -m perf.run_01.compare --only limits --run artifacts/limits01
python -m perf.run_01.compare --run artifacts/final01
```

- sales 共 36 輪。三種配置輪流先跑，亂數種子 26、42、73。測試 100 人搶 20 席、500 人分 10 或 25 秒搶 100 席、100 人搶同一席。
- A 和 B 從 499c573 匯出舊版 tickets、superior。A 逐席查詢，B 在實驗室使用舊批次方案。C 使用目前提交的整合版、批次查詢與結帳識別碼。各組共用同一測試驅動程式，舊版和新版使用不同專案及資料卷。每輪重設假帳號與場次。
- daily 共 12 輪，A 與 C 各用兩種速率、三個種子，暖機 60 秒再量 180 秒。steps 只評估 C 讀取座位圖，分 8 輪各 30 秒，每秒 5 到 50 次。不能用讀取上限推算結帳容量。
- limits 共 3 輪，固定兩個行程、各四個執行緒。C 不限，D1、D2 每個行程分別允許同時 1、2 人結帳。以 429、成功建單、未回覆、未配置座位和延遲共同判讀。其他組每行程兩個執行緒。
- recovery 共 3 輪，包含對照及中斷應用程式、資料庫各 110 秒。recovery.json 保存三段持續復原檢查。實驗失敗時保留已產生的本機紀錄。正常或例外離開時移除本次建立的專用容器、資料卷與臨時映像。
- RESULTS.md 與 summary.csv 供閱讀。evidence.zip 含篩選過的假資料。原始目錄可能含測試登入資料，勿公開。成功封存只表示結果可重算，務必檢查 ledger 和 audit。

### 故障注入及變異測試

在獨立 pytest 資料庫設定下執行下列指令。第一行以本機 HTTP 代理丟棄已成功建單的回覆，分別以 2、10、50 個並行請求驗證只有一張訂單、一張票與一筆占位。第二行會先跑控制組，再用五份隔離的程式副本修改限購、退款、付款期限、識別碼衝突與過期清理規則。輸出每個變異被哪些測試抓到。此分數只適用於這五種人工指定的錯誤。

```sh
python -m pytest -q tests/test_lost_reply.py --liveserver=127.0.0.1:0
python scripts/mutation_check.py
```

## Database outage and clean-room replay

API database connectivity failures return HTTP 503 with Retry-After in seconds and no-store. A write may already have committed. Check the authenticated order first and use the same Idempotency-Key and unchanged payload for a checkout retry. Never blindly retry a purchase with a new key. Clients without a key should inspect their orders before taking action.

Run `python -m perf.run_01.compare --only recovery --run artifacts/recovery01` with Docker Desktop in Linux mode. The original strict availability check still marks 5xx checkout attempts as failures. After the timed DB snapshot the lab retries each 503 checkout twice with its original key. retry.json is a separate post-recovery observation. Verify the same buyer, show, order ID, tickets and seat claims with load_replay. No extra payments are made.

To reproduce the December 27 Windows delivery on a fresh Linux filesystem, from the repository root in PowerShell run the following for the trusted Group 19 archive. The archived verifier executes in a networkless container without access to the host project, database or Docker socket.

```powershell
$zip = (Resolve-Path ../Group19_Docker_20261227.zip).Path
Get-Content -Raw scripts/verify_delivery.py | docker run --rm -i --network none --read-only --cap-drop ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,noexec,size=512m --user 65534:65534 --mount "type=bind,source=$zip,target=/delivery.zip,readonly" python:3.12-slim python -ISB - /delivery.zip
```

A container checks portability of the archived evidence and evaluator, not hardware independence or independent implementation of the business rules.
