# 第 21 組 CPU 圖片生成平台

目前是 **OpenSpec 規劃階段**，日期 2026-12-04。尚未實作程式、進行 AWS 測試或部署，也尚未將本機內容同步到目標 GitHub repo。

最重要的方向：AWS Academy Learner Lab 上執行 CPU 圖片模型；部署快速可重現、啟停恢復方便、操作結果可驗證。不使用 GPU、外部生成 API 或額外付費訂閱。AWS 資源仍會消耗課程額度，必須先核對預算。

## 文件入口

| 文件 | 內容 |
|---|---|
| [提案](openspec/changes/cpu-image-platform/proposal.md) | 專案範圍與四個能力邊界 |
| [部署需求](openspec/changes/cpu-image-platform/specs/lab-deployment/spec.md) | 預檢、部署、啟停、回滾、清理與費用 |
| [CPU 生成需求](openspec/changes/cpu-image-platform/specs/cpu-generation/spec.md) | 實測門檻、排隊、配額與故障恢復 |
| [圖片存取需求](openspec/changes/cpu-image-platform/specs/image-access/spec.md) | 帳戶隔離、圖庫、分享及保留期限 |
| [前端需求](openspec/changes/cpu-image-platform/specs/generation-workspace/spec.md) | 操作流程、等待回饋、手機與效能 |
| [架構與技能選擇](openspec/changes/cpu-image-platform/design.md) | 候選 AWS 架構、操作命令契約、可用前端技能 |
| [實作與驗收清單](openspec/changes/cpu-image-platform/tasks.md) | 按依賴排序、各項附驗證方式的工作清單 |

正式需求暫存於此待實作 change；`openspec/specs/` 尚無已交付的能力規格，實作完成後才依流程歸檔。

## 本機規格操作

在本目錄執行（Windows 使用 `openspec.cmd` 可避免 PowerShell 的 ps1 執行政策問題）：

```powershell
openspec.cmd status --change cpu-image-platform
openspec.cmd validate cpu-image-platform --strict
```

使用標準 `spec-driven` schema，本次以 CLI 完成需求文件，未註冊新的 `/spec` 指令或改寫全域技能。使用者可另行要求依規格實作；設計中的 `deploy_cli` 是未實作的未來操作介面。

目標儲存庫：https://github.com/ai-image-group21/ai-image-platform 。本機資料夾不是已驗證的遠端 clone；同步前須先檢查遠端內容與權限。預定協作者為專案持有人、lktruc 與 Zdetrembleur，本次沒有變更 GitHub 成員或權限。
