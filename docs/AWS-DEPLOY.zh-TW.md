# 原提案架構：AWS 部署與維運

> 本組 Learner Lab 改用 [API Gateway 版部署與啟停手冊](LAB-HTTP-API.zh-TW.md)。下文適用於有 CloudFront 權限，且 `http_api`、`private_only` 均為 `false` 的環境。

本指南取代以 SQLite／單機 EC2 當正式架構的做法。正式路徑保留 CloudFront／S3、私有 ALB、EC2 backend ASG、RDS MySQL、SQS／DLQ、CPU worker、staging／published S3、ECR 及 CloudWatch。模型仍為 SD-Turbo，CPU float32，預設 512×512、1 步，可選 384×512 或 512×384，以及 1 至 4 步採樣。

第一次在空白 Learner Lab 建立環境時，先看 [Folio 從零部署手冊](AWS-FROM-ZERO.zh-TW.md)。已經有 VPC 和 Lab profile 時，可以從下面的速查開始。

## 第一次部署速查

一組展示環境只需要一位有 Lab 權限的組員從本機執行發布，其他組員用同一個 `Website` 網址及各自的網站帳號測試。以下各部分由同一個 CloudFormation stack 管理。

| 部分 | 部署到哪裡 | 如何驗收 |
| --- | --- | --- |
| 網頁前端 | `web/` 上傳至前端 S3 的 `releases/<版本>/`，由 CloudFront 提供 HTTPS | 開啟 stack Outputs 的 `Website`，確認首頁、繁中切換及 Studio |
| API 後端 | API 容器映像推至 ECR，由 ALB 後方的 EC2 Auto Scaling Group 執行 | 開啟 `Website/api/health`（把 Website 換成實際網址），確認 `api` 為 `ok` |
| 帳號與資料庫 | API 首次啟動會在私有 RDS MySQL 建表，存放帳號、任務、貼文與互動 | 以兩個帳號登入，發布一張作品，以另一帳號留言 |
| 任務與 CPU 模型 | SQS 排隊，另一個 EC2 群組執行 worker 映像，首次啟動下載 SD-Turbo；失敗訊息可進 DLQ | 等 `workerReady` 為 `true`，再從 Studio 提交英文提示，等到結果可下載 |
| 生成圖片 | Worker 寫入 staging S3，後端將成功結果複製到 published S3 | 驗證私人圖庫可下載，主動發布後才會出現在社群。published 儲存桶也用來存私人圖庫的完成品 |
| 會員登入 | 帳密註冊預設啟用。Google 登入可在 SSM Parameter Store 設定 | 建立帳號、登出再登入，設定 Google 後再驗收連結登入 |

### A. 在 AWS Academy 準備環境

啟動 Learner Lab，核對剩餘額度、VPC 與兩個受支援的 AZ，以及建立 CloudFront VPC Origin 和其服務連結角色的權限。

### B. 在自己的 Windows 電腦發布

將 Lab 提供的三個短效欄位 `aws_access_key_id`、`aws_secret_access_key`、`aws_session_token` 放入本機 `%USERPROFILE%\.aws\credentials` 的 `[learner-lab]` 段落，保留其他 profile。憑證到期時更新同一段即可。[AWS 憑證檔與 named profile 說明](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)

啟動 Docker Desktop 的 Linux engine，在本機 PowerShell 執行以下指令。已安裝相依套件時可略過安裝。

```powershell
Set-Location -LiteralPath 'C:\Users\林孟緯\Desktop\vtuber\projects\ai-image-platform'
if (!(Test-Path .venv\Scripts\python.exe)) { py -3.13 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
if (!(Test-Path lab.json)) { Copy-Item lab.example.json lab.json }
```

先填完 `lab.json` 的實際值，並在下節清單中核對課程權限與預算。以下指令逐行執行，**預檢成功後才執行 deploy**。首次發布可用範例 release `folio-private-v1`，日後發布新版請換成該版 Git 提交或唯一標籤。

```powershell
& $python aws_deploy.py preflight --config lab.json
& $python aws_deploy.py deploy --config lab.json --release folio-private-v1
```

### C. 驗收私有連線

1. 核對 CloudFront VPC Origin 已部署，EC2 負載平衡器為 Internal，並確認後端 targets 已 healthy。
2. 在本機執行 `& $python aws_deploy.py status --config lab.json`。從輸出的 `Website` 進入網站；若模型仍在冷啟動，查看 CloudWatch 的 worker 日誌，待就緒後重跑 status。
3. 依上表測一張真實生成圖片。下課前等執行中的任務完成，再執行 `& $python aws_deploy.py stop --config lab.json`。下次使用時先更新 Lab 憑證，再執行 `resume` 與 `status`。停止後仍可能有 ALB 與儲存費；RDS 暫停滿七天會自動啟動。[AWS RDS 暫停說明](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_StopInstance.html)

## 1. 一次準備

