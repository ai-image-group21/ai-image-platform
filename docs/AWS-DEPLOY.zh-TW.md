# 原提案架構：AWS 部署與維運

本指南取代以 SQLite／單機 EC2 當正式架構的做法。正式路徑保留 CloudFront／S3、HTTPS ALB、EC2 backend ASG、RDS MySQL、SQS／DLQ、CPU worker、staging／published S3、ECR 及 CloudWatch。模型仍為 SD-Turbo，CPU float32，預設 512×512、1 step，可選 384×512 或 512×384 與兩步採樣；實際速度尚未通過 Lab 實測。

## 1. 一次準備

使用 Python 3.13、啟動 Docker Linux engine，安裝 `pip install -r requirements.txt`。Docker build 需要足夠磁碟與網路，部署會下載 CPU PyTorch 套件；EC2 worker 首次啟動會下載模型。**尚未在本次環境建置 Linux images 或部署 AWS。**

將 `lab.example.json` 複製為忽略 Git 的 `lab.json`，填入實際 Lab 資料：

- 帳號、region、Lab 暫時憑證所在 AWS profile、剩餘額度、預計時數與完整每小時費用估算。包含 ALB、兩個 backend、worker、RDS、EBS、S3、ECR、日誌、傳輸與既有 egress。範例數字全部為零，不能直接宣稱免費。
- VPC 與三組 subnet：ALB 公用、app 私有、DB 私有，每組兩個 AZ，且同 VPC。App subnet 需已可存取 SSM／ECR／S3／SQS／套件來源及 Hugging Face；僅有 S3 endpoint 不足以下載模型。若沒有 egress，先核對課程允許且有預算的網路配置，不自動建立 NAT。
- Lab 允許的 x86 CPU 機型、Ubuntu 24.04 amd64＋SSM AMI、可用 RDS MySQL engine version／class、既有 EC2 instance profile 名稱。
- **既有／課程／可合法控制的免費子網域及同 region 已核發 ACM 憑證**，用於 ALB。CloudFront 使用免費預設 HTTPS 網址；ALB 預設網域不能由你直接申請自有 ACM 憑證。沒有 DNS／憑證時屬實際前置缺口，不購買網域、不自動開 HTTP。
- 既有 profile 必須允許 SSM、讀 SecureString、ECR pull、CloudWatch logs，並讓 backend 存取 SQS／S3、worker 存取 SQS／staging。部署端另需 CloudFormation／EC2／ASG／ALB／RDS／CloudFront／ECR／S3／SSM／PassRole 等實際權限。工具不會新建 IAM user 或 role。

先核對課程允許清單與 CPU benchmark 後，才把 `lab_eligibility_confirmed` 改為 true。這個人工確認不是工具自動證明。每次 Lab 重啟更新本機短效 credentials，不放入 JSON、Git 或 GitHub Secrets。

## 2. 預檢與發布

```text
python aws_deploy.py preflight --config lab.json
python aws_deploy.py deploy --config lab.json --release <唯一Git版本>
python aws_deploy.py status --config lab.json
```

`preflight` 為唯讀：核對 account、budget、subnet/AZ、CPU 架構、AMI、RDS engine/class、ACM 網域及既有 profile，並驗證 template。唯讀檢查不代表 Create／PassRole／網路出口都成功；未知或拒絕要修正，不能當作通過。

`deploy` **會建立消耗 Lab 額度的資源**：先本地建置 images；第一次建立 foundation stack（暫不啟動 compute），準備 SSM SecureString、ECR images 與版本化前端，再更新 stack 啟動 compute。沒有授權或預算時不要執行此步。首次失敗可能保留 foundation，應檢查 stack events 與費用，不盲目重建另一套。

第一次部署輸出 `OriginDomain -> AlbDns` 後，在你的 DNS 提供者建立該 CNAME。工具不控制 DNS、也不操作瀏覽器。DNS 未完成時容器／worker 可能尚未可用；完成 CNAME 後等候 DNS 生效，再查 status。必要時用相同 release 重跑。相同來源摘要可重用 ECR image；修改程式後必須用新 release，避免不可覆寫 tag 衝突。

