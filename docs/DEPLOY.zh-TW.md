# 開發版部署指南

> 架構已修正回原提案。正式 AWS 使用 **RDS MySQL、ALB／EC2 ASG、SQS／DLQ、私人 staging／published S3**，請依 [AWS-DEPLOY.zh-TW.md](AWS-DEPLOY.zh-TW.md) 操作。本頁只保留單機開發／診斷，不能作為正式課程部署的完成依據。

更新：2026-12-08。此頁為單一主機 CPU 開發版的歷史操作指南。正式 AWS 已另新增 RDS／ALB／EC2 ASG／SQS／S3／CloudFront 程式與模板，但仍未在 AWS 實測。兩種執行方式都不使用 GPU 或外部生成 API。

## 模型

採用 [`stabilityai/sd-turbo`](https://huggingface.co/stabilityai/sd-turbo)，固定 revision `b261bac6fd2cf515557d5d0707481eafa0485ec2`。預設 512×512、1 step、guidance_scale=0，PyTorch float32、明確指定 CPU；不會自動切換 GPU。模型卡支持少步數生成，CPU 實際延遲與記憶體必須實測，不能沿用 GPU 展示速度。

模型首次啟動會下載權重至持久化快取，不呼叫雲端生成 API。先閱讀模型卡與授權、確認課程用途及下載權限；商用資格不得由本文件推定。建議英文提示；生成文字與人臉有局限。不要使用 tiny 測試模型代替正式結果。

## 本機最快啟動方式

需要 Docker Engine／Docker Desktop **Linux containers** 和 Compose v2。Windows 先自行啟動 Docker Desktop，等引擎就緒。專案目錄執行：

```powershell
python deploy_cli.py preflight
python deploy_cli.py deploy
docker compose exec api python -m app.admin alice
python deploy_cli.py status
```

新增帳戶會互動詢問至少 12 字元密碼。第二位組員同樣新增不同帳戶。`status` 回傳 `workerReady: true` 才能生成；首次下載需時間，使用 `python deploy_cli.py logs` 排查。開啟 http://localhost:8000 。本版只綁定 localhost，不可直接把 8000 改成公開端口。

Docker image build 會下載 CPU PyTorch 與模型依賴，需網路與足夠磁碟；開發機先規劃至少約 15 GB 可用空間並觀察實際用量。建議以 8 GB RAM 起測，這是起測建議，不是已驗證能通過的最低規格。CPU 與磁碟資源仍須依 Lab 限制調整。

## 不使用 Docker 的程式開發

使用 Python 3.13，在此專案建立獨立虛擬環境：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\python -m pip install -r requirements-model.txt
.venv\Scripts\python -m app.admin alice
```

兩個終端分別執行，並保持相同專案工作目錄：

```powershell
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
.venv\Scripts\python -m app.worker
```

網頁採輕量原生 HTML/CSS/JS，無 Node 建置步驟；FastAPI 同站提供網站與 API。SQLite 持久化佇列、帳戶、Session 與配額；只有一個 worker，使用檔案鎖避免同時載入兩份模型。推論程序常駐重用模型，900 秒超時會終止；重啟恢復 interrupted 任務最多三次，明確模型錯誤直接顯示 failed。

## AWS Academy Learner Lab 開發部署

先開始 Lab，確認區域、剩餘額度、允許的 x86 CPU 機型與既有 instance profile。此版不需建立 IAM 使用者、永久 access key 或新增角色。若課程強制 ALB/RDS/多可用區，這個開發版不算完成該架構驗收。

1. 準備 Lab 允許的 **Ubuntu 24.04 amd64** AMI、同一 VPC 的公用 subnet、可使用 SSM 的既有 EC2 instance profile。Subnet 必須能經 Internet Gateway 對外下載；不需要 NAT Gateway，不開任何入站端口。
2. 可手動建立單台 EC2，或用 `infra/ec2.yaml` 建立 CloudFormation stack。參數全由實際帳戶提供，沒有假定機型或角色名稱。模板設定 40 GB gp3，加密且刪除主機時保留磁碟；此容量仍會消耗課程額度。
3. 等待 SSM 顯示主機 Online，連入主機。模板 user-data 會安裝 Docker／Compose；檢查 `sudo docker compose version`，初始化失敗查看 `/var/log/cloud-init-output.log`。若無 SSM 權限，停止並確認 Lab 設定，不擅自開 SSH。
4. 上傳本專案原始碼到 EC2。可在本機用 `git archive --format=zip --output=source.zip HEAD` 打包已提交版本，再透過課程允許的私人 S3 bucket 上傳／下載，完成後刪除傳輸檔；勿包含 `.env`、憑證、data 或模型。遠端 repo 可用後也可正常 clone，勿把 token 寫進 shell history。
5. 在 EC2 的專案目錄執行 `sudo python3 deploy_cli.py deploy`，再執行 `sudo docker compose exec api python -m app.admin alice`。查詢 `sudo python3 deploy_cli.py status`；CPU 尚未就緒時不能開始展示。
6. 本機安裝 AWS CLI 與 Session Manager plugin，使用 Lab **暫時憑證**；透過 SSM 將遠端 8000 轉送到本機 8000，再開 http://localhost:8000 。這是受控開發展示方式，不是公開網站 URL。

CloudFormation 建立範例（**會建立計費資源**，替換參數並先檢查 Lab 額度）：

```text
aws cloudformation deploy --stack-name group21-cpu-dev --template-file infra/ec2.yaml --parameter-overrides VpcId=<vpc-id> SubnetId=<subnet-id> ImageId=<ubuntu-amd64-ami> InstanceType=<lab-approved-type> InstanceProfile=<existing-profile-name> --region <lab-region>
```

SSM port forwarding（PowerShell，可將 parameters JSON 存為 `ssm-ports.json`）：

```json
{"portNumber":["8000"],"localPortNumber":["8000"]}
```

```text
aws ssm start-session --target <instance-id> --document-name AWS-StartPortForwardingSession --parameters file://ssm-ports.json --region <lab-region>
```

組員要直接操作時也必須有課程允許的 AWS/SSM 存取權；GitHub 組織成員資格不會自動提供 AWS 權限。公開 HTTPS 網站下一階段才接原設計的 CloudFront/API，不能用本開發版的 HTTP cookie 設定直接公開。

## 每日啟停與資料

- 停止：`python deploy_cli.py stop`，再停止 **EC2 instance**。只停容器仍會收 EC2 運算費。
- 恢復：先開始新 Lab、更新本機暫時憑證、啟動原 EC2，重新建立 SSM tunnel；必要時執行 `python deploy_cli.py resume`，檢查 status。Docker volumes 保留 DB／圖片與模型快取。
- 任務：每人一個未完成、全站五個未完成，每人 UTC 每日十個新任務。圖片保留七天；任務記錄留存作為去重與配額依據。
- 分享：24 小時到期，撤銷立即停止新請求；已下載檔案無法收回。SSM 下分享連結只有能連到同一服務的人可用。
- 備份：先停止容器，備份 `studio-data` volume；切勿直接複製正在寫入的 SQLite。這版尚未提供自動回滾／備份工具。
- 清理：`python deploy_cli.py destroy` 先預覽，`--confirm` 刪除容器與網路但保留 volumes；加 `--delete-data` 才刪資料和模型，無法復原。另刪 CloudFormation stack／EC2 後檢查保留 EBS、S3 及 IPv4 費用。模板明確保留 EBS，不會假稱清除 stack 就零費用。

## 真實模型驗收

在 AWS 同一可用 CPU 機型、相同 Python 環境中安裝 `psutil`，停止正式 worker 後執行：

```text
python -m pip install psutil
python benchmark.py
```

輸出 `reports/benchmark/report.json` 與十張真實測試圖片，記錄首次載入、十次暖機生成、進程峰值 RSS、模型版本。十筆 p95 用最大值，門檻 600 秒／80% 主機記憶體；目標 300 秒。報告不等同正式生產容量評估；依測試結果決定是否繼續部署，不自動升級付費機型。

Docker 部署可在 EC2 專案目錄執行以下等價流程，沿用已建置的 CPU 套件與模型快取：

```bash
sudo docker compose stop worker
mkdir -p reports
sudo docker compose run --rm -v "$PWD/reports:/app/reports" worker python benchmark.py
sudo docker compose up -d worker
```

測試期間不接受新生成工作；基準失敗時先檢查報告，不應標記部署驗收通過。

## 本次驗證與缺口

- 本機 API 自動測試通過；涵蓋登入、越權、去重、配額、分享撤銷、離線、CSRF、重啟恢復與舊嘗試防覆蓋。
- JS 語法與 Compose 設定通過；未操作使用者瀏覽器，尚無視覺與 Lighthouse 測試。
- 本機已安裝模型依賴並成功匯入 `AutoPipelineForText2Image`，確認 PyTorch 為 `2.15.0+cpu`。尚未下載完整權重或生成圖片；套件匯入不代表推論驗收。
- Docker Engine 未啟動，因此 Linux 映像建置與容器內實際生成尚未驗證。
- 未連入 AWS，CloudFormation、SSM、預算與效能均待 Lab 驗證；沒有建立雲端資源。
- GitHub connector 對目標 repo 回傳 404，分支與提交目前只有本機。修復權限後須先 fetch 比較歷史，不可直接 force push。

## 本機會員與社群預覽

以 PowerShell 在專案目錄啟動開發版。已有虛擬環境時可直接使用下列指令。

```powershell
$env:PREVIEW_MAIL='1'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

開啟 http://localhost:8011，選 **Sign in → Create account**，填信箱並按 **Send verification code**。用文字編輯器開啟 `data/preview-mail/` 最新的 .eml，或雙擊用郵件程式讀取，輸入六位碼、帳號及至少十二字元的密碼。此模式只供本機單人預覽，請保持綁定 loopback。要寄送真信或開啟 Google，依 AWS 指南的「會員服務」提供環境變數後重啟 API。

生成結果預設私人。My images → Publish 可加說明並公開；Community 中的作者名稱可開啟該作者的公開創作歷程。Unpublish 會移除貼文、讚與留言；24 小時分享連結需另按 Revoke links。作品沿用建立日起七天的保留期限。AWS 已核發的圖片下載網址最長五分鐘後失效。
