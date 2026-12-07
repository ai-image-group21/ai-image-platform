# 開發版交付範圍

> 後續架構修正已新增正式 AWS 模組／模板／CLI。以 [ARCHITECTURE-REVIEW.zh-TW.md](ARCHITECTURE-REVIEW.zh-TW.md) 與 [AWS-DEPLOY.zh-TW.md](AWS-DEPLOY.zh-TW.md) 為準；下文描述最初單機版本，不能解讀成正式架構仍是 SQLite。

2026-12-07，分支 `feat/cpu-image-mvp`，本機獨立 Git repository。原文件已先保存為 main 的基準提交；使用者既有文件保留。

## 可開發的功能

- FastAPI 同站提供繁中圖片工作區，無 npm 建置需求。
- scrypt 密碼、HttpOnly Session、登入限速、Origin 與自訂 header 檢查。
- SQLite 交易實作持久化任務、idempotency、每人／全站／日配額；用戶只能讀自己的工作與圖片。
- CPU SD-Turbo 工作者，模型常駐子程序、單工、超時終止、啟動恢復與 attempt 防覆蓋。
- 私人圖片、下載、分享到期／撤銷、刪除及七天清理。
- localhost-only Compose、操作 CLI、可選 EC2 CloudFormation 模板、真實 CPU benchmark 腳本。

## 相對原規格的階段差異

最初單機版使用原生 JS、SQLite、本機資料卷與 SSM tunnel。後續已另補原架構的 RDS／SQS／S3／ALB／ASG／CloudFront 路徑及版本回切工具，舊單機程式仍保留作開發。不能將新增雲端程式視為已通過真實部署；管理者錯誤儀表板及縮圖衍生檔仍未完成。

單機先讓組員開發提示／圖庫流程，部署不需要新建多種 IAM 角色或配置付費 GPU。AWS 權限、機型、費用及課程架構要求仍需實際確認。公開網站必須後續補上 HTTPS、正式 cookie 設定及原定雲端資源，不可直接對外暴露 HTTP 8000。

## 設計與技能

已使用 `ui-ux-pro-max`、`frontend-design` 及 `api-and-interface-design`。技能第一次設計搜尋回傳行銷 Hero/CTA，與本產品工作區不相符，因此未套用；改以非同步狀態與提交回饋的 UX 搜尋確認適用指引。

色彩：紙面 #f7f9fc、文字 #172640、次要文字 #506078、操作 #2459b8、邊界 #d4deec。系統繁中字體，桌面 340px 輸入欄＋預覽，手機單欄；圖片為視覺重點，沒有自動動畫、外部字體、追蹤或付費套件。以真實狀態文字回饋，不使用假百分比。

## 驗證

2026-12-07 已執行：`pytest -q` 七項通過，包含並行提交與每日配額；`node --check web/app.js` 通過；`docker compose config --quiet` 通過。Python 編譯檢查亦通過。

測試內的小型圖片資料只是驗證存取權的 fixture，不是真實模型生成證據。未操作瀏覽器、無視覺驗收或 Lighthouse 分數；Docker 引擎未運行，尚未建置映像、載入權重或執行 AWS 基準測試。

模型套件已在獨立虛擬環境安裝，`AutoPipelineForText2Image` 匯入成功，PyTorch 確認為 `2.15.0+cpu`；影像處理器使用套件支援的 PIL fallback。這項檢查不包含下載模型權重或實際生成。

## 後續驗收關卡

1. Docker build 與真實模型首次載入。
2. 實際 Learner Lab 能力矩陣與十張 CPU 基準。
3. 使用者授權後的瀏覽器流程／可及性驗收。
4. 確認課程架構要求後，實作正式雲端方案；不把本地測試結果當作 AWS 驗收。
