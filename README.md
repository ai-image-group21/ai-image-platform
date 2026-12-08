# 第 21 組 CPU 圖片生成平台

**架構修正：正式 AWS 部署已恢復原提案的 RDS MySQL＋ALB／EC2 ASG＋SQS／DLQ＋staging／published S3。DynamoDB 替代方案撤回。**

先看 [原提案核對](docs/ARCHITECTURE-REVIEW.zh-TW.md) 與 [正式 AWS 部署指南](docs/AWS-DEPLOY.zh-TW.md)。正式部署指令為 `python aws_deploy.py preflight --config lab.json` 與 `python aws_deploy.py deploy --config lab.json --release <唯一版本>`。尚未實際部署／驗證 AWS，禁止將模板通過視為網站已上線。

首頁的雙語標題可編輯 `web/app.js` 開頭的 `homeHeadlines`。Folio 首頁、Studio 與 Community 預設使用英文，可在頁首切換繁體中文。選擇 Sign in → Create account 以信箱驗證碼註冊；部署者設定 Google 後也可直接登入或在 Profile 連結。生成結果進入私人圖庫，作者可逐張加入社群、下架及分享。帳號服務設定見 [AWS 部署指南](docs/AWS-DEPLOY.zh-TW.md#會員服務)。

以下 Compose 與 SQLite 步驟只供本機開發，保留原資料與既有工作流程。

目前已有 **CPU 單機開發版程式碼**，更新日期 2026-12-07。本機分支 `feat/cpu-image-mvp`；尚未進行 AWS 部署或模型實測，尚未同步 GitHub。

先讀 [部署與模型指南](docs/DEPLOY.zh-TW.md) 及 [本版範圍與驗證](docs/IMPLEMENTATION.md)。程式包含 FastAPI、持久化 SQLite 任務、SD-Turbo CPU worker、雙語圖片工作區、Docker Compose 與可選 EC2 模板。

Docker 引擎啟動後，在此目錄執行：

```text
python deploy_cli.py preflight
python deploy_cli.py deploy
docker compose exec api python -m app.admin alice
python deploy_cli.py status
```

確認 workerReady 後開啟 http://localhost:8000 。本版為 localhost／SSM 私人開發服務，尚未提供公開 HTTPS 網址。測試命令：`.venv/Scripts/python -m pytest -q`。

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

使用標準 `spec-driven` schema，未註冊新的 `/spec` 指令或改寫全域技能。目前 `deploy_cli` 管理單機 Compose；原設計的雲端自動部署、回滾與完整驗收仍待實作，不應將兩者混為一談。

目標儲存庫：https://github.com/ai-image-group21/ai-image-platform 。本機資料夾不是已驗證的遠端 clone；同步前須先檢查遠端內容與權限。預定協作者為專案持有人、lktruc 與 Zdetrembleur，本次沒有變更 GitHub 成員或權限。
