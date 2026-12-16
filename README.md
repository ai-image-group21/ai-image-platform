# Folio

Folio 是我們第 21 組做的文字生圖網站。在工作室輸入提示詞，就能用 SD-Turbo 生成圖片。作品會先存進私人圖庫，想公開時可以發到社群，或用限時連結分享。

[開啟展示網站](https://eua6ldu2be.execute-api.us-east-1.amazonaws.com/)（Learner Lab 運作時可用）

社群藝廊可以按發布時間或愛心數排序。登入後可以留言、追蹤創作者，也能在「已按讚」找到之前喜歡的作品。頁首可切換英文與繁體中文。

## 在本機跑起來

準備 Python 3.13 和 Docker Compose v2。Windows 請先打開 Docker Desktop，並使用 Linux containers。下載專案後，在專案目錄執行下列兩個指令。

```sh
python deploy_cli.py deploy
python deploy_cli.py status
```

第一次啟動會下載模型。看到 `workerReady: true` 後，開啟 [localhost:8000](http://localhost:8000/)，註冊帳號就能試做一張圖。

## AWS 展示環境

網站部署在 AWS Academy Learner Lab。API Gateway 提供 HTTPS，再經 VPC Link 和私有 ALB 把請求送到 EC2。送出生圖任務後，可以在網站上查進度。SQS 負責排隊，EC2 上的 CPU worker 負責生圖，RDS MySQL 和 S3 分別存放帳號與任務資料、生成圖片。

## 常用文件

- [本機安裝、模型與疑難排解](docs/DEPLOY.zh-TW.md#本機最快啟動方式)
- [Learner Lab 部署、啟停與驗收](docs/LAB-HTTP-API.zh-TW.md)
