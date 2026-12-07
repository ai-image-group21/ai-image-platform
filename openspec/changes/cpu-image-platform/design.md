# Design

> 2026-12-07 實作階段補充：使用者已要求開始開發；第一版採隔離的單機 Compose／SQLite／原生 JS 工作區，詳見專案 `docs/IMPLEMENTATION.md` 與 `docs/DEPLOY.zh-TW.md`。下列 AWS 多服務設計仍是正式部署的目標，尚未落地；本機開發不代表通過 Lab 關卡。

## Context

動機見 [proposal.md](proposal.md)。本機為 2026-12-04 新建立的規格目錄，沒有可沿用的應用程式或部署腳本；未與遠端儲存庫同步。本次不建立雲端資源、不操作瀏覽器，也未取得實際 Lab 的服務限制、額度與機型資料。

原提案包括 React 靜態前端、負載平衡、多可用區後端、GPU worker、佇列及關聯式資料庫。使用者已明確改為圖片與 AWS CPU；課程對原架構的評分要求仍需在實作階段的第一個關卡確認。

## Goals / Non-Goals

**Goals:** 先證明 CPU 推論與 Lab 權限可行，再用可重入部署流程交付網站；操作集中在單一 CLI，不讓組員日常逐頁修改 AWS Console。

**Non-Goals:** 本期不做影片、模型訓練、公開註冊、多模型、多圖批次、付費網域或訂閱服務。MVP 不承諾高可用或即時生成，也不把規劃文件當作已部署成果。

## Decisions

### 1. 以三個關卡限制投入

1. **課程與帳戶盤點**：取得課程允許服務、現有角色、區域、可用 CPU 機型、剩餘額度與 ALB/RDS/多可用區是否必評，保存不含秘密的證據。
2. **CPU 實測**：在允許且預算足夠的最小候選機型執行 GEN-01；模型、解析度、步數先以小範圍測試選定，再鎖版。SD-Turbo 是待驗證候選，不是已確認可行方案。
3. **部署小樣本**：驗證暫時憑證、角色傳遞、CloudFormation、必要服務與真實生成通路；通過才建完整 UI。

關卡失敗就保留證據、停止後續階段並修訂本 change，不能靜默增加預算或換外部推論。這些是明確的實作前驗證工作，不是假定已知的 Lab 能力。

### 2. 候選雲端拓撲：靜態前端與單一 CPU 工作者

```mermaid
flowchart LR
  U[使用者] --> C[CloudFront HTTPS]
  C --> S[私人 S3 靜態檔案]
  C --> A[API Gateway HTTP API]
  A --> L[Lambda API]
  L --> D[DynamoDB 任務與帳戶]
  L --> Q[SQS 與 DLQ]
  Q --> W[單一 EC2 CPU worker]
  W --> D
  W --> I[私人 S3 圖片]
  L --> I
```

| 元件 | 選擇與理由 | 被比較方案與代價 |
|---|---|---|
| 前端 | React/Vite 靜態建置，S3 + CloudFront 的預設 HTTPS 網址 | SSR 常駐服務增加維運；此產品不需 SEO 伺服器渲染 |
| 控制 API | Python Lambda + HTTP API，僅做認證、任務與儲存授權 | EC2 上共置 API 較少服務，但推論可拖慢 API，HTTPS 與停機恢復更難隔離 |
| 任務與帳戶 | DynamoDB 條件寫入／交易，無常駐 DB 維護 | RDS 適合既有 SQL 要求，但多出 DB 啟停、網路與固定資源成本 |
| 排程 | SQS + DLQ，EC2 工作者長輪詢，一次推論一張 | 直接同步 HTTP 推論容易超時，純記憶體佇列無法恢復 |
| 模型 | Python CPU 套件鎖版，測試 PyTorch CPU 與相容時的 OpenVINO | 不因「可裝套件」就推定效能；GPU 與外部 API 不在可選範圍 |
| 基礎設施 | CloudFormation 及薄層 Python CLI | Terraform 另需狀態管理；手動 Console 難以重現；若 Lab 禁用 CloudFormation 則先修訂方案 |

