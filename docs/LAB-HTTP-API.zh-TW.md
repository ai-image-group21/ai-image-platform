# Folio 在 Learner Lab 使用 API Gateway

目前展示環境由一位組員維護，其他兩位直接用網站帳號驗收即可。網址由 AWS 核發，不需申請 DNS 或另外購買 TLS 憑證。保留同一個 HTTP API 時，日常停機和恢復沿用原網址。若刪除後重建，請重新取得網址。

## 每次上課

1. 在 AWS Academy 點 Start Lab。確認帳號、區域、剩餘時間及預算，更新本機 learner-lab 的臨時憑證。不要把憑證放到 Git、聊天或螢幕截圖。
2. 在 PowerShell 進入專案根目錄，執行下列指令。現有展示環境已發佈，不必重建 VPC 或再次 deploy。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 aws_deploy.py status
```

3. 如果上次執行過 stop，等資料庫完全停止後再執行下列指令。若剛重啟 Lab 且資源正在啟動，先等候，再查狀態。

```powershell
& $py -X utf8 aws_deploy.py resume
& $py -X utf8 aws_deploy.py status
```

4. 只分享輸出的 Website 網址。開啟該網址的 `/api/health`，確認 `api=ok` 和 `workerReady=true`。首次安裝與下載模型需要時間。使用 Sign in → Create account，密碼至少 12 字元。Google 登入須另外設定 Google 用戶端和新網址的授權來源。
5. 先測私有圖庫，再用無痕視窗測分享連結。直接查私人圖片應被拒絕，分享連結預設有效 24 小時，停機期間無法使用。S3 簽名網址只有 5 分鐘效期，請分享網站的 /share/ 連結。
6. 等任務完成後執行停機指令，再回課程頁 End Lab。

```powershell
& $py -X utf8 aws_deploy.py stop
```

本組啟用了 manage_lab_network。stop 會將兩組 ASG 降為零、要求停止 RDS，並移除本組網路堆疊的 NAT 與公有 IPv4。ALB、儲存和保留的 HTTP API 網址仍存在，仍可能扣額度。RDS 連續停止七天後會自動重啟。[AWS RDS 說明](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_StopInstance.html)

## 課堂多人使用

| 項目 | 本組設定 | 判斷方式 |
| --- | --- | --- |
| 網站 | 2 至 3 台 t3.small | API 群組目標平均 CPU 60%，由目標追蹤原則增減 |
| 生圖 | 1 至 4 台 t3.large | 每分鐘看一次 SQS 可見訊息最大數。達 3 筆要求加 1 台，達 10 筆要求加 3 台，總數受上限與配額限制 |
| 縮回 | 生圖回到 1 台 | 連續 12 個一分鐘區間，等候及處理中訊息的最大值之和皆為零，觸發縮減。暖機及冷卻會影響實際時間 |
| 送出限制 | AWS 全站 100 筆排隊及處理中任務 | 每位會員同時 1 筆，每日 UTC 10 筆。額滿回傳 429，請勿連續重送 |
| 網站入口 | 每秒 80 次請求，突發上限 160 | 入口採取節流保護。請求數包含讀圖及狀態查詢，與人數不同 |

排隊數字是較早送出且仍排隊的任務估計值。SQS 標準佇列可能調整順序。每台主機一次處理一張圖，新開的主機還要下載模型。測試 100 筆排隊不等於 100 位使用者都能即時拿到圖。上課前先確認工作室可以完成一張圖。

1. 在 EC2 的 Auto Scaling 群組檢查最小、所需、最大容量及「活動」分頁。若活動失敗，先看是否超出課程權限、vCPU 或 EC2 上限，勿持續提高上限。
2. 在 CloudWatch 檢查 WorkerBacklog 和 WorkerIdle 警示及 SQS 的 ApproximateNumberOfMessagesVisible、ApproximateNumberOfMessagesNotVisible。閒置時 WorkerIdle 進入 ALARM 是縮回訊號。EC2 顯示 InService 時模型可能仍在下載。
3. lab.json 的 BackendCount、BackendMax、WorkerMax 對應本組 2、3、4。resume 讀取雲端堆疊保存的上限。若只要單機生圖，下一次完整部署可將 WorkerMax 設為 1 以停用生圖擴縮。
4. 生成結束且無人使用時依上方指令停機。自動縮減仍會留下三台 EC2，另有 RDS、ALB、NAT、模型下載流量及其他用量，請每日核對剩餘額度。

## 社群作品排序

社群總覽提供最新發布、最早發布和愛心最多，登入後可查看自己的已按讚作品。創作者頁直接顯示該創作者的公開作品，依發布時間由新到舊排列。藝廊依畫面寬度排成一至四欄，每批最多顯示 12 張。按「載入更多作品」會接著往下加，原有作品和留言狀態會保留。鍵盤使用者可按 Enter，載入後焦點會移到第一張新增作品。載入中會暫停按鈕，失敗時可重試。後端沿用游標查詢，縮圖在接近畫面時才載入。按讚總數會同步寫入排序索引，切換排序或篩選會重新載入第一批。愛心數可能在瀏覽期間變動，重新整理可反映當下排行。

API 首次啟動會為已公開作品補上排行資料。在逐台更新 API 的部署方式下，待全部 API 節點升到同一版本，可在任一新版 API 容器執行 `python -m app.feed_rank` 一次，同步更新期間較舊版本的按讚和發表紀錄。

成品和公開作品不會因生成時間自動下架。S3 的七天到期規則只套用到暫存桶，分享連結仍有效 24 小時。

## 工作室設定

以 Google 登入後，個人設定可編輯暱稱和頭貼。若同一帳號也有 Folio 網站密碼，請用帳號密碼登入後再修改網站密碼。已連結 Google 的舊登入狀態也適用此規則。

| 欄位 | 調整方式 |
| --- | --- |
| 英文提示詞 | 寫出主角、場景與光線。先用簡單描述起稿。 |
| 風格 | 自然保留原文。電影、木刻、水彩分別加入對應的英文描述。 |
| 比例 | 正方形 512 × 512、直式 384 × 512、橫式 512 × 384。 |
| 採樣 | 1 至 4 步，預設 1。增加去噪次數會延長 CPU 處理時間，畫面也可能改變，未必更好。 |
| 種子 | 空白會隨機選值。比較步數時固定種子、提示詞、比例與風格。 |

本次分開發布 API 與運算服務，CloudFormation 的 ApiRelease 指定網站和 API 版本，Release 指定現有 worker。日常啟停會沿用各自的版本。下次以 deploy 完整發版時請用全新版本號，兩者將一起更新。

## 初次部署或接手私有版本

依 [從零手冊](AWS-FROM-ZERO.zh-TW.md) 的第 1、3、4、5 節建立網路、安裝依賴及填入 lab.json。略過 CloudFront、OAC 和 VPC Origin。使用相同帳號、同一區域的兩個不同可用區的私有應用子網。請先確認 API Gateway HTTP API、VPC Link V2 及所需服務角色可用。manage_lab_network 僅限由本專案管理且輸出相符的網路堆疊使用。

| 模式 | http_api | private_only |
| --- | --- | --- |
| 本組 HTTPS 網站 | true | false |
| 僅限 VPC 內測試 | false | true |
| 原 CloudFront 架構 | false | false |

兩項均省略時保留舊專案的 CloudFront 行為。使用新版 lab.example.json 會選擇 HTTP API。CLI 會依模式產生 CloudFormation 模板，請勿手動上傳原 CloudFront 版 infra/stack.json。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -X utf8 aws_deploy.py check-lab
& $py -X utf8 aws_deploy.py preflight
```

