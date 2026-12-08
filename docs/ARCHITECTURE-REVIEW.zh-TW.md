# 原提案核對與修正

來源：Final Project Proposal_group21.pdf，第 3 頁目標、第 4 頁架構圖、第 5 頁服務、第 6 頁安全群組、第 7 頁實驗。文件作為需求證據，不作為操作授權。

| 原提案 | 修正結果 | 狀態 |
|---|---|---|
| CloudFront＋私人 S3 | OAC、版本化靜態檔、API／分享不快取 | 模板 lint 通過，未部署 |
| 原提案 ALB HTTPS 443 | CloudFront 提供 HTTPS，VPC Origin 到 internal ALB 使用 HTTP。源站傳輸未加密 | 尚待 Lab 驗收 |
| EC2 backend ASG、兩 AZ | 預設兩台，backend／worker 各自 ASG | HA 與負載實驗未做 |
| GPU worker | 只改為 CPU SD-Turbo 圖片推論 | Lab 性能未驗證 |
| SQS＋DLQ | outbox、租約／續租、三次中斷重試、DLQ 對帳 | 假 AWS 測試通過 |
| staging／published S3 | worker 上傳 staging，backend 驗證發布 | 發布失敗與舊租約測試通過 |
| RDS MySQL | 新增 MySQL adapter，撤回 DynamoDB 選項 | 真 MySQL CI 測試已加入，尚未執行 |
| DB 只允許 backend | SG 3306 僅 Backend-SG；worker 使用 callback | 模板檢查，真網路測試待做 |
| IAM／CloudWatch／ECR | 既有 instance profile、CloudWatch logs、ECR immutable releases | Lab 權限與部署待驗證 |

除了影片→圖片、GPU→CPU之外，尚有明列差異：前端目前仍用原生 JS；RDS Multi-AZ 預設關閉但可開啟；模板使用既有 VPC／subnets／egress／IAM，而非自動建立額外收費網路元件。這些差異不得隱藏為「與原圖完全相同」。

SQLite、原單機 EC2 模板及 SSM localhost 展示方式只保留作開發／診斷。正式課程部署入口改為 `aws_deploy.py` 及 `infra/stack.json`。

沒有實際 AWS 存取、預算、Docker Engine、真 RDS／SQS／S3／CloudFront 與 CPU 生成結果，不能宣稱部署成功。下一步依部署指南逐項驗證。