使用 Python 3.13、啟動 Docker Linux engine，安裝 `pip install -r requirements.txt`。Docker build 需要足夠磁碟與網路，部署會下載 CPU PyTorch 套件；EC2 worker 首次啟動會下載模型。**尚未在本次環境建置 Linux images 或部署 AWS。**

將 `lab.example.json` 複製為忽略 Git 的 `lab.json`，填入實際 Lab 資料：

- 帳號、region、Lab 暫時憑證所在 AWS profile、剩餘額度、預計時數與完整每小時費用估算。包含 ALB、兩個 backend、worker、RDS、EBS、S3、ECR、日誌、傳輸與既有 egress。範例數字全部為零，不能直接宣稱免費。
- VPC 與兩組私有 subnet（ALB 與 EC2 共用 app 子網，RDS 使用 DB 子網），每組兩個 AZ，且同 VPC。App subnet 需已可存取 SSM／ECR／S3／SQS／套件來源及 Hugging Face；僅有 S3 endpoint 不足以下載模型。若沒有 egress，先核對課程允許且有預算的網路配置，不自動建立 NAT。
- Lab 允許的 x86 CPU 機型、Ubuntu 24.04 amd64＋SSM AMI、可用 RDS MySQL engine version／class、既有 EC2 instance profile 名稱。
- VPC 附加 IGW。ALB 與 worker 使用私有 app 子網。北維吉尼亞避開 `use1-az3`。由工具自動查出 CloudFront origin-facing IPv4 prefix list，其安全群組規則配額權重為 55。另有一條 worker 的入口規則。
- 既有 profile 必須允許 SSM、讀 SecureString、ECR pull、CloudWatch logs，並讓 backend 存取 SQS／S3、worker 存取 SQS／staging。部署端另需 CloudFormation／EC2／ASG／ALB／RDS／CloudFront／ECR／S3／SSM／PassRole 等實際權限。工具不會新建 IAM user 或 role。

先核對課程允許清單與 CPU benchmark 後，才把 `lab_eligibility_confirmed` 改為 true。這個人工確認不是工具自動證明。每次 Lab 重啟更新本機短效 credentials，不放入 JSON、Git 或 GitHub Secrets。

## 2. 預檢與發布

```text
python aws_deploy.py preflight --config lab.json
python aws_deploy.py deploy --config lab.json --release <唯一Git版本>
python aws_deploy.py status --config lab.json
```

`preflight` 為唯讀：核對 account、budget、subnet/AZ、CPU 架構、AMI、RDS engine/class、IGW、私有路由、CloudFront IPv4 prefix list 與既有 profile，並驗證 template。唯讀檢查不代表 Create／PassRole／網路出口都成功；未知或拒絕要修正，不能當作通過。

`deploy` **會建立消耗 Lab 額度的資源**：先本地建置 images；第一次建立 foundation stack（暫不啟動 compute），準備 SSM SecureString、ECR images 與版本化前端，再更新 stack 啟動 compute。沒有授權或預算時不要執行此步。首次失敗可能保留 foundation，應檢查 stack events 與費用，不盲目重建另一套。

發佈後 `Website` 是對外 HTTPS 網址。`PrivateAlbDns` 與 `VpcOriginId` 用於內部診斷。舊設定中的 `OriginDomain`、`CertificateArn`、`PublicSubnets` 可移除，CLI 亦會忽略它們。既有公開 ALB stack 更新時，CloudFormation 會替換 ALB，請安排展示以外的時間操作。

`status` 會讀取 CloudFront 的 `/api/health`。`workerReady=false`、網路失敗或 stack 尚未就緒會回非零狀態；**stack CREATE_COMPLETE 不等於應用完成驗收**。部署最後會自動等待 API 與 CPU worker 就緒，最多 40 分鐘。首次模型下載與冷載入可能很久，請查 CloudWatch worker log。不要用假圖通過驗收。

## 會員服務

在網站選 **Sign in → Create account**，填帳號、使用者名稱、密碼及確認密碼，註冊成功後自動登入。帳號是登入識別，使用者名稱是社群顯示的暱稱，可至 **Profile** 修改。

若要啟用 Google 登入，請建立 Web application 類型的 OAuth Client。將 CloudFront 的 HTTPS 來源登記至 **Authorized JavaScript origins**，例如 `https://dxxxxx.cloudfront.net`。後端需能透過 HTTPS 取得 Google 驗證用的公開金鑰。[Google 登入設定](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid)

在部署區域的 SSM Parameter Store 建立 `<SecretPrefix>/member-auth`，選 Standard SecureString，內容使用 `{"GOOGLE_CLIENT_ID":"你的用戶端 ID"}`。API 啟動時讀取此值。既有後端逐台執行 `sudo python3 /opt/studio/bootstrap.py` 以更新容器。Google 首次登入會建立會員。要沿用原帳號與圖庫，先用帳密登入，再從 **Profile** 連結 Google。

