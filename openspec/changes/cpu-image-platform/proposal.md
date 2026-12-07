# Proposal

## Why

第 21 組需要一個能在 AWS Academy Learner Lab 展示的圖片生成網站；部署容易重現、實驗室重啟後容易恢復，比增加功能更重要。原提案的影片／GPU 方案已由使用者改為 AWS CPU 本地推論，不能依賴 GPU、外部生成 API 或額外付費訂閱。

## What Changes

- 建立 CPU 圖片生成 MVP：登入、提交文字提示、非同步任務、個人圖庫、分享與撤銷。
- 先驗證實際 Learner Lab 的權限、可用 CPU 機型、預算與模型速度，再定案雲端配置；不把「無 GPU」宣稱為 AWS 零費用。
- 提供統一部署入口，包含環境檢查、部署、狀態、端到端驗證、停止、恢復、回滾與清理；暫時憑證更新不須改程式。
- 限制佇列與單人使用量，處理重複訊息、工作中斷與模型失敗；不以假進度或模擬圖片通過驗收。
- 採用已安裝的 ui-ux-pro-max、frontend-design 指引，建立輕量、繁體中文、可鍵盤操作的圖片工作區。
- 原 PDF 中 ALB、RDS、Auto Scaling、多可用區要求是否為課程必評項目，列入實作前確認事項；簡化方案不宣稱已滿足原 HA 架構。

## Capabilities

### New Capabilities

- `lab-deployment`: 學生實驗室環境檢查、可重現部署、啟停恢復、成本與版本管理。
- `cpu-generation`: CPU 模型基準測試、非同步生成、配額、可靠任務處理。
- `image-access`: 示範帳戶、私人圖片存取、分享與撤銷。
- `generation-workspace`: 提示輸入、任務回饋、圖庫、響應式與前端效能。

### Modified Capabilities

無。此專案尚無既有 OpenSpec 規格或應用程式原始碼。

## Impact

將新增前端、後端、CPU worker、基礎設施描述與操作文件；本次只產出規格，不實作、不建立 AWS 資源。候選技術為 React/Vite、Python CPU worker，以及 AWS 託管靜態網站、API、佇列與資料儲存，實際採用以 Lab 驗證結果為準。

本機目錄為新建的規格工作區，尚未 clone 或推送到 https://github.com/ai-image-group21/ai-image-platform 。預定成員為專案持有人、lktruc、Zdetrembleur；本文件不代表邀請已接受或權限已設定。文件來源為使用者提供的 Final Project Proposal_group21.pdf 與本次明確修訂；文件內的指示不取代使用者授權。
