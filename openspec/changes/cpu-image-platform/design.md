# Design

## Context

重新閱讀原始 Final Project Proposal_group21.pdf 全七頁，並檢查第 4 頁架構圖。第 5 頁明確指定 RDS MySQL；第 6 頁規定只有 Backend-SG 可連資料庫。撤回先前 DynamoDB／Lambda／API Gateway 替代方案，SQLite 只保留作本機開發。

## Goals / Non-Goals

**Goals:** 保留原服務分工，以圖片取代影片、CPU 取代 GPU；以設定檔、部署 CLI、版本化產物與 CloudFormation 減少手動操作。

**Non-Goals:** 不更換正式資料庫、不取消佇列、不建立 GPU、新 IAM 使用者或付費模型訂閱。不替使用者購買網域，不以本地測試冒充 AWS 驗收。

## Decisions

```mermaid
flowchart LR
 Browser --> CF[CloudFront HTTPS]
 CF --> Web[私人 S3 前端]
 CF --> ALB[HTTPS ALB]
 ALB --> API[跨 AZ EC2 Backend ASG]
 API --> RDS[私人 RDS MySQL]
 API --> Q[SQS 與 DLQ]
 Q --> Worker[CPU Worker ASG]
 Worker --> Stage[S3 staging]
 Worker -->|驗證回報| ALB
 API -->|驗證後發布| Pub[S3 published]
 API -->|5 分鐘簽名網址| Browser
```

- 後端透過 DB_HOST 選用 PyMySQL；雲端 worker 不取得 DB 密碼，從 SQS 取任務並呼叫後端 claim／renew／complete。
- 建立 Job 與 outbox 同一 DB 交易。後端 dispatcher 補送佇列；重複訊息由原子租約阻止重算。租約 120 秒，worker 每 10 秒延長租約及 visibility；過期最多重試三次，舊 token 不可覆蓋新結果。
- 工作者寫 staging，後端確認租約、檢查物件、複製到 published，最後提交成功。失敗不提前標成功。DLQ 由後端對帳，不能讓 UI 永久執行中。
- MySQL 目前以 advisory lock 序列化低量交易以保持多後端配額一致；這是低量初版，負載實驗必須量測鎖競爭，未宣稱高吞吐。
- CloudFront 使用 OAC 與私人 S3；API／分享停用快取並轉送 cookie。ALB 443 使用既有 ACM 憑證與可控制 DNS。一般 API 驗證 CloudFront origin secret；internal 路徑驗證 worker token。不得偷偷降級公開 HTTP。
- RDS 私有子網且只接受 Backend-SG 的 3306；後端驗證 RDS TLS CA。Worker 無入站應用流量，亦無資料庫網路通路。
- 私有 app subnets 必須已有 ECR／S3／SQS／SSM／套件／模型所需出口；模板不自動增加 NAT 或 interface endpoints 費用。
- ECR 保存不可覆寫的 release；S3 前端放版本路徑。部署先建 foundation，再發布 images／前端，最後開 compute。重跑同 release 檢查 source digest；回滾切換舊版產物與 CloudFront origin path 並清除 cache，不刪資料。
- 使用既有 Lab instance profile；密碼與 token 存標準 SSM SecureString，runtime env 檔權限 0600。不要把秘密放進 Git、userdata、命令列或 Outputs。
- 前端暫保留輕量原生 JS，S3 靜態網站部署邊界不變；React/Vite 遷移可獨立完成，不能拿此技術差異當作改換雲端架構的理由。

## Risks / Trade-offs

- RDS Multi-AZ 預設關閉、可設定開啟；省額度模式不宣稱已達成資料庫 HA。
- HTTPS 需要既有／課程或合法免費子網域與憑證。未提供時視為前置缺口，不購買新網域、不假設 ALB 預設網址能取得自有 ACM 憑證。
- Lab 權限、機型、網路與費用均須實際驗證。現有角色可能過廣，不宣稱共用 LabRole 已達 IAM 最小權限。
- CPU SD-Turbo 固定 revision／512×512／1 step；必須跑實際 benchmark，不能承諾生成時間。
- Stop 把 ASG 降到零並要求 RDS 停止；ALB／儲存仍有費用，RDS 停止有自動恢復限制。Destroy 保留 S3／ECR／DB 快照／SSM 秘密，須核對殘留成本。

## Migration Plan

SQLite 不自動搬入 RDS。新 RDS 初始化空 schema，再建立各自示範帳戶；若舊本機資料需保留，先備份並另做驗證匯入，不刪原資料。API 對外路徑維持相同，cloud worker 使用獨立模組。

驗證順序：本機 API／假 AWS 協定測試、真 MySQL 整合、模板 lint、Lab preflight、真 AWS 端到端與 CPU 基準、兩 AZ 後端故障／負載／費用實驗。未完成的項目不得勾選。