此拓撲須經關卡確認，不能宣稱每個 Learner Lab 都支援。若課程強制 ALB/RDS/ASG/多可用區，先提交不同成本與驗收範圍的修訂，不把該成本藏入 MVP。

### 3. 網路、角色與部署產物

- CloudFront 使用 S3 REST origin 與 OAC，bucket 不公開。`/api/*` 導向 HTTP API、停用快取並轉送必要 cookie/header；SPA fallback 只處理前端路徑，不把 API 404 變成 HTML。
- 瀏覽器使用同站 `/api`，避免廣泛 CORS。私人原圖採經授權簽發的 S3 短效下載網址，不經公開靜態快取。
- CPU 工作者建議置於具外連的公用子網、禁止入站，以 SSM 管理，前提是 Lab 允許相應角色／權限。此方案免 NAT Gateway，但公用 IPv4、EBS 等仍可能計費；不自動開放 SSH 作替代。
- 以可設定的既有角色 ARN 部署，不假定 `LabRole` 或 PassRole 可用；無法使用時預檢停止，不嘗試越權建立管理員角色。
- 版本化前端壓縮檔、Lambda zip、worker wheel/依賴鎖檔及模型資訊放在專案 S3 artifact 路徑。預設不依賴 ECR、Docker Hub 付費功能或永久 GitHub AWS 秘密；CI 僅建置與驗證，部署使用操作者的短效 Lab 憑證。
- 模型權重保留在 EBS 快取並校驗 hash；固定模型 revision、套件版本與 CPU 架構。首次下載與冷啟動時間另列，不藏在暖機數字內。模型授權與下載需求在關卡中確認。

### 4. 任務與資料一致性

候選資料包括 User、Session、Job、IdempotencyRecord、Share、Quota、WorkerHeartbeat；每筆有環境識別。Job 保存 owner、prompt、seed、modelRevision、參數、attempt、leaseUntil、狀態與結果物件鍵。模型支援語言由測試結果決定，不增加付費翻譯 API。

API 用交易原子建立任務、使用者請求識別與配額，初始保留待派送標記；送 SQS 失敗由 worker 每次輪詢間及啟動時掃描待派送工作補送。接受前檢查 worker heartbeat（建議每 30 秒更新，90 秒視為過期）及配額。接受後若 worker 突然離線，原任務仍保留並顯示服務暫停，不能因下一次預檢而刪除。

worker 用條件寫入取得含 attempt 的租約，定期延長租約與 SQS visibility；結果路徑含 jobId/attempt。發布前驗證租約仍有效，以條件更新防止過期嘗試覆蓋結果；圖片與中繼資料持久化後才確認佇列訊息。工作者掃描過期租約、未派送與上傳殘留，終止任務時以交易釋放 active 配額。實際第三次失敗與 DLQ 項目皆對帳成 failed，不能只把訊息丟入 DLQ 而讓介面卡住。

worker 啟動時先完成修復與模型載入，再回報 ready。推論在可終止的子程序執行，超過 GEN-04 的 900 秒限制即結束該嘗試；冷啟動另有可設定的啟動期限與明確失敗輸出。佇列至少一次傳遞，因此保證一份可見結果，不宣稱計算恰好執行一次。

### 5. 帳戶、分享與儲存

示範帳戶以管理 CLI 建立，使用成熟密碼雜湊套件；不放預設共用密碼。採伺服器端可撤銷 Session，瀏覽器 HttpOnly、Secure、SameSite cookie，變更操作驗證 CSRF/Origin，登入限制依帳戶與來源設計。所有 owner 與 admin 判斷在 API 執行。

分享只儲存高熵 token 的雜湊與 expiresAt/revokedAt；每次解析都驗證狀態後簽發最多五分鐘的網址。到期判斷即時執行，不能依賴非即時的資料庫 TTL 刪除。S3 lifecycle 與 worker 清理配合七天圖片保留，衍生縮圖與中繼資料一起清理；未完成上傳與失效嘗試亦有清理規則。日誌保留預設七天，不記錄密碼、cookie、token、完整下載網址或使用者提示。

### 6. 前端技能與呈現方向

使用本機已安裝的技能，不另下載不明技能：

