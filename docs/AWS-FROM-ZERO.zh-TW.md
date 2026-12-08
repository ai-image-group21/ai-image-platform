# Folio 從零部署到 AWS Academy Learner Lab

以課程的 Learner Lab 和畫面上的美國北維吉尼亞 `us-east-1` 為起點。一組展示環境只要發布一次，組員用各自的網站帳號登入同一個網址。前端走 CloudFront／S3，後端走 CloudFront VPC Origin／私有 ALB／EC2，資料庫用 RDS MySQL，圖片透過 SQS 交給另一台 EC2 的 CPU worker 執行 SD-Turbo。

## 1. 在 Learner Lab 核對權限與額度

1. 回課程的 Learner Lab 頁按 **Start Lab**，等 Lab 就緒後開 AWS 主控台。右上角核對帳號 ID 和 `us-east-1`。
2. 在課程頁確認剩餘額度和本班的服務限制。需要核對 VPC、公用 IPv4／NAT、EC2、EC2 Auto Scaling、ALB、RDS MySQL、CloudFormation、CloudFront、S3、ECR、SQS、SSM Parameter Store、Session Manager 與 CloudWatch Logs。特別確認既有 EC2 instance profile 能否交給 CloudFormation 使用（`iam:PassRole`），以及能否建立 Auto Scaling 或 ALB 首次使用所需的 service-linked roles。主控台找得到服務，代表可以開頁面，建立資源的權限仍要依本班 Lab 規則確認。[AWS Academy Learner Lab 指南](https://d1.awsstatic.com/AWS%20Academy%20Learner%20Lab%20Educator%20Guide.pdf) · [Auto Scaling 服務連結角色](https://docs.aws.amazon.com/autoscaling/ec2/userguide/autoscaling-service-linked-role.html)
3. 在課程服務清單核對 CloudFront VPC Origins 的建立、更新、刪除權限。首次使用時 CloudFront 可能需要建立 `AWSServiceRoleForCloudFrontVPCOrigin`。若 Lab 拒絕，取 CloudFormation 第一個失敗事件給助教核對。[AWS 服務連結角色](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-service-linked-roles.html)
4. 在 **EC2 → Instances → Launch instances → Advanced details → IAM instance profile** 查看課程提供的選項，記下允許的 profile 名稱，然後離開建立頁。若下拉選單沒有可用項目，請助教提供。`lab.json` 的 `InstanceProfile` 填的是 profile 名稱。確認該 profile 可用 SSM、讀專案的 SecureString、從 ECR 拉映像並寫 CloudWatch，且允許應用程式所需的 SQS 和 S3 操作。[EC2 instance profile 說明](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/attach-iam-role.html)
5. 以課程額度估算實際要開幾小時。計入兩台 API EC2、一台 CPU worker、RDS、ALB、EBS、備份、NAT、公用 IPv4、S3、ECR、日誌和傳輸。課程若給現成且合規的私有子網出口，可直接重用。GPU 用量為零，其他資源仍會扣 Lab 額度。[AWS Pricing Calculator](https://calculator.aws/) · [VPC 和 NAT 費用](https://aws.amazon.com/vpc/pricing/)

## 2. 確認 CloudFront 可用區與連線方式

對外只分享 stack 的 `Website`，例如 `https://dxxxxx.cloudfront.net`。CloudFront 使用預設 HTTPS 憑證，再由 VPC Origin 走私網 HTTP 80 到 internal ALB，轉送至 API 的 8000 埠。CPU worker 直接使用 ALB 內部 DNS 的 HTTP 8080 回報 `/internal/*`。這個版本不需要申請網域、建立 DNS 記錄或填 ACM ARN。若課程要求源站也使用 TLS，請在展示時明確標註這項差異。

在 VPC 主控台核對兩個 app 子網的 **Availability Zone ID**。北維吉尼亞請避開 `use1-az3`。VPC 要附加 Internet Gateway，並啟用 DNS resolution。ALB 使用的兩個私有 app 子網各需 /27 或更大的 CIDR、至少八個可用 IPv4，另為 worker、API 與 CloudFront 管理的 ENI 預留位址。下表的 /24 適合用於這個示例。[AWS VPC Origins 前置條件](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html)

## 3. 在 VPC 主控台建立網路

有課程提供的合適 VPC 時，可直接記錄app 與 DB 的四個私有子網 ID 並逐一核對路由。從空白建立時，以下用 `10.42.0.0/16` 示範，先確認課程允許這段位址。AZ A/B 指你實際選的兩個可用區。

| 子網用途 | AZ A 的 IPv4 CIDR | AZ B 的 IPv4 CIDR | IPv4 預設路由 |
| --- | --- | --- | --- |
| NAT 出口公用 | `10.42.0.0/24` | `10.42.1.0/24` | `0.0.0.0/0` → Internet Gateway |
| 私有 ALB、API 與 worker | `10.42.10.0/24` | `10.42.11.0/24` | `0.0.0.0/0` → 可用的 NAT Gateway |
| RDS 私有 | `10.42.20.0/24` | `10.42.21.0/24` | VPC 本地路由即可 |

1. 搜尋 **VPC → Your VPCs → Create VPC**，選 **VPC and more**。前綴用 `group21`，IPv4 CIDR 填表中的 VPC 網段，選 **2 個 AZ、2 個 public subnets、2 個 private subnets**。展開自訂 subnet CIDR，填前兩列四個網段。開啟 **Enable DNS hostnames** 和 **Enable DNS resolution**。確認預覽包含 Internet Gateway 和公用路由表。
2. 若從零建立且課程允許 NAT，展示版可在精靈選 **一個 AZ 的 zonal NAT Gateway**，供兩個 app 子網共用。建立前先核對預算。共用一個 NAT 會讓兩個 AZ 的對外連線依賴這個 NAT 所在的 AZ；若評分要求 AZ 故障時兩區仍各有對外路徑，按課程要求規劃 NAT 後重算。精靈建立後，在 **Route tables → Subnet associations** 確認兩個 app 子網的預設路由都指到可用的 NAT。若課程不允許 NAT，也沒有等效對外出口，先請助教提供可用網路，因為 worker 需要下載模型，EC2 啟動時也需要取得 Ubuntu 套件與 ECR 映像。[VPC 建立範例](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-example-private-subnets-nat.html)
3. 到 **Subnets → Create subnet**，選剛建的 VPC，新增 `group21-db-a`、`group21-db-b`。選同樣兩個 AZ，填表中最後一列的兩段 CIDR。到 **Route tables → Create route table** 建立 `group21-db-isolated` 並選同一 VPC，保留 VPC 的 `local` 路由。在 **Subnet associations → Edit subnet associations** 只勾這兩個 DB 子網。[建立子網](https://docs.aws.amazon.com/vpc/latest/userguide/create-subnets.html) · [RDS 的 VPC 與 DB 子網要求](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_VPC.WorkingWithRDSInstanceinaVPC.html)
4. 從主控台抄下 `vpc-…` 和兩對私有 `subnet-…`。同一對的兩個子網必須位於不同 AZ，全部屬於同一個 VPC。app 與 DB 子網保持停用自動分配公用 IPv4。ALB、RDS、EC2 群組與各服務使用的安全群組會在第 6 步由 CloudFormation 建立。

## 4. 在 Windows 放入 Lab 憑證並挑選規格

1. 在課程頁開啟 **AWS Details**，查找短效 CLI 憑證。用文字編輯器開啟 `%USERPROFILE%\.aws\credentials`，在 `[learner-lab]` 段落填入下列三欄。已有其他 profile 時保留原段落，每次 Lab 換發憑證時更新這一段。[AWS CLI 憑證檔格式](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)

```ini
[learner-lab]
aws_access_key_id = <Lab 提供的值>
aws_secret_access_key = <Lab 提供的值>
aws_session_token = <Lab 提供的值>
```

2. 此節的唯讀查詢使用 AWS CLI v2。安裝後開新的 PowerShell，核對 `Account` 與主控台右上角一致。部署工具則透過 Python 讀同一個 profile。[AWS CLI v2 安裝方式](https://docs.aws.amazon.com/cli/latest/userguide/install-cliv2.html)

```powershell
aws sts get-caller-identity --profile learner-lab --region us-east-1 --query Account --output text
```

3. 在 **EC2 → Launch instances** 的 AMI 清單找 Canonical 的 **Ubuntu Server 24.04 LTS、64-bit (x86)**，從詳情記下 `ami-…`，並確認該 AMI 含 SSM Agent。用課程允許、在該區可用的 x86 CPU 機型填 `BackendType` 和 `WorkerType`。Worker 可先從至少 8 GiB RAM 的候選機型評估，以實測決定，並留意 CPU credit 與冷啟動時間。[Canonical 尋找 Ubuntu AMI 的說明](https://ubuntu.com/aws/docs/aws-how-to/instances/find-ubuntu-images/)
4. 在 **RDS → Databases → Create database** 查看 **Standard create／MySQL**，確認課程接受的 MySQL 8.4 完整引擎版本和 DB instance class。記錄即離開建立頁。若用 CLI 查版本，填查詢輸出中的版本號。再把你選的 class 和完整版本帶入 `describe-orderable-db-instance-options` 確認有結果。[RDS 可用規格查詢](https://docs.aws.amazon.com/cli/latest/reference/rds/describe-orderable-db-instance-options.html)

```powershell
aws rds describe-db-engine-versions --engine mysql --profile learner-lab --region us-east-1 --query "DBEngineVersions[?starts_with(EngineVersion, '8.4.')].EngineVersion" --output table
```

## 5. 在專案目錄填寫 lab.json 並預檢

安裝 Python 3.13 並啟動 Docker Desktop 的 Linux engine，然後在本機 PowerShell 切到 `projects/ai-image-platform`。用 `docker info --format '{{.OSType}}'` 確認輸出 `linux`。

```powershell
if (!(Test-Path .venv\Scripts\python.exe)) { py -3.13 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements.txt
if (!(Test-Path lab.json)) { Copy-Item lab.example.json lab.json }
notepad.exe lab.json
```

| 欄位 | 要填的值 |
| --- | --- |
| `profile`、`region`、`account`、`stack` | `learner-lab`、`us-east-1`、控制台顯示的 12 位帳號 ID（JSON 字串）、例如 `group21-images` |
| `budget.remaining`、`hourly_estimate`、`hours` | 實際剩餘美元額度、整組資源的每小時美元估算和預計運行時數，填數字 |
| `VpcId`、`AppSubnets`、`DatabaseSubnets` | 第 3 步抄下的 ID。每對子網在同一字串以逗號隔開，逗號前後不加空格 |
| `ImageId`、`InstanceProfile` | 第 4 步的 Ubuntu x86 AMI ID 和第 1 步核對的 EC2 instance profile 名稱 |
| `BackendType`、`WorkerType`、`DatabaseClass`、`MySQLEngineVersion` | 第 4 步核對的可用型號和 MySQL 版本 |
| `SecretPrefix`、`DbUser` | 初次部署可保留 `/group21/images` 和 `studioadmin`。同帳號若要建不同環境，給各環境獨立的 stack 名稱與 SecretPrefix |
| `BackendCount`、`BackendMax`、`MultiAZ` | 可沿用字串 `"2"`、`"2"`、`"false"`。兩台 API 和 RDS Multi-AZ 是不同設定，若評分要求 RDS Multi-AZ，要在預算允許時改為 `"true"` |

專案有 [CPU benchmark](../benchmark.py)。第一次可在本機做一次 CPU 容器測試，會下載權重並依序產出十張測試圖。它讀取的是 Docker 所在機器的效能，AWS 機型的延遲和記憶體仍以 Lab 實測為準。Docker Desktop 需要分配足夠 RAM 和空間給 Linux engine。

```powershell
docker build --platform linux/amd64 --target worker -t folio-benchmark .
New-Item -ItemType Directory -Force reports | Out-Null
$reportsPath = (Resolve-Path reports).Path
docker run --rm --mount "type=bind,source=$reportsPath,target=/app/reports" --volume folio-benchmark-models:/models folio-benchmark python benchmark.py
```

報告在 `reports/benchmark/report.json`。核對課程限制、額度、可用 CPU 和 benchmark 後，將 `lab_eligibility_confirmed` 設為 `true`。預檢會查帳號、私有子網/AZ、IGW、CloudFront prefix list 和機型規格；建立權限、子網出口與 AWS 實測仍要在後續確認。

```powershell
& $python aws_deploy.py preflight --config lab.json
```

## 6. 發布私有 ALB 與 CloudFront

預檢通過後在同一個 PowerShell 執行。首次可用下列 release 標籤，更新程式時改用新版本。

```powershell
& $python aws_deploy.py deploy --config lab.json --release folio-private-v1
```

部署工具先在本機建置兩種 CPU 容器映像，再建立基礎 stack，發布映像及前端，最後啟動 EC2 群組。在 AWS 主控台搜尋 **CloudFormation → Stacks → group21-images → Events** 可查看進度；到 **Outputs** 可取得下列資源名稱及網址。

| 部分 | 由部署工具建立的位置 | 可以在哪裡確認 |
| --- | --- | --- |
| 前端 `web/` | 私有 S3 的 `releases/<版本>/`，CloudFront 對外提供 HTTPS | `Website` 開首頁，`FrontendBucket` 在 S3 可查檔案 |
| FastAPI 後端 | `ApiRepository` 的 ECR 映像，由 `ApiGroup` 的 EC2 執行，ALB 轉送 | EC2 → Target Groups → Targets 確認 healthy |
| RDS MySQL | 私有 DB 子網，API 第一次啟動會建表 | RDS 查 `DatabaseId`，狀態達到 Available |
| CPU 生成 | `WorkerRepository` 的 ECR 映像，由 `WorkerGroup` 的 EC2 執行，從 SQS 拉工作 | CloudWatch Logs 找 stack 的 `Logs` 資源及 `worker-…` log stream |
| 圖片和佇列 | `StagingBucket`、`PublishedBucket`、`QueueUrl`、`DlqUrl` | 送一個生成任務，確認 SQS 處理完畢且完成品可下載 |

發布完成後從 Outputs 開啟 `Website`。到 CloudFront → VPC origins 核對 `VpcOriginId` 顯示 Deployed。到 EC2 → Load Balancers 確認 Scheme 是 Internal，Target Groups 的後端為 healthy。`PrivateAlbDns` 僅供 VPC 內診斷。

## 7. 建帳號、驗收與下課停機

1. 執行 `& $python aws_deploy.py status --config lab.json`。開 `Website` 後查看 `/api/health`，先等 `api` 為 `ok`，再等 `workerReady` 為 `true`。部署會每 30 秒檢查一次就緒狀態，最多等 40 分鐘。若最後回傳錯誤碼 2，先查 VPC Origin、target health 和 worker 日誌，首次下載權重可能仍在跑。
2. 尚未接會員服務時，到 **CloudFormation → Resources** 找 `ApiGroup` 的一台 backend EC2，再從 EC2 的 **Connect → Session Manager** 連線。在遠端執行下面的建帳指令，輸入至少 12 字元的密碼。每位組員各用一個測試帳號。正式 Google 與寄信設定可在網站就緒後接上。[開始 SSM Session Manager 連線](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html) · [會員服務設定](AWS-DEPLOY.zh-TW.md#會員服務)

```bash
sudo docker exec -it studio python -m app.admin teammate1
```

3. 用 CloudFront 的 `Website` 登入，在 Studio 用英文提示提交一張 1:1、1 step 的圖。驗收順序是完成生成、下載私人作品、手動發布、第二個帳號留言、下架後檢查訪客看不到。課程若要求效能報告，再按驗收文件測 CPU 延遲、多 AZ、併發和失敗恢復。[部署驗收清單](部署驗收清單.zh-TW.md)
4. 教學展示完成後，等執行中的任務結束，再在本機執行 `& $python aws_deploy.py stop --config lab.json`。下次登入 Lab 更新憑證，使用 `resume` 和 `status`。`stop` 只縮掉 EC2 並要求停 RDS，ALB、NAT、IPv4、儲存及備份仍可能消耗額度。專案結束時依正式指南檢查 stack 保留的資料，另依課程規定清點手動建的 VPC、NAT 與公用 IPv4。［End Lab］和專案 CLI 各有自己的操作範圍。[停止、恢復與清理](AWS-DEPLOY.zh-TW.md#4-停止恢復回滾)

## 第一次部署卡關時

| 畫面或錯誤 | 先查什麼 |
| --- | --- |
| `ExpiredToken` 或帳號驗證不符 | 回 Learner Lab 更新三欄憑證，確認使用 `learner-lab` 和正確的帳號 |
| `AccessDenied`、`iam:PassRole` 或 service-linked role 錯誤 | 打開 CloudFormation Events 看最早失敗的資源與被拒絕的 AWS 動作，請助教核對該權限 |
| VPC origin 建立失敗 | 查區域與 AZ ID、IGW、剩餘 IPv4、CloudFront managed prefix list 的安全群組配額，以及建立服務連結角色的權限 |
| 首頁能開，API 回 502／503／504 | 查 VPC origin 狀態、ALB 的 CloudFront 入口規則、listener 及 target health。若 API 主機未就緒，以 SSM 查 `/var/log/cloud-init-output.log` |
| `api=ok`，`workerReady=false` | 查 worker 的 CloudWatch stream，確認能連到 Hugging Face、可拉映像、模型記憶體足夠，且 worker 可連到內部 ALB 的 8080 埠 |
| 首次發布出錯 | 先讀 Events 並確認已建成的資源和費用；修好同一環境後重跑，程式檔有變更時才換 release。若 stack 在 `ROLLBACK_COMPLETE`，先核對保留資源及後續刪除程序 |

本手冊已依專案部署工具與模板核對。你們的帳號權限、額度和 AWS CPU 出圖還需要實際驗收。
