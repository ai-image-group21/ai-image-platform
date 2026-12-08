# Proposal

## Why

第 21 組需要一個能在 AWS Academy Learner Lab 展示的圖片生成網站；部署容易重現、實驗室重啟後容易恢復，比增加功能更重要。原提案的影片／GPU 方案已由使用者改為 AWS CPU 本地推論，不能依賴 GPU、外部生成 API 或額外付費訂閱。

## What Changes

- 建立 CPU 圖片生成 MVP：登入、提交文字提示、非同步任務、個人圖庫、分享與撤銷。
- 先驗證實際 Learner Lab 的權限、可用 CPU 機型、預算與模型速度，再定案雲端配置；不把「無 GPU」宣稱為 AWS 零費用。
- 提供統一部署入口，包含環境檢查、部署、狀態、端到端驗證、停止、恢復、回滾與清理；暫時憑證更新不須改程式。
- 限制佇列與單人使用量，處理重複訊息、工作中斷與模型失敗；不以假進度或模擬圖片通過驗收。
- 採用已安裝的 ui-ux-pro-max、frontend-design 指引，建立輕量、英文與繁體中文雙語、可鍵盤操作的圖片工作區。
- 依使用者確認保留原 PDF 的 ALB、RDS MySQL、EC2 Auto Scaling、跨 AZ 後端、SQS／DLQ 與 staging／published S3 分工；只把影片與 GPU 改為圖片與 CPU。省額度模式的 HA 差異須明列。

## Capabilities

### New Capabilities

- `lab-deployment`: 學生實驗室環境檢查、可重現部署、啟停恢復、成本與版本管理。
- `cpu-generation`: CPU 模型基準測試、非同步生成、配額、可靠任務處理。
- `image-access`: 示範帳戶、私人圖片存取、分享與撤銷。
- `generation-workspace`: 提示輸入、任務回饋、圖庫、響應式與前端效能。

### Modified Capabilities

無已歸檔能力；目前仍在同一 change 實作及修訂。

## Impact

已有前端、後端、CPU worker、MySQL adapter、雲端協定與部署模板；尚未建立 AWS 資源。正式部署為 CloudFront/S3＋ALB/EC2 ASG＋RDS MySQL＋SQS/DLQ＋CPU worker＋私人 S3。原生 JS 前端暫保留，SQLite 僅供本地開發。完整驗收仍以真 Lab 結果為準。

本機目錄為新建的規格工作區，尚未 clone 或推送到 https://github.com/ai-image-group21/ai-image-platform 。預定成員為專案持有人、lktruc、Zdetrembleur；本文件不代表邀請已接受或權限已設定。文件來源為使用者提供的 Final Project Proposal_group21.pdf 與本次明確修訂；文件內的指示不取代使用者授權。