| 技能 | 本案用途 | 使用時機 |
|---|---|---|
| `ui-ux-pro-max` | 等待回饋、表單錯誤、觸控尺寸、鍵盤可及性、縮圖與版面穩定 | 已用於需求；實作時先做針對性搜尋及設計系統 |
| `frontend-design` | 圖片工作區的資訊層級、字體、配色與一致用語 | 已用於方向；實作前建立小型 token 表並評審 |
| `webapp-testing` | 後續流程與視覺驗證候選 | 尚未使用；瀏覽器操作須先有使用者明確授權 |

已查得的 UX 指引包括 Submit Feedback、Loading States、Contextual Live Badge Updates，適用於長時間非同步生成。首頁採工作區而非行銷落地頁，讓成品預覽成為視覺重點；桌面輸入／預覽並列，手機依操作順序堆疊，圖庫縮圖分頁。字體優先系統可用繁體中文字體，動畫僅回應操作；不為裝飾加入大型動畫套件、付費字體或分析服務。完整色票與字體 token 留待實作前設計，不把技能推薦模板視為必須照抄。

### 7. 單一操作入口與維運證據

下列是未實作的命令契約，不代表目前可以執行：`python -m deploy_cli <command>`。

| command | 目的與必備輸出 |
|---|---|
| `preflight` | 唯讀帳戶、權限與設定檢查；未知／拒絕逐項說明 |
| `plan` | 變更資源、預估費用、保留政策與風險 |
| `deploy` | 可重入部署、release manifest、URL 與 readiness |
| `status` | API、worker、模型、排隊、失敗數及憑證狀態 |
| `smoke-test` | 測試帳戶提交真實生成、下載驗證、清除測試資料；明示會消耗少量額度 |
| `stop` | 暫停接單、等待或釋放任務、停止 CPU、列出保留費用 |
| `resume` | 驗證新憑證、啟動、恢復任務、重新檢查健康狀態 |
| `rollback` | 選擇上一個相容 release，驗證恢復且保留資料 |
| `destroy` | 先預覽環境清單；明確選擇刪資料後才刪除，回報殘留 |

首次人工輸入目標：AWS profile、region、可用角色設定、機型及預算設定、示範管理帳戶初始化；環境名稱與資源命名自動產生。固定機型及每人配額只減少用量，不構成 AWS 帳單硬上限；預算證據不足則不允許正式部署。

## Risks / Trade-offs

- CPU 延遲與記憶體不足 → 先跑真實基準；降低可接受的解析度／步數須保留品質評估，不以更高費用掩蓋問題。
- 多個託管服務可能遭 Lab 限制 → 先驗證最小通路；不支援時修訂設計，不在後期臨時混用不同方案。
- 單一 worker 沒有高可用 → 接受課堂 MVP 的停機，保留可恢復任務；與原 PDF 的多可用區驗收分開。
- Lab 停止不等於所有費用歸零 → 每次 stop 列出 EBS、S3、IPv4 與其他保留項目；展示結束按清理指南操作。
- 公開網址仍可能被濫用 → 使用封閉示範帳戶、登入限速、嚴格佇列與日配額；不必加購 WAF 才能達成 MVP。
- 小樣本只能證明基本可行 → 十次測試記錄完整分布，不能聲稱代表正式生產的長期 p95。

## Migration Plan

此為新專案，沒有舊資料遷移。依序完成三個關卡、部署測試環境、驗證兩帳戶隔離與真實生成、故障／重啟演練、第二位組員依文件重現，再準備課堂示範。每版存 release manifest，資料模型先採向前相容增量變更；回滾時切回上一版產物並驗證，不覆寫舊圖或刪表。清理預設保留資料，刪資料另行明確確認。

## References

- [HTTP API 官方說明](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api.html)
- [CloudFront 對 S3 私人來源的存取控制](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html)
- [SQS visibility timeout 與重複傳遞](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html)
- [CloudFormation 操作範例](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/service_code_examples.html)
- [SD-Turbo 模型卡：候選與授權待驗證](https://huggingface.co/stabilityai/sd-turbo)
- [Optimum Intel OpenVINO 推論文件](https://huggingface.co/docs/optimum-intel/openvino/inference)

官方產品文件支持候選技術行為，不能證明本班 Learner Lab 的允許清單；本案尚無 AWS 部署或 CPU 性能測試結果。