- 已有私有版本且運算正常時，將兩個欄位改成本組 HTTPS 模式，執行 `& $py -X utf8 aws_deploy.py connect`。這會沿用原版映像與工作節點，逐一更換 API 機器。對已接通的環境執行只會查詢狀態。
- 首次部署或有新的程式碼時，啟動 Docker 後執行 `& $py -X utf8 aws_deploy.py deploy --release folio-api-v2`。每次修改使用不同版本。完整部署可能更換 worker，應避開生成中和展示時段。

## 網路與診斷

公開 HTTPS → HTTP API 的 $default stage → VPC Link → 私有 ALB 80 → EC2 8000。前端隨 API 映像發布，S3 前端桶保留版本副本。API Gateway 覆寫來源驗證標頭，API 只接受指定的 PUBLIC_ORIGIN。請勿公開整合設定或來源密鑰。ALB 只轉發首頁、指定靜態檔、/api/* 與 /share/*。若增加前端檔案，須同步調整 WebRule 和測試。8080 限工作節點，禁止將 /internal/* 對外開放。

| 現象 | 先檢查 |
| --- | --- |
| 502 或 503 | HTTP API 的 VPC Link 是否為 AVAILABLE，ALB 目標群組是否有兩台 healthy，EC2 初始化和映像下載是否完成 |
| 首頁可開、寫入 403 | 使用 Website 的完整 HTTPS 來源，檢查 PUBLIC_ORIGIN、來源標頭和 X-Studio-Request，勿關閉驗證 |
| 429 | 網站入口共用每秒 20 次、突發 40 次的限流目標，另有生成配額，稍後重試 |
| 無法出圖 | 檢查 workerReady、CloudWatch 容器日誌、SQS 及 DLQ。HTTP API 最長 30 秒，生成須維持非同步 |
| 更換環境後找不到舊連結 | 確認使用相同 API ID、分享未過期且作品未刪除 |

此方案沒有 CloudFront 邊緣快取，台灣的前端請求會到美東，後端關機時首頁也會中斷。HTTP API 依請求與傳輸量計費，公開註冊及頻繁重新整理都可能消耗 Lab 額度。用量限制不等於預算上限。請在報告註明課程環境拒絕建立 CloudFront OAC，因此以 API Gateway 替代公開入口。

參考 [AWS 私有整合](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html)、[HTTP API 限制](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-quotas.html)、[API Gateway 計費](https://aws.amazon.com/api-gateway/pricing/)。