`status` 會讀取 CloudFront 的 `/api/health`。`workerReady=false`、網路失敗或 stack 尚未就緒會回非零狀態；**stack CREATE_COMPLETE 不等於應用完成驗收**。首次模型下載與冷載入可能很久，請查 CloudWatch worker log。不要用假圖通過驗收。

## 會員服務

在第一次部署前，可於部署設定的 region 建立名為 `<SecretPrefix>/member-auth` 的 SSM Standard SecureString。值是一個 JSON 物件，欄位均為字串。只有 API 容器讀取這組設定。既有 backend 若更新設定，逐台執行 `sudo python3 /opt/studio/bootstrap.py` 套用到容器。更新程式本身請發布新 release。請勿把密碼寫入 Git、user-data 或命令列。

| 功能 | 設定 | 驗收 |
| --- | --- | --- |
| Google 登入／連結 | `GOOGLE_CLIENT_ID` 填 Web application OAuth client ID。在該用戶端的 Authorized JavaScript origins 登錄網站的完整 HTTPS origin。本機測試另加實際開啟的 origin，例如 `http://localhost:8011`。 | 從 Sign in 使用 Google，再開 Profile 確認已連結。相同信箱的既有會員需先登入再連結。 |
| 信箱註冊 | 填 `MAIL_FROM`、`SMTP_HOST`、`SMTP_PORT`（預設 587），以及供應商要求的 `SMTP_USER`、`SMTP_PASSWORD`。使用支援 STARTTLS 的既有教學或校方郵件服務，backend 子網需可連至 SMTP。 | 從 Sign in → Create account 寄信，以六位碼完成註冊。有效十分鐘，每個信箱一分鐘可寄一次。 |
| 示範帳戶 | 可用下節的管理指令預建。 | 不必開通郵件供應商即可登入。 |

若選擇 Amazon SES，須先驗證寄件身分；sandbox 模式亦限制收件身分。實際權限、額度與寄信費用依課程帳戶及供應商決定。[SES 寄信條件](https://docs.aws.amazon.com/ses/latest/APIReference/API_SendEmail.html) · [Google 身分驗證](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)

## 3. 建立帳戶與驗收

用 SSM 連到一台 backend EC2，在遠端執行：

```text
sudo docker exec -it studio python -m app.admin alice
```

為每位組員建立自己的示範帳戶，密碼互動輸入、不放命令列。帳戶存在 RDS，因此其他 backend 同樣可登入。Worker 主機沒有 DB 密碼，不能在 worker 建帳戶。

開啟 Outputs 的 `Website`，登入後提交一張圖；確認真實 CPU 推論、SQS 狀態、staging／published 物件、私人圖庫、短效下載與分享撤銷。再使用另一帳戶驗證越權被拒絕。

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

第一次只預覽；第二次送出 stack 刪除，仍須等待完成並檢查事件。S3 buckets／ECR repositories 保留，RDS 留 snapshot，SSM secrets 也保留，不會把「刪 stack」當作零費用。確認資料備份及需要保留的成果後，再按 Outputs 與 stack resources 清查這些殘留；沒有本專案標識的資源不得刪除。

## 6. 本機與 CI 驗證

`python -m pytest -q`：目前 14 項通過，1 項真 MySQL 測試因無服務而略過。SQS／S3 測試用假服務驗證 outbox、租約、過期／舊結果與 copy 失敗，不代表真 AWS 整合完成。SQL adapter 的保留字與參數繫結另有測試，仍不能取代真正 MySQL 執行。雲端模式若漏填 DB_HOST 會拒絕啟動，不會退回 SQLite。

`python infra/build_template.py` 後執行 `cfn-lint infra/stack.json`：已通過。CI 加入 MySQL 8.4 service 來跑真 MySQL 測試；尚未推送，因此 CI 尚未執行。若本機要驗證 MySQL，可提供獨立測試密碼，以 `docker compose -f compose.mysql.yaml up -d` 啟動，再設定 TEST_MYSQL_HOST／TEST_MYSQL_USER／TEST_MYSQL_PASSWORD 後執行 pytest。勿指向正式資料庫。

目前沒有改動任何真 AWS 資源；Docker Engine 未啟動，故 images、MySQL、模型真實生成仍未驗證。已完成的是程式與部署流程修正，以及本地可執行的靜態／協定檢查。
