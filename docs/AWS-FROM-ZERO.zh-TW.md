# Folio 從零部署到 AWS Academy Learner Lab

> 本組目前使用 [API Gateway 版](LAB-HTTP-API.zh-TW.md)。本頁的 CloudFront、OAC、VPC Origin 步驟只適用於有相應權限的帳號。沿用本頁網路建置步驟時，保留範例設定的 `http_api: true`。原 CloudFront 方案則需將 `http_api` 和 `private_only` 都設為 `false`。

以課程的 Learner Lab 和畫面上的美國北維吉尼亞 `us-east-1` 為起點。一組展示環境只要發布一次，組員用各自的網站帳號登入同一個網址。前端走 CloudFront／S3，後端走 CloudFront VPC Origin／私有 ALB／EC2，資料庫用 RDS MySQL，圖片透過 SQS 交給另一台 EC2 的 CPU worker 執行 SD-Turbo。

## 第一次使用 CLI，先確認能連線

使用專案內的 Python 工具即可，無須另外安裝 AWS CLI v2。這組指令適用於已完成本機測試、已有 `.venv` 和 `lab.json` 的電腦。全新下載的專案請先依第 5 節安裝 Python 套件，複製設定範例並填入自己的展示帳號 ID。

1. 進入課程的 Learner Lab，按 **Start Lab**，等 AWS 指示燈變綠。記錄剩餘時間、額度和課程允許的區域。從 AWS 主控台核對 12 位帳號與本機 `lab.json` 相同。
2. 回到 Lab 課程頁，開 **AWS Details → AWS CLI → Show**。依第 4 節步驟 1 在本機建立憑證檔，把課程提供的三行放進 `[learner-lab]` 區段。若複製的內容含 `[default]`，只改複製來的標題。不要動原有的其他設定。請勿將憑證貼進聊天、專案、終端機指令或截圖。
3. 在專案資料夾的 PowerShell 執行唯讀盤點。每次 Lab 換發憑證後都可重跑。

```powershell
.\.venv\Scripts\python.exe -X utf8 aws_deploy.py check-lab --config lab.json
```

看到「帳號核對成功」後，檢查 VPC、AZ、EC2 instance profile、MySQL 版本、CloudFront 與 CloudFormation。輸出「尚未建立專案堆疊」是第一次部署的正常狀態。VPC Origins 數量 0 表示尚無來源。若顯示 `AccessDenied`，記錄服務名稱和錯誤代碼，依課程限制釐清。這是查詢權限，無法據此保證可建立資源。帳號不符時先核對選用的 Lab，憑證到期時一起更新三個欄位。

4. 依第 1 至 3 節確認服務限制與費用，優先使用合規的既有網路。建立 NAT 前先估算整段保留期間的費用。第 4 節的 `aws` 查詢可改用這次盤點的結果與主控台選型。填完第 5 節的設定後才跑 `preflight`。發布、驗收、每天停機與恢復見第 6 節起。

## Group 21 先部署私有服務的操作方式

本機 `lab.json` 若設定 `private_only: true`，部署工具會略過 CloudFront、外部入口規則和前端儲存桶的讀取政策。私有 ALB 只允許 worker 經 8080 回報。前端檔案暫存於 S3 的 `releases/<release>/`。公開網址、Google 登入及對外分享等 CloudFront 接通後再驗收。

展示環境使用 `group21-images` 與 `group21-images-network` 兩個堆疊。網路模板為 `infra/network.json`，兩區共用一個 NAT，應用程式與資料庫分開使用私有子網。只在本專案專用網路設定 `manage_lab_network: true`。開啟後，`stop` 會縮減兩個運算群組、請求停止 RDS，並從專用網路移除 NAT 和其公用 IP。`resume` 會先重建 NAT，再啟動資料庫及運算群組。請等 CloudFormation 網路更新完成。ALB、儲存和備份仍可能扣款。刪除應用程式堆疊時，專用網路仍獨立存在。

從專案目錄的 PowerShell 依當下用途選一行執行。