## 3. 建立帳戶與驗收

三人可直接在網站各自註冊。若要預先建立示範帳號，透過 SSM 連到一台 backend EC2，在遠端執行下列指令。

```text
sudo docker exec -it studio python -m app.admin alice
```

依提示輸入密碼。示範帳戶存在 RDS，所有後端都可讀取。

開啟 Outputs 的 `Website`，登入後提交一張圖，確認真實 CPU 推論、SQS 狀態、staging／published 物件、私人圖庫與短效下載。再使用另一帳戶驗證越權被拒絕。

從 CloudFront 網站的 **My images → Share link → Copy link** 複製連結，請組員在未登入的裝置開啟。網址應為網站網域加上 `/share/…`。請勿轉傳開圖後網址列中的 S3 短效網址，也不要把完整連結寫進驗收紀錄。後端保留作者專用撤銷 API，網站已移除撤銷按鈕。

連結最長有效 24 小時。每次開啟都需要 CloudFront、私有 ALB、後端、RDS 和 S3 正常運作。Lab 停機不會暫停倒數。若網站首頁正常但分享失敗，先查同一網域的 `/api/health`，再確認 ALB 健康目標、圖片保存期限及後端讀取 S3 的權限。單純查看既有分享不需要生成 worker 上線。

依原提案做剩餘驗收：停止一台 backend 的存活測試、併發流量與 ASG 測試、重複投遞與 worker 中斷、十張 CPU 性能報告、每張成本。模板預設 backend Desired=2／Min=2／Max=2，保留跨 AZ 最小容量且限制費用；要觀察向上擴容時，明確把 BackendMax 調高（最多 4）並重估成本。省額度設 BackendCount=1 時，不得宣稱符合跨 AZ 存活驗收。目前尚未完成這些實驗。

RDS MultiAZ 預設 false，可在課程額度足夠時設 true。原圖的 DB Multi-AZ 與 backend 多 AZ 是不同的驗收，不能混稱已滿足。

## 4. 停止、恢復、回滾

```text
python aws_deploy.py stop --config lab.json
python aws_deploy.py resume --config lab.json
python aws_deploy.py rollback --config lab.json
```

- stop 將兩組 ASG 的 Min／Max／Desired 設為零並要求停止 RDS。這會中斷執行中任務；恢復後由 lease 到期對帳重排，不保證完全不重算。ALB、EBS／快照、S3、ECR、CloudWatch、既有網路仍可能計費；RDS 停止最多七天後可自動啟動。
- resume 等待 RDS available，再恢復 backend／worker ASG。ASG 停止時是終止主機，模型 EBS 快取不保留；新 worker 會重新下載。這點與單機 Compose stop 的語意不同。
- rollback 使用本機 `.deployment/<stack>.json` 記錄的上一版，亦可明確提供 `--release`。回切 images／靜態路徑並 invalidation；不回退或刪除 DB schema。上一版產物須仍存在。這是部署版本切換工具，還未做真 AWS 故障回滾演練。

目前 SSM 登入與新帳號建立為一次性操作；之後部署、更新、啟停與狀態從同一 CLI 完成。程式不控制使用者桌面／瀏覽器。

## 5. 清理

```text
python aws_deploy.py destroy --config lab.json
python aws_deploy.py destroy --config lab.json --confirm
```

第一次只預覽；第二次送出 stack 刪除，仍須等待完成並檢查事件。S3 buckets／ECR repositories 保留，RDS 留 snapshot，SSM secrets 也保留，不會把「刪 stack」當作零費用。手動建立的 NAT、IPv4 與 VPC 也在 stack 清理範圍之外。確認資料備份及需要保留的成果後，再按 Outputs 與 stack resources 清查這些殘留；沒有本專案標識的資源不得刪除。

## 6. 本機與 CI 驗證

私有 ALB 版的回歸測試涵蓋 listener 分流、VPC Origin、worker callback、私有子網預檢及既有帳號與生成流程。可執行 `python -m pytest -q` 重跑。SQS／S3 測試用假服務驗證 outbox、租約、過期／舊結果與 copy 失敗，不代表真 AWS 整合完成。SQL adapter 的保留字與參數繫結另有測試，仍不能取代真正 MySQL 執行。雲端模式若漏填 DB_HOST 會拒絕啟動，不會退回 SQLite。

`python infra/build_template.py` 後執行 `cfn-lint infra/stack.json`：已通過。CI 加入 MySQL 8.4 service 來跑真 MySQL 測試；尚未推送，因此 CI 尚未執行。若本機要驗證 MySQL，可提供獨立測試密碼，以 `docker compose -f compose.mysql.yaml up -d` 啟動，再設定 TEST_MYSQL_HOST／TEST_MYSQL_USER／TEST_MYSQL_PASSWORD 後執行 pytest。勿指向正式資料庫。

目前私有 ALB 架構仍待 Learner Lab 驗收，請使用從零手冊的實際出圖流程。
