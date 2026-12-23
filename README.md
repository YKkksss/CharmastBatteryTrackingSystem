# 超麦电池追踪系统

超麦的线上电池产品资料管理与消费者扫码平台。员工按品牌建立型号，为同一型号的不同订单或生产批次分别生成二维码，维护多语言资料和合规附件。消费者扫描包装上的码，即可在品牌网站查看**该二维码最后一次成功发布的内容**，无需登录员工后台。

**当前分支：`charmast-dev`** · [业务流程](#业务流程) · [本地启动](#本地启动) · [权限与交接](#权限与交接) · [测试与构建](#测试与构建) · [部署与恢复](#部署与恢复) · [常见问题](#常见问题)

## 平台与固定地址

本分支管理 6 个品牌，使用 `service.` 开头的扫码子域名。员工后台与消费者入口分开部署。下表列出本分支的品牌与公开页面映射，实际发码前还需在品牌管理中核对正式域名、DNS 和 HTTPS 证书。

| 品牌 | 消费者扫码域名 |
| --- | --- |
| Charmast | `service.charmast.com` |
| VRURC | `service.vrurcpower.com` |
| VEGER | `service.vegerpower.com` |
| Coowisty | `service.coowisty.com` |
| Orfeika | `service.orfeika.com` |
| VIYISI | `service.viyisilife.com` |

**地址格式**

```text
https://<品牌扫码域名>/battery-info/m-<型号标识>?qr=<二维码令牌>
```

例如，两个二维码即使指向同一品牌型号，路径中的型号标识相同，`qr` 参数也会不同。后台的“二维码标识”是员工为区分用途填写的名称，不是地址中的令牌。

- 型号标识由系统分配。二维码标识在同一型号内唯一，不同型号可以同名。
- 编辑二维码标识、申请数量、PO 号或 S/N 码时，已分配的固定地址和码图不变。工厂型号仅作内部识别。
- 印刷和交付使用系统导出的原始码图与地址。不要手拼链接、去掉查询参数或批量替换已发码的域名。
- 与另一平台共用部分业务逻辑，但数据库、发布目录、存储桶、凭据和备份独立。同步代码时保留本分支的品牌、地址规则和部署配置。

## 业务流程

### 从建档到发布

1. **准备品牌。** 登录后选择品牌，在「品牌管理」核实品牌名称、Logo、官网和发布域名。选择当前生效的扫码页模板，配置栏目、预填资料和需要继承的文件库附件。
2. **创建型号。** 在「型号管理」选择新建、快速建档或 Excel 导入。批量录入请从当前版本下载示例模板，填写品牌、品牌型号，按实际产品核对预填值。
3. **生成二维码。** 在型号编辑抽屉的「二维码管理」中填写二维码标识，按需填写申请数量、PO 号和 S/N 码。首个码使用品牌模板；后续码可复制同一型号下已有二维码的资料。复制得到独立草稿，随后修改不会同步回来源码。
4. **编辑公开内容。** 「二维码操作 → 编辑」维护内部业务信息；「扫码页操作 → 编辑」维护消费者可见的摘要、栏目、图片、文件和译文。预览时核对语言、品牌型号、附件版本和 Home 跳转地址。
5. **审核和发布。** 按当前发布策略提交。待审核时要纠错，可由有权人员撤销本次送审，修改后再提交。审核通过后仍需等待后台任务构建、切换并验证公开文件，不能只凭审核结果判断是否上线。
6. **验收和交付。** 用手机扫描导出的二维码，并在桌面浏览器打开同一地址，核对内容、语言选项和附件下载。保存草稿、撤销审核或发布失败不等于替换旧公开版本。

### 示例：同型号两张码

型号 `PB100` 已有“订单 A”，新订单只有说明书版本不同。创建“订单 B”时选“复用已有二维码”并选择“订单 A”，然后在 B 的扫码页里替换说明书、预览并送审。交付前分别扫描 A 和 B：两者应有不同的 `qr` 参数，A 仍显示原来的说明书。

在「链接与二维码」中勾选要交付的行，再打开「选择导出内容」。Excel、SVG 和 PNG 默认全选，可以仅保留需要的格式。全选时，下载包结构如下：

```text
qr-export.zip
├── manifest.xlsx
├── png/
└── svg/
```

### 其他工作入口

| 模块 | 用途 |
| --- | --- |
| 工作台、审核中心 | 切换品牌上下文，汇总待办，检查送审内容、审核结论和发布结果。 |
| 文件库 | 管理业务分类、文件版本、授权、容量与回收站。替换文件前先检查引用关系。 |
| 消息中心 | 查询历史通知和最新告警。右上角铃铛用于查看近期消息；飞书按机器人启用状态与订阅类别投递。 |
| 成员角色管理、操作日志 | 设置页面可见范围与操作权限，办理总管理员交接，核查成员与安全事件。 |
| 访问统计 | 查看消费者扫码页访问趋势及明细。员工登录结果、设备和登录 IP 在登录日志中单独查询。 |
| 系统设置 | 管理平台外观、注册策略、登录安全、第三方消息、访问采集与备份记录。具体入口取决于权限。 |
| 使用教程 | 从左侧菜单在新标签页打开。公开教程路由为 `/help`，无需员工登录。 |

## 系统组成

```mermaid
flowchart LR
    Staff[员工浏览器] --> Web[管理前端]
    Web -->|/api/v1| API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> Files[文件库]
    Worker[任务进程] --> DB
    Worker --> Files
    Worker --> Pages[公开静态快照]
    Consumer[消费者扫码] --> Nginx[品牌站点 Nginx]
    Nginx --> Pages
```

| 目录 | 主要职责 |
| --- | --- |
| [frontend/apps/web-antd](./frontend/apps/web-antd/) | Vue、TypeScript、Vue Vben Admin、Ant Design Vue 与 Vite 构建的管理后台和教程。 |
| [backend/app](./backend/app/) | Python 3.13、FastAPI、员工认证、业务接口、文件与后台任务。 |
| [backend/migrations](./backend/migrations/) | PostgreSQL 结构与初始化迁移，由 `app.migrate` 按历史记录校验和应用。 |
| [backend/tests](./backend/tests/) | 认证、权限、二维码、审核、发布、通知等自动化测试。 |
| [docker](./docker/) | PostgreSQL 17、API、worker 和公开站点的 Compose 编排及网关配置。 |
| [docs](./docs/) | 需求、设计、验收标准和专项运维手册。 |

消费者读取已发布的静态快照，不直接读取编辑中的数据库草稿。仅更新管理前端不会重建已发布扫码页，也不能代替后台任务进程。

## 本地启动

以下是**新建独立开发环境**的步骤，使用 Windows PowerShell 7、Docker Desktop（Linux 容器及 Compose v2 或更新版）、Python 3.13、Node.js 22.18+（22.x）或 24.12+（24.x）以及 npm 11+。前端只使用 npm 与 `frontend/package-lock.json`。

首次获取代码时选定分支。已有工作区先运行 `git status -sb` 确认分支和本地改动，不必重新克隆。

```powershell
git clone --branch charmast-dev --single-branch https://github.com/YKkksss/CharmastBatteryTrackingSystem.git charmast-battery
Set-Location charmast-battery
```

### 1. 准备数据库

从仓库根目录执行。若已有环境文件，沿用原文件并核对配置，不要覆盖已有密码或数据目录。

```powershell
if (-not (Test-Path docker/.env)) { Copy-Item docker/.env.example docker/.env }
if (-not (Test-Path backend/.env)) { Copy-Item backend/.env.example backend/.env }
```

在 [Docker 模板](./docker/.env.example) 和 [后端模板](./backend/.env.example) 对应的本地 `.env` 文件里完成以下配置：

| 配置位置 | 设置 |
| --- | --- |
| `docker/.env` | 为 `POSTGRES_PASSWORD` 设置本机专用强密码，`POSTGRES_PORT` 默认 `5432`。 |
| `backend/.env` | 保留 `DATABASE_URL` 中的应用用户 `pbdmps_app` 和数据库名 `pbdmps`，将密码占位符改成同一密码的 URL 编码值，端口与上行一致。 |
| 两个文件 | 文件容量、单文件大小、附件限额和发布审核策略要保持一致；复制模板后需核对实际值。 |

本平台的 Compose 项目名为 `pbdmps`。数据库、文件和发布卷位于本工作区的 `docker/volumes/`。同时运行两平台时，使用不同的工作区、项目名、宿主机端口和独立数据库；先检查本机监听和 SSH 转发，确认连接的是开发库再执行迁移。

```powershell
docker compose -p pbdmps --env-file docker/.env -f docker/docker-compose.yaml up -d --wait db
```

### 2. 安装后端、迁移并开户

在第一个终端进入 `backend/`。首次创建虚拟环境并安装测试依赖；后续升级在相同环境中按依赖文件更新。

```powershell
Set-Location backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m app.migrate
```

**仅限空库首次开户**：下面的账号名是示例。按终端提示设置密码，不把密码写入命令。已有管理员时跳过此步骤。

```powershell
.\.venv\Scripts\python.exe -m app.modules.auth.bootstrap --username localadmin --display-name '本机管理员'
```

### 3. 启动 API

在同一个 `backend/` 终端执行。下列目录与本分支的 Compose worker 对应。仅本机回环 HTTP 调试可使用 `PBDMPS_ALLOW_INSECURE_LOCAL_AUTH=1`，生产禁止开启。

```powershell
$env:PBDMPS_FILE_ROOT = [IO.Path]::GetFullPath((Join-Path $PWD '../docker/volumes/pbdmps-api-1/files'))
$env:PBDMPS_PUBLICATION_ROOT = [IO.Path]::GetFullPath((Join-Path $PWD '../docker/volumes/pbdmps-public-1/published'))
$env:PBDMPS_ALLOW_INSECURE_LOCAL_AUTH = '1'
.\.venv\Scripts\python.exe -m app.main
```

### 4. 启动管理后台

第二个终端从仓库根目录执行。先确认 API 已就绪，再启动 Vite。

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:3000/health/ready'
Set-Location frontend
npm ci
npm run dev
```

打开 [本地员工后台](http://127.0.0.1:5666/)，以 Vite 实际输出为准。默认是邮箱验证码登录；新建的本机账号可以切换到「密码登录」，输入用户名、密码并完成计算验证。登录后选择品牌。若 API 端口已改，先在前端终端设置 `PBDMPS_API_TARGET` 指向实际 API 地址，再启动 Vite。

### 5. 联调异步任务与公开页

只看后台界面时可以先启动数据库、API 和前端。上传校验、批量导出及扫码页发布还需要 worker。第三个终端在根目录执行：

```powershell
docker compose -p pbdmps --env-file docker/.env -f docker/docker-compose.yaml --profile app up -d --build db migrate worker public
docker compose -p pbdmps --env-file docker/.env -f docker/docker-compose.yaml --profile app ps
```

本地公开服务默认映射到 `127.0.0.1:8080`，按品牌主机名和完整扫码路径选页。访问裸端口不能替代正式扫码验收。完整发布验证需要隔离的域名解析、HTTPS 和证书信任链；不要将开发任务指向生产发布目录或真实通知群。

## 权限与交接

| 角色 | 成员管理范围 | 业务权限 |
| --- | --- | --- |
| 总管理员 | 管理普通管理员和维护专员，可转让总管理员身份 | 全部业务权限，仍遵守审核回避规则 |
| 普通管理员 | 有相应权限时仅可管理维护专员，不能改同级或总管理员 | 可访问页面和可执行操作由总管理员配置 |
| 维护专员 | 不管理其他成员 | 在授权范围内建档、维护资料、提交审核等 |

**首次指定**：迁移只增加角色支持，不会自动提权。仅当本平台还没有总管理员时，核对目标库、账号持有人及邮箱，确认是启用中的普通管理员，再从 `backend/` 执行一次：

```powershell
.\.venv\Scripts\python.exe -m app.modules.auth.super_admin --username localadmin
```

**日常交接**：当前总管理员在「成员角色管理」中找到已启用的普通管理员，点击该行的「转让总管理员」。核对接任账号后，使用当前总管理员的密码或本人绑定邮箱的验证码确认。未绑定邮箱时使用密码；转让验证码 5 分钟有效，60 秒后可重发。

转让完成后，原总管理员降为普通管理员，接任人获得总管理员权限，双方须重新登录。通过成员与安全日志核实交接记录，并检查站内消息和已订阅安全通知的飞书机器人。**不要重复使用首次指定命令办理交接，也不要直接修改角色表。**

## 配置与外部服务

| 能力 | 接入与检查 |
| --- | --- |
| 登录与注册 | 后台支持密码认证和邮箱验证码。注册受系统设置、开放时段与默认角色约束。仅在明确需要时开放，确认结束时间和默认权限。 |
| 邮件 | 使用腾讯云 SES，部署前核对发件地址、模板及后端凭据来源。 测试时使用专用邮箱，核对模板中的平台名称与验证码有效期。 |
| 文件存储 | 本地可使用文件系统；启用腾讯云 COS 时核对 `PBDMPS_COS_BUCKET`、地域、访问端点、前缀与凭据文件。API 和 worker 必须访问同一份对象。 |
| 机器翻译 | 使用阿里云机器翻译时为执行任务的进程配置 `PBDMPS_ALIYUN_MT_CREDENTIAL_FILE` 和地域。按需翻译或全量翻译后检查电池术语、单位和专有名词。 译文需复核，公开页只列出本次发布提供的语言。 |
| 消息推送 | 「系统设置 → 第三方消息发送」按机器人分别设置 Webhook、启用状态和订阅类别。检查站内通知后，再核对外部投递结果。 |
| 访问统计 | 启用消费者访问采集后核对公开站点日志、采集进程和 IP 地区库。登录后台不会产生消费者访问记录。 |

不要提交 `.env`、数据库转储、Cookie、私钥、云凭据、机器人地址或生产用户信息。开发环境使用独立的测试资源。外部服务未配置时，区分“本地流程验证通过”和“供应商实际投递成功”。

## 测试与构建

在已安装依赖的 `frontend/` 目录运行：

```powershell
npm run typecheck --workspace @vben/web-antd
npm run test:unit
npm run build
```

管理端构建产物位于 `frontend/apps/web-antd/dist/`。不要把该目录与消费者静态发布卷混用。

在 `backend/` 目录运行：

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
```

涉及数据库的测试需要 `TEST_DATABASE_URL` 指向允许创建临时数据库的**独立测试实例**。不配置时相关测试会跳过；请查看跳过原因，不要用生产库补跑。涉及 Linux 发布卷与链接行为的测试应在对应环境验证。

| 核心回归 | 应观察到的结果 |
| --- | --- |
| 同型号创建两张码 | 标识不可重复，固定地址不同；编辑其中一个的资料不改变另一个。 |
| 修改二维码基础信息 | 型号不可更改，列表字段同步，既有地址与码图保持不变。 |
| 导出仅 Excel 与 SVG | ZIP 中有工作簿和 SVG 目录，无 PNG 文件。 |
| 撤销扫码页审核 | 草稿恢复可编辑，原公开页和固定地址不变。 |
| 测试账号转让权限 | 仅总管理员可发起，完成后恰有一个总管理员，双方旧会话失效。 |

## 部署与恢复

超麦使用 Compose 项目 `pbdmps`。参考[管理站点配置](./docker/docker-compose.staff.yaml)和[HTTPS 叠加配置](./docker/docker-compose.tls.yaml)，核对六个 `service` 域名和 `/battery-info/` 路径。已有网关的环境以正在使用的编排和证书挂载为准，不要直接套用基础模板覆盖生产配置。

1. **确认目标。** 核对分支、提交、平台名称、品牌域名、数据库、对象存储与发布卷。保存现用 Compose 叠加文件和上版前端产物。
2. **备份和对照。** 备份 PostgreSQL 与公开发布目录，验证文件可读、校验值及恢复路径。记录型号、二维码、已发布数量、待审核数量及抽样地址。
3. **应用兼容迁移。** 先对照数据库迁移历史，不修改已执行的 SQL 或伪造记录。近期结构变更包括 [0071 总管理员](./backend/migrations/0071_super_admin.sql)、[0072 二维码基础信息](./backend/migrations/0072_model_qr_basic_info.sql)、[0073 转让验证](./backend/migrations/0073_super_admin_transfer.sql)。
4. **更新服务。** API、worker 和前端使用同一分支版本。保留持久卷、凭据挂载与站点配置。先检查 `/health/live` 和 `/health/ready`，再检查后台登录、权限、导出、通知和公开页。
5. **验证并留档。** 对照升级前的记录，扫描已交付码图，核对语言、附件与地址。出现异常时停止继续发布，按数据库兼容范围回退服务，先在隔离环境验证恢复方案。

**历史扫码页**：新版浏览器标签采用 `Battery Information · 品牌型号`，未公开型号时只显示英文前缀。已发布版本带有文件校验清单。更新服务不会批量重写旧版本；不要直接修改发布目录中的 HTML，也不要把待审核草稿当作已批准内容发布。

**备份边界**：按[数据库与公开页备份运行手册](./docs/数据库与公开页备份运行手册.md)配置三小时、每日、每月和每年四档备份。数据库记录文件引用，不包含私有 COS 或本地文件库原件。原件、密钥、主机配置另行保护。定期在隔离环境恢复并验证实际扫码地址与附件，不能只检查备份任务状态。

## 常见问题

| 现象 | 先检查什么 |
| --- | --- |
| 打得开前端但接口连接失败 | 先访问 API 就绪端点，再检查 Vite 的代理目标、端口占用与本地转发。浏览器访问前端地址，不直接用 API 端口登录。 |
| 登录被拒绝或频繁退出 | 核对浏览器实际来源、`PBDMPS_AUTH_ORIGINS`、HTTPS 转发头及 Cookie。生产只信任已配置的代理；角色交接后需重新登录。 |
| 生成二维码提示缺少正式子域名 | 核对选中品牌、登记的发布域名及平台匹配关系，区分官网链接与扫码子域名。 |
| 任务一直排队或审核通过但未上线 | 查 worker 运行状态、后台任务编号及错误信息，再查文件权限、附件可读性、品牌 DNS、证书与 HTTPS 回读验证。 |
| 上传成功但找不到附件 | 对比 API 和 worker 的文件根目录、COS 配置及引用的文件版本，检查文件校验任务。 |
| 扫码后显示旧资料 | 核对完整 `qr` 参数、最后成功发布版本及缓存；先确认当前内容是否仍在草稿或待审核状态。 |
| 看不到转让按钮 | 确认自己是总管理员，且目标行是启用中的普通管理员，不是自己、维护专员或禁用账号。 |

## 延伸阅读

- [前端工程说明](./frontend/README.md) · [后端工程说明](./backend/README.md) · [Compose 基础配置](./docker/docker-compose.yaml)
- [二维码生成与验收标准](./docs/批次二维码生成与验收标准.md) · [前端页面清单与交互设计](./docs/ui-design/前端页面清单与交互设计.md)
- [生产部署与运维手册](./docs/生产部署与运维手册.md) · [访问统计口径与采集部署](./docs/访问统计口径与采集部署.md)
- [消息通知与故障演练](./docs/消息通知与故障演练-20261217.md) · [项目开发与部署交接](./docs/项目开发与部署交接.md)

专项资料中可能保留早期批次流程、旧分支名或某次部署时的端口记录。操作时以本分支当前实现、目标环境配置和已确认的业务范围为准。