```powershell
# 查詢兩個 API 目標與 worker EC2 狀態
.\.venv\Scripts\python.exe -X utf8 aws_deploy.py status
# 下課前，等出圖完成後停機
.\.venv\Scripts\python.exe -X utf8 aws_deploy.py stop
# 下次開始 Lab，更新憑證後重新啟動
.\.venv\Scripts\python.exe -X utf8 aws_deploy.py resume
```

透過 SSM 連到任一 API 主機，在該主機執行 `curl -fsS http://127.0.0.1:8000/api/health`。API 回覆 `ok`、`workerReady` 為 `true` 時，才代表模型已可接單。

**CloudFront 交接**　請先向課程管理員確認 VPC Origin、Distribution、OAC 及服務連結角色權限。若採原模板接手，核對權限後把 `private_only` 改為 `false`，以相同堆疊與原始碼版本重新部署。模板會設定 CloudFront 專用的 80 埠入口、OAC、S3 讀取政策、`/api/*` 和 `/share/*` 轉送、來源驗證標頭與 API 的 `PUBLIC_ORIGIN`。若已另行建立 Distribution，先整合既有資源和 API 來源設定，避免重複建立。請勿公開 S3 或把內部 ALB 改成對外入口。

## 三人先這樣分工

三人第一次各自按 **Start Lab → AWS**，看主控台右上角的 12 位帳號 ID、課程允許的服務與剩餘額度。若帳號 ID 不同，建議**選其中一個 Lab 放完整展示環境**，由該帳號的持有人擔任 A。優先選符合第 1 節權限與預算、且持有人能出席整合與展示的 Lab。VPC、私有 ALB、API、RDS、SQS 和 worker 都由 A 在同一帳號按本手冊部署。AWS Console 看得到的資源取決於登入的帳號與角色，三個 Learner Lab 帳號的額度各自核對。[AWS Academy Learner Lab 指南](https://d1.awsstatic.com/AWS%20Academy%20Learner%20Lab%20Educator%20Guide.pdf)

B、C 平常可直接在本機開發，在同一個 CloudFront 網站用各自的網站帳號驗收。自己的 Lab 留給課程要求或單項 AWS 實驗，例如 B 練習查看 RDS 與 CloudFormation，C 練習查 CloudWatch 與 SQS。需要查看展示環境的 AWS 狀態時，由 A 分享畫面，或使用課程已核發的存取權。AWS CLI 憑證、網站密碼和 SSM 密鑰各自保管。若老師要求每人提交 AWS 操作證據，各自在自己的 Lab 完成指定實驗，記錄帳號末四碼、操作時間和結果。

| 建議角色 | 開始時可以平行做 | 發布時負責 | 交付給組員 |
| --- | --- | --- | --- |
| A．網路與發布 | 確認權限與預算，依第 2、3 節選 AZ 和建立網路 | 維護本機 `lab.json`，負責展示環境的 `deploy`、`stop`、`resume` | 提供 Git 版本、`Website` 網址、環境狀態與額度紀錄 |
| B．後端與會員 | 準備同版本專案、檢查 RDS 規格和登入／社群測試案例 | 和 A 核對 RDS、API target health，按第 7 節建立網站測試帳號並驗證登入、私人作品、公開貼文 | 記錄三人自行註冊、登入及分享的驗收結果 |
| C．模型、前端與展示 | 跑第 5 節的本機 CPU benchmark，準備英文提示與固定 seed，檢查首頁兩種語言 | 和 A 看 worker 日誌與佇列，在 `Website` 送出一張真圖，確認可預覽和下載 | 記下本機 benchmark、AWS 出圖時間與測試條件，標明各自環境 |

**交接順序**　A 完成網路，B 提供 RDS 選項，C 回報 CPU 測試結果 → A 做預檢並發布 → A 把網址交給 B、C → 三人分別以作者、讀者、訪客身分測試 → A 確認任務完成後停機。組員可依熟悉程度交換角色。

### 每次開工、整合與收工的檢查清單

1. **開工前，三人對齊版本與目標。** 在組內記下今天要測的功能、Git commit 或 release、誰要用 AWS、預計幾點停機。只在本機開發或用已就緒的網站驗收時，B、C 可以省略 Start Lab。
2. **每位要用 AWS 的人確認自己開對 Lab。** 按 **Start Lab** 後看主控台帳號 ID、區域與課程頁剩餘時間和額度。操作展示環境時，A 確認該帳號、區域、stack 名稱和 `lab.json` 三項一致。用 CLI 時先執行第 4 節的 `aws sts get-caller-identity` 比對帳號，收到 `ExpiredToken` 就從當次 Lab 更新三個憑證欄位再查一次。[STS 身分查詢](https://docs.aws.amazon.com/cli/latest/reference/sts/get-caller-identity.html)
3. **A 開放驗收前先確認網站就緒。** 已部署並停機的環境走第 8 節 `resume`；首次部署或要更新版本時走第 5、6 節 `preflight` 和 `deploy`。A 用 `status` 取得 `Website`，確認同一個網址的 `/api/health` 顯示 `api=ok`、`workerReady=true`，再交給 B、C。若 stack 正在變更，先看 CloudFormation Events；若狀態未就緒，按文末對照表查問題。
4. **B、C 用同一網址分別驗收。** B 確認能登入、私圖只看得到自己的、公開後別的帳號能看見。C 用固定提示詞、比例、步數和 seed 送一張圖，確認可預覽、下載並記下耗時。兩人回報通過或失敗；有錯誤時記下發生時間、操作步驟和畫面訊息，讓 A 能對到日誌。
5. **收工前先結束工作，再收 Lab。** B、C 確認已送出的生成任務完成、驗收結果已記錄。A 依第 8 節執行 `stop`，確認 API 與 worker 群組的 Desired capacity 為 0，RDS 正在停止或已停止，再按 **End Lab**。有開個人 Lab 實驗的人也要清點當次建立的資源，再結束自己的 session。收工記下仍計費的資源和下次開機時間。留意 NAT Gateway 仍按可用時數計費，RDS 停止七天後會自動啟動。[NAT Gateway 費用](https://docs.aws.amazon.com/vpc/latest/userguide/nat-gateway-pricing.html) · [RDS 暫停](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_StopInstance.html)

組內每次留一行即可。如需回報個人 Lab，帳號可記末四碼，分享紀錄時移除憑證和密碼。

```text
日期／操作者｜Lab 帳號末四碼／區域／stack｜Git commit 或 release｜Website｜剩餘時間／額度｜B 驗收結果｜C 出圖時間｜停機狀態／待辦
```

## 看懂三個操作位置

| 本文寫法 | 實際要去哪裡 |
| --- | --- |
| **課程頁** | 老師發的 AWS Academy 課程連結；這裡可以啟動 Lab、看時間與額度、取得短效登入資料 |
| **AWS 主控台** | 從課程頁點 AWS 開啟的新分頁；上方搜尋框可找 VPC、CloudFormation、EC2 等服務 |
| **本機 PowerShell** | 自己 Windows 的終端機；複製標示 `powershell` 的指令在這裡執行。只有明寫 **SSM 遠端終端機** 的 Linux 指令才貼到 EC2 |

本專案把多個 AWS 資源寫在同一份 CloudFormation 模板裡。AWS 稱這組一起建立、更新與刪除的資源為 **stack（堆疊）**。你手動準備網路、選規格，然後在本機執行一次發布。第 6 節列出每個模組建立後要去哪裡確認。

## 1. 在 Learner Lab 核對權限與額度

1. **從課程頁進入。** 登入老師指定的 AWS Academy 課程 → **Modules（單元）** → **Learner Lab／Launch AWS Academy Learner Lab**。已看到 **Start Lab** 就從這裡開始。各班的單元名稱可能略有不同。
   - 按一次 **Start Lab**，等頁面顯示已啟動，常見介面是 **AWS** 旁的圓點變綠。
   - 點綠點旁的 **AWS** 開啟主控台。若點了沒有新分頁，允許這個課程網站的彈出視窗後再點一次。
   - 在主控台右上角開啟帳號選單，記下 12 位帳號 ID。首次設定時將選定的展示帳號 ID 填入第 5 節的 `lab.json`，之後每次操作展示環境都核對它與 `account` 相同。區域選 **美國東部（北維吉尼亞）／us-east-1**。保留課程頁，記下它顯示的剩餘時間及額度，稍後還要回這裡拿短效憑證。
   - **完成標誌**：你可以在兩個分頁間切換，一個有 Lab 計時器，另一個有 AWS 服務搜尋框。若畫面要求用信用卡註冊新的 AWS 帳戶，回到課程的 Lab 啟動連結。[Learner Lab 學生操作示例](https://codelabs.cs.pdx.edu/labs/W8.1_cloud_setup/index.html?index=..%2F..cs495)
2. 在課程頁確認剩餘額度和本班的服務限制。需要核對 VPC、公用 IPv4／NAT、EC2、EC2 Auto Scaling、ALB、RDS MySQL、CloudFormation、CloudFront、S3、ECR、SQS、SSM Parameter Store、Session Manager 與 CloudWatch Logs。特別確認既有 EC2 instance profile 能否交給 CloudFormation 使用（`iam:PassRole`），以及能否建立 Auto Scaling 或 ALB 首次使用所需的 service-linked roles。主控台找得到服務，代表可以開頁面，建立資源的權限仍要依本班 Lab 規則確認。[AWS Academy Learner Lab 指南](https://d1.awsstatic.com/AWS%20Academy%20Learner%20Lab%20Educator%20Guide.pdf) · [Auto Scaling 服務連結角色](https://docs.aws.amazon.com/autoscaling/ec2/userguide/autoscaling-service-linked-role.html)
3. 在課程服務清單核對 CloudFront VPC Origins 的建立、更新、刪除權限。首次使用時 CloudFront 可能需要建立 `AWSServiceRoleForCloudFrontVPCOrigin`。若 Lab 拒絕，取 CloudFormation 第一個失敗事件給助教核對。[AWS 服務連結角色](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-service-linked-roles.html)
4. 在 **EC2 → Instances → Launch instances → Advanced details → IAM instance profile** 查看課程提供的選項，記下允許的 profile 名稱，然後離開建立頁。若下拉選單沒有可用項目，請助教提供。`lab.json` 的 `InstanceProfile` 填的是 profile 名稱。確認該 profile 可用 SSM、讀專案的 SecureString、從 ECR 拉映像並寫 CloudWatch，且允許應用程式所需的 SQS 和 S3 操作。[EC2 instance profile 說明](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/attach-iam-role.html)
5. 以課程額度估算實際要開幾小時。計入兩台 API EC2、一台 CPU worker、RDS、ALB、EBS、備份、NAT、公用 IPv4、S3、ECR、日誌和傳輸。課程若給現成且合規的私有子網出口，可直接重用。GPU 用量為零，其他資源仍會扣 Lab 額度。[AWS Pricing Calculator](https://calculator.aws/) · [VPC 和 NAT 費用](https://aws.amazon.com/vpc/pricing/)

## 2. 確認 CloudFront 可用區與連線方式

對外只分享 stack 的 `Website`，例如 `https://dxxxxx.cloudfront.net`。CloudFront 使用預設 HTTPS 憑證，再由 VPC Origin 走私網 HTTP 80 到 internal ALB，轉送至 API 的 8000 埠。CPU worker 直接使用 ALB 內部 DNS 的 HTTP 8080 回報 `/internal/*`。這個版本不需要申請網域、建立 DNS 記錄或填 ACM ARN。若課程要求源站也使用 TLS，請在展示時明確標註這項差異。

在 VPC 主控台核對兩個 app 子網的 **Availability Zone ID**。北維吉尼亞請避開 `use1-az3`。VPC 要附加 Internet Gateway，並啟用 DNS resolution。ALB 使用的兩個私有 app 子網各需 /27 或更大的 CIDR、至少八個可用 IPv4，另為 worker、API 與 CloudFront 管理的 ENI 預留位址。下表的 /24 適合用於這個示例。[AWS VPC Origins 前置條件](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html)

## 3. 在 VPC 主控台建立網路

有課程提供的合適 VPC 時，可直接記錄 app 與 DB 的四個私有子網 ID 並逐一核對路由。從空白建立時，以下用 `10.42.0.0/16` 示範，先確認課程允許這段位址。AZ 是同一區域內的「可用區」。A、B 代表你實際選的兩個不同 AZ。在 EC2 主控台的 Dashboard 查看 Zones 名稱和對應的 Zone ID，把兩組配對記下來，再在 VPC 精靈中選相同的名稱。

| 子網用途 | AZ A 的 IPv4 CIDR | AZ B 的 IPv4 CIDR | IPv4 預設路由 |
| --- | --- | --- | --- |
| NAT 出口公用 | `10.42.0.0/24` | `10.42.1.0/24` | `0.0.0.0/0` → Internet Gateway |
| 私有 ALB、API 與 worker | `10.42.10.0/24` | `10.42.11.0/24` | `0.0.0.0/0` → 可用的 NAT Gateway |
| RDS 私有 | `10.42.20.0/24` | `10.42.21.0/24` | VPC 本地路由即可 |

1. 搜尋 **VPC → Your VPCs → Create VPC**，選 **VPC and more**。前綴用 `group21`，IPv4 CIDR 填表中的 VPC 網段，選 **2 個 AZ、2 個 public subnets、2 個 private subnets**。展開自訂 subnet CIDR，填前兩列四個網段。開啟 **Enable DNS hostnames** 和 **Enable DNS resolution**。確認預覽包含 Internet Gateway 和公用路由表。
2. 若從零建立且課程允許 NAT，展示版可在精靈選 **一個 AZ 的 zonal NAT Gateway**，供兩個 app 子網共用。建立前先核對預算。共用一個 NAT 會讓兩個 AZ 的對外連線依賴這個 NAT 所在的 AZ；若評分要求 AZ 故障時兩區仍各有對外路徑，按課程要求規劃 NAT 後重算。精靈建立後，在 **Route tables → Subnet associations** 確認兩個 app 子網的預設路由都指到可用的 NAT。若課程不允許 NAT，也沒有等效對外出口，先請助教提供可用網路，因為 worker 需要下載模型，EC2 啟動時也需要取得 Ubuntu 套件與 ECR 映像。[VPC 建立範例](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-example-private-subnets-nat.html)
3. 到 **Subnets → Create subnet**，選剛建的 VPC，新增 `group21-db-a`、`group21-db-b`。選同樣兩個 AZ，填表中最後一列的兩段 CIDR。到 **Route tables → Create route table** 建立 `group21-db-isolated` 並選同一 VPC，保留 VPC 的 `local` 路由。在 **Subnet associations → Edit subnet associations** 只勾這兩個 DB 子網。[建立子網](https://docs.aws.amazon.com/vpc/latest/userguide/create-subnets.html) · [RDS 的 VPC 與 DB 子網要求](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_VPC.WorkingWithRDSInstanceinaVPC.html)
4. 從主控台抄下 `vpc-…` 和兩對私有 `subnet-…`。同一對的兩個子網必須位於不同 AZ，全部屬於同一個 VPC。app 與 DB 子網保持停用自動分配公用 IPv4。ALB、RDS、EC2 群組與各服務使用的安全群組會在第 6 步由 CloudFormation 建立。

**離開 VPC 畫面前**，在 **Subnets** 依剛建立的 VPC ID 篩選，逐一點選 app-a、app-b、db-a、db-b。把 **Subnet ID** 記下，並在 **Route table** 分頁核對上表。公用子網留給 NAT 使用。第 5 節填入工具的是 app 與 DB 這四個私有子網。

## 4. 在 Windows 放入 Lab 憑證並挑選規格

先在 Windows 開始選單輸入 **PowerShell**。以下三個指令可以在任何資料夾執行，依序確認 Python 3.13、AWS CLI v2 和 Docker Linux engine。若某行顯示找不到命令，從對應的官方連結安裝後重新開 PowerShell；若 Docker 連不到 daemon，開啟 Docker Desktop 並等待引擎啟動。[Python 3.13](https://www.python.org/downloads/windows/) · [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) · [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/)

```powershell
py -3.13 --version
aws --version
docker info --format '{{.OSType}}'
```

1. 在課程頁開啟 **AWS Details**，查找短效 CLI 憑證。用文字編輯器開啟 `%USERPROFILE%\.aws\credentials`，在 `[learner-lab]` 段落填入下列三欄。AWS Details 裡通常要在 **AWS CLI** 旁按 **Show** 才看得到。新手可用下面指令開檔；第一次儲存時請確認檔名是 `credentials`，沒有 `.txt` 副檔名。已有其他 profile 時保留原段落，每次 Lab 換發憑證時更新這一段。[AWS CLI 憑證檔格式](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)

```powershell
$awsFolder = Join-Path $env:USERPROFILE '.aws'
New-Item -ItemType Directory -Force $awsFolder | Out-Null
$credFile = Join-Path $awsFolder 'credentials'
if (!(Test-Path -LiteralPath $credFile)) { New-Item -ItemType File -Path $credFile | Out-Null }
notepad.exe $credFile
```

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

把上一行列出的其中一個完整版本輸入下面的提示，列出該版本在北維吉尼亞可訂購的 class。再從清單和課程允許清單的交集選 `DatabaseClass`。AMI、EC2 和 DB 的查詢都只用來選規格，實際建立會在第 6 節由 stack 一起完成。

```powershell
$mysqlVersion = Read-Host '輸入你選的完整 MySQL 版本'
aws rds describe-orderable-db-instance-options --engine mysql --engine-version $mysqlVersion --profile learner-lab --region us-east-1 --query 'OrderableDBInstanceOptions[].DBInstanceClass' --output text
```

## 5. 在專案目錄填寫 lab.json 並預檢

安裝 Python 3.13 並啟動 Docker Desktop 的 Linux engine，然後在本機 PowerShell 切到 `projects/ai-image-platform`。用 `docker info --format '{{.OSType}}'` 確認輸出 `linux`。

```powershell
# 以下是本組目前的專案位置；換一台電腦時改成該機的專案資料夾。
Set-Location -LiteralPath 'C:\Users\林孟緯\Desktop\vtuber\projects\ai-image-platform'
Get-Item aws_deploy.py, lab.example.json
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

在記事本中只改值，保留 JSON 的雙引號與逗號。`budget` 三欄填數字，例如用自己的估價驗算「整組每小時估算 × 本次預計小時數 ≤ 剩餘額度」。將 `REPLACE`、`ami-UBUNTU_AMD64` 與範例子網字樣逐一換成主控台的值。可以用以下指令先檢查 JSON 格式，成功會列出 stack 名稱。

```powershell
(Get-Content -Raw -Encoding UTF8 lab.json | ConvertFrom-Json).stack
```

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

看到 `Read checks passed` 且 `$LASTEXITCODE` 是 `0` 才進入第 6 節。若顯示 `ExpiredToken`，回課程頁更新**三個**憑證欄位；若錯誤提到 subnet、AMI 或 RDS class，先重查對應 ID 和區域再重跑預檢。這次讀取成功之後，建立資源的權限仍須由實際發布驗證。

## 6. 發布私有 ALB 與 CloudFront

預檢通過後在同一個 PowerShell 執行。首次可用下列 release 標籤，更新程式時改用新版本。

```powershell
& $python aws_deploy.py deploy --config lab.json --release folio-private-v1
```

**這行會開始使用課程額度。** 保持 PowerShell 和 Docker Desktop 開著。A 在 AWS 主控台搜尋 **CloudFormation → Stacks → group21-images**（若改過 `stack`，選自己的名稱）。剛開始還沒有堆疊時，先看 PowerShell 是否正在本機建置映像。

| 發布階段 | 你會看到什麼 |
| --- | --- |
| 本機建置 | Docker 分別建置 API、worker 兩份映像，第一次會下載 CPU 版 PyTorch |
| 建立基礎設施 | 工具準備 SSM 密鑰，再建立基礎 stack。第一次 `CREATE_COMPLETE` 時，儲存桶、ECR 和資料庫等資源已建立，EC2 群組稍後才啟動 |
| 上傳與啟動 | 工具把兩份映像推到 ECR、網頁上傳到 S3 的版本目錄，再更新同一個 stack 以啟動 API 與 worker |
| 開放驗收 | 工具刷新 CloudFront 快取，印出 `Website`，約每 30 秒檢查一次就緒狀態，最多等 40 分鐘。前面的建置與建 stack 另計時間 |

### 6.1 怎麼找到這一組的資源

打開 stack 的 **Events（事件）** 看進度；若出現 `CREATE_FAILED`，先看最早失敗那一列的 **Status reason**。**Resources（資源）** 可由模板名稱查 AWS 的實際 ID，例如從 `ApiGroup` 找到實際 EC2 群組。**Outputs（輸出）** 可複製網站網址、儲存桶和佇列名稱。以下每列皆由同一次發布建立，組員按表驗收即可。[查看 stack 資源與輸出](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/cfn-console-view-stack-data-resources.html) · [查看事件](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/view-stack-events.html)

| 部分 | 由部署工具建立的位置 | 可以在哪裡確認 |
| --- | --- | --- |
| SSM 設定（A） | CLI 建立 DB 密碼、worker token、origin secret，供 EC2 啟動時讀取 | **Systems Manager → Parameter Store**，依 `SecretPrefix`（預設 `/group21/images`）核對 `db-password`、`worker-token`、`origin-secret` 三個名稱；值保持隱藏 |
| ECR 容器映像（A、C） | 本機產生的 API、worker 映像分別存至 `ApiRepository`、`WorkerRepository` | **ECR → Private registry → Repositories**，用 Outputs 對照兩個 repo → **Images**，兩邊都應有本次 release 標籤 |
| RDS MySQL（B） | CloudFormation 用 DB 子網建立私有資料庫，API 啟動時建表 | **RDS → Databases → `DatabaseId`**，看見 Available。**Connectivity & security** 核對公開存取為 No。第 7 節建立帳號後能登入，即驗證應用程式讀寫此 DB |
| ALB 與安全群組（A） | 私有 ALB 的 80 埠接 CloudFront、8080 埠接 worker，兩者轉給後端的 8000 埠 | **EC2 → Load Balancers**，用 `PrivateAlbDns` 找到 ALB，Scheme 應為 Internal。開 **Listeners and rules** 看兩個埠；到 **Target Groups → `PrivateTargets` 對應的實際群組 → Targets**，後端啟動完成後應為 healthy |
| API 後端（B） | `ApiGroup` 啟動 EC2，拉 API 映像並啟動 FastAPI | **EC2 → Auto Scaling Groups → 實際的 API 群組 → Instance management**，預設應有兩台 InService；數量依 `BackendCount`。與上一列的 healthy targets 對照 |
| SQS 與失敗佇列（C） | API 將任務排入工作佇列，worker 領取；重複投遞失敗的訊息交給 DLQ 處理 | **SQS → Queues**，從 `QueueUrl`、`DlqUrl` 找到兩個名稱。生成後開工作佇列的 **Monitoring** 查送出和刪除訊息數。處理很快時待處理數會是 0，監控圖也可能延遲 |
| CPU worker（C） | `WorkerGroup` 啟動一台 x86 CPU EC2，拉映像、下載 SD-Turbo、透過私有 ALB 回報結果 | 同樣從 **Auto Scaling Groups → worker 群組** 看一台 InService，再看網站 `/api/health` 的 `workerReady` 是否為 `true`；最後以真實出圖驗收 |
| 圖片儲存（C） | worker 寫入 `StagingBucket`，成功後 API 複製至 `PublishedBucket` | **S3 → Buckets** 核對兩桶均封鎖公開存取。出圖後開完成品桶的 **Objects** 查檔案；是否在社群展示仍由作者逐張選擇 |
| 網頁與 CloudFront（C） | `web/` 放入私人 S3，CloudFront 從 S3 取網頁，API 經 VPC Origin 到 ALB | **S3 → `FrontendBucket` → Objects → releases → 本次版本** 應有 `index.html`。在 **CloudFront → Distributions** 找到 `DistributionId`，並從 **VPC origins** 確認 `VpcOriginId` 已部署。開 `Website`，測首頁與語言切換 |
| CloudWatch Logs（B、C） | API 與 worker 容器的日誌都寫入 stack 的 `Logs` 群組 | 從 **Resources → Logs** 找到實際名稱，再開 **CloudWatch → Logs → Log groups**。在群組中分別找 `api-`、`worker-` 開頭的最新 log stream，可區分後端啟動與模型載入問題 |

發布完成後從 Outputs 開啟 `Website`。到 CloudFront → VPC origins 核對 `VpcOriginId` 顯示 Deployed。到 EC2 → Load Balancers 確認 Scheme 是 Internal，Target Groups 的後端為 healthy。`PrivateAlbDns` 僅供 VPC 內診斷。

## 7. 建立網站帳號並驗收

1. 在本機 PowerShell 執行 `& $python aws_deploy.py status --config lab.json`。從輸出複製 `Website` 的實際網址給 B、C。假設首頁是 `https://dxxxxx.cloudfront.net`，就在瀏覽器網址列開啟 `https://dxxxxx.cloudfront.net/api/health`（換成自己的主機名稱）。看到 `api` 為 `ok`、`workerReady` 為 `true` 即可送圖。如果 PowerShell 最後回傳錯誤碼 2，先查 VPC Origin、target health 和 worker 日誌，首次下載權重可能仍在跑。
2. 三人各自開啟同一個 `Website`，點 **Sign in → Create account**。帳號用 3–32 個英文字母、數字或底線，使用者名稱填想在社群顯示的暱稱（可用中文，最多 48 個字元）。輸入至少 12 個字元的密碼，再輸入一次確認。註冊後自動登入。到 **Profile** 確認顯示名稱，登出後用帳號和密碼登入。需要預建示範帳號時，可參考[管理指令](AWS-DEPLOY.zh-TW.md#3-建立帳戶與驗收)。

### 三人驗收第一張圖

| 操作者 | 在網站上做什麼 | 怎麼算完成 |
| --- | --- | --- |
| C 當作者 | 用自己的帳號登入 → Studio。提示詞填 `A watercolor painting of a mountain tea house at sunrise`，選 1:1、1 step、seed 21 → **Generate image**。記下送出和完成時間 | My images 有結果，能下載並開啟圖片。記錄這次 AWS 的總等待時間，和本機 benchmark 分開標示 |
| B 當另一位會員 | 開 Community，確認剛生成的私人作品尚未出現。等 C 在 My images 按 **Publish** 並送出後重新整理，點作者名稱看創作紀錄，再按讚、留言 | C 看得到 B 的留言；B 自己的私人圖庫只顯示自己的作品 |
| A 當訪客 | 用無痕視窗開 `Website` 查看已發布作品。請 C 按 **Unpublish** 再重新整理 | 訪客看到作品從社群下架；C 在自己的私人圖庫仍找得到原圖 |

### 選用 Google 登入

帳密註冊預設開放。若要讓組員也能使用 Google，請在 Google 的網頁用戶端登記 `Website` 的完整 HTTPS 來源，然後到 **Systems Manager → Parameter Store** 建立或更新 `<SecretPrefix>/member-auth`（預設 `/group21/images/member-auth`），選 **Standard、SecureString**，值填 `{"GOOGLE_CLIENT_ID":"你的用戶端 ID"}`。既有 API 主機逐台經 SSM 執行 `sudo python3 /opt/studio/bootstrap.py`，等該台恢復 healthy 再做下一台。已註冊的組員請先用帳密登入，在 **Profile** 連結 Google，讓兩種登入方式存取同一份圖庫。[會員服務設定](AWS-DEPLOY.zh-TW.md#會員服務)

## 8. 下課停機、下次展示

等生成中的任務完成，**由 A 在本機專案 PowerShell** 執行下列指令。之後到 **EC2 → Auto Scaling Groups** 確認兩組 desired capacity 已變成 0，再到 **RDS → Databases** 確認正在停止或已停止，最後回課程頁按 **End Lab**。ALB、NAT、公用 IPv4、儲存與快照仍可能消耗額度。專案結束要永久清理前，先保存圖片、效能報告並清點要保留的資料。[停止、恢復與清理](AWS-DEPLOY.zh-TW.md#4-停止恢復回滾)

```powershell
& $python aws_deploy.py stop --config lab.json
```

下次在課程頁 **Start Lab**，換上當次短效憑證。新開 PowerShell 時先回到第 5 節的專案資料夾，再執行以下指令。新 worker 可能要重新下載模型；等 `workerReady=true` 再通知組員展示。額外的十張圖效能、跨 AZ、併發和故障恢復可依課程要求分項記錄。[部署驗收清單](部署驗收清單.zh-TW.md)

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python aws_deploy.py resume --config lab.json
& $python aws_deploy.py status --config lab.json
```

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
