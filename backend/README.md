# FastAPI 本机开发与单套部署

六个品牌共用一个 PostgreSQL 17、一套管理服务和一个公开入口。后台使用 Python 3.13、FastAPI 和 Uvicorn。首期按欧洲单台 4 vCPU、8 GB 内存起测。业务范围和验收数据以[甲方最新版原稿](../docs/外包开发需求与验收标准-最新版.md)为准。

正式环境的装机、品牌网关、员工 HTTPS、备份恢复及放行流程见[生产部署与运维手册](../docs/生产部署与运维手册.md)。

管理端、公开批次页及发布节点的请求、响应和联调顺序见[项目接口 API 详细设计](../docs/项目接口API详细设计.md)。

批次建档和首发地址生成复用 [catalog/identity.py](./app/modules/catalog/identity.py)。样本、候选判重规则和验证命令见[批次身份与永久地址数据字典](../docs/批次身份与永久地址数据字典.md)。

## 员工登录与腾讯云验证码

先应用迁移至 `0061`，再同步更新前后端。配置 `PBDMPS_EMAIL_LOGIN=1` 并重启 API 后，员工可选择邮箱验证码登录或密码登录，两种方式独立使用。登录页默认选中邮箱验证码。未绑定邮箱的老账号仍可使用用户名和密码。注册和邀请由已有设置独立控制。

发信封装位于 `app/modules/auth/ses.py`，读取已有 COS 配置和凭据。设置 `PBDMPS_SES_FROM` 为腾讯云已验证的纯发件邮箱，确认凭据有 `ses:SendEmail` 权限，并先在测试环境验证真实投递。广州地域的模板 `75310` 使用平台名称、后端指定的操作名称、6 位数字字符串和 10 分钟有效期。

个人信息页的绑定和更换邮箱独立于邮箱登录开关。Windows 开发机开启本地 HTTP 登录且未配置存储桶时，邮件服务使用凭据管理器的 `PBDMPS/COS/dev`，仍需设置发件邮箱。应用迁移 0059 后，已登录员工首次绑定只需邮箱和验证码，更换已绑定的邮箱须先验证当前密码。提交时校验同一账号、会话和目标邮箱的绑定专用验证码。每个账号每 60 秒可申请一次，连续输错 5 次或验证成功即失效。头像限制为 5 MB、1600 万像素以内的 JPG、PNG、WebP 静态图片，居中裁为 192 像素方图后随账号保存。

认证请求需同一浏览器携带 Cookie、Origin 和通过 `GET /api/v1/auth/csrf` 获取的 `X-CSRF-Token`。密码、验证码及登录凭证不得记入日志或 URL。登录页仅在当前标签页的 sessionStorage 临时保存待验证邮箱、挑战令牌与到期时间，以支持刷新后继续登录。正式环境必须使用 HTTPS，本机仅允许回环地址开发。

1. `POST /api/v1/auth/question` 按用途 `email` 或 `password` 申请算术题，三分钟内有效，按浏览器与用途绑定，提交即消耗。算术题仅提供基础防刷，后端另有限流。
2. `POST /api/v1/auth/email-login/request` 提交 `email,question,answer`，仅向已绑定的启用员工发送验证码。对未登记邮箱也返回相同结构的受理响应。每邮箱每 60 秒可申请一次。
3. `POST /api/v1/auth/email-login/verify` 提交 `email,challenge,code`。重发、成功登录、连续输错 5 次或超过 10 分钟后，旧码失效。
4. `POST /api/v1/auth/login` 提交 `username,encrypted_password,question,answer`，其中 username 支持用户名或邮箱。浏览器按题目公钥执行一次性 P-256 ECDH，经 HKDF-SHA256 派生 AES-GCM 密钥并加密密码。数据库仍用加盐 scrypt 校验，接口拒绝旧明文字段。

## 员工注册

管理员在「系统设置 → 注册与邀请」控制自主注册、开放截止时间、允许的邮箱域名和邀请注册。自主注册默认成为维护专员。只有总管理员可以切换注册角色、开放或延长普通管理员注册。选择管理员并开放注册后，所有符合条件的注册者都会取得管理权限，建议限制邮箱域名或仅允许邀请。已有账号保持原状态。

1. 通过 `POST /api/v1/auth/question` 申请用途为 `register` 的题目，调用 `POST /api/v1/auth/register/request` 提交邮箱、题目标识、答案和可选邀请令牌。验证码每邮箱 60 秒可发送一次，10 分钟有效，连续错误 5 次失效。
2. 注册密码默认 12 至 30 个字符，必须包含大写英文、小写英文和数字。管理员可提高最低长度。客户端核对确认密码后，使用发码响应的 `public_key` 和 `challenge` 按登录同款算法加密密码。
3. `POST /api/v1/auth/register` 接收 `username,email,challenge,code,encrypted_password`。验证成功后在同一事务中创建账号和登录会话。角色由服务端按邀请或自主注册策略确定。

邀请功能启用后，每条链接限注册一次，默认维护专员，只有总管理员可邀请普通管理员。留空邮箱时任何持有链接的人均可验证邮箱后注册，管理员邀请建议绑定邮箱。重复邀请同一邮箱会作废旧链接。关闭邀请注册将作废所有待使用链接。发码和注册提交时都会检查邀请、发起人权限及有效期。

邀请邮件使用腾讯云模板 `75332`，变量为 `system_name`、`invite_url` 和 `expire_time`（UTC+8）。确认模板审核通过且管理端地址可供受邀人访问。未发送成功时可手动分享链接。请勿将链接写入日志。API 在文件根目录生成私有文件 `.invitation-key`，多实例需共享并安全备份。丢失密钥或升级前的旧记录无法重新复制链接，已发链接仍可按数据库摘要验证。

## 阿里云通用翻译

后端可通过 `app.modules.translation.aliyun_mt.translate` 调用阿里云通用翻译 `TranslateGeneral`。适配器读取项目语言代码，将简体中文的 `zh-CN` 映射为 `zh`，并返回译文和供应商请求编号。单次请求最多传入 5,000 个字符。连接和读取超时分别为 5 秒和 10 秒，由上层翻译任务决定重试。

Windows 本机使用当前用户的普通凭据 `PBDMPS/AliyunMT/dev`，用户名对应 AccessKey ID，密码对应 AccessKey Secret。容器可通过 `PBDMPS_ALIYUN_MT_CREDENTIAL_FILE` 指向服务端只读 JSON 凭据文件，字段为 `AccessKeyId` 和 `AccessKeySecret`。`PBDMPS_ALIYUN_MT_REGION` 默认使用杭州 `cn-hangzhou`，也可配置新加坡 `ap-southeast-1`。调用身份需要 `alimt:TranslateGeneral` 权限。

消费者扫码页和品牌模板的翻译任务按语言保存进度和译文。原文变更后只补译发生变化的字段，已有手工译文保留供校对。目标语向失败时可以借助英语或法语转译，供应商拒绝合并文本时可使用 `alimt:GetBatchTranslate` 按字段重试。型号、数值、单位、证书编号、链接和模板变量在写入前逐字段校验。

系统内克罗地亚语标识保留 `hr`，调用阿里云通用翻译时，单条和批量请求的源语言、目标语言均映射为 `hbs`。原文为克罗地亚语时也优先调用阿里云。自动回退需要在运行 worker 的 Python 环境安装可选依赖 `pip install ".[translation-croatian]"`，并用 `PBDMPS_TRANSLATION_CROATIAN_MODEL_DIR` 指向已准备好的本地模型目录。目录需包含 `encoder_model_quantized.onnx`、`decoder_model_quantized.onnx`、`source.spm`、`target.spm` 和 `vocab.json`。回退到本地模型且源语为其他语言时，由阿里云先生成英文，再由本地模型翻译成克罗地亚语。未配置模型时，任务显示供应商失败状态，员工仍可手工编辑译文并送审。[OPUS-MT 量化模型](https://huggingface.co/ukrbublik/opus-mt-en-hr-int8-shift-att) · [配套分词器和词表](https://huggingface.co/Helsinki-NLP/opus-mt-en-zls/tree/f127a88f95d3550a38f6fe8075f91d0548220f3a)

以克罗地亚语为原文时，可安装 `pip install ".[translation-croatian-source]"`，并用 `PBDMPS_TRANSLATION_CROATIAN_SOURCE_MODEL_DIR` 指向反向模型。目录包含 `model.bin`、`config.json`、`shared_vocabulary.json`、`source.spm` 和 `target.spm`。回退时在本地生成英语，其他目标语言可以继续由阿里云从英语生成。[OPUS-MT 反向模型](https://huggingface.co/gaudi/opus-mt-zls-en-ctranslate2)

Docker 部署可以追加 [翻译 Worker Compose 配置](../docker/docker-compose.translation.yaml)。它从同一份代码构建带双向推理依赖的 Worker，并只读挂载翻译凭据和模型目录。配置、模型固定版本和验证命令见[生产运维手册](../docs/生产部署与运维手册.md#52-翻译-worker-部署)。

在 `backend` 目录执行下列命令，用一条固定的示例文本验证中译英。成功时输出译文及请求编号，失败时输出错误分类。该命令直接使用服务端适配器。

```powershell
.\.venv\Scripts\python.exe -m app.modules.translation.aliyun_mt
```

扫码页翻译依赖数据库迁移 `0048_scan_translations.sql` 至 `0050_scan_translation_revisions.sql` 和后台任务进程。员工在品牌扫码页模板草稿或二维码的「编辑扫码页」中先保存原文，再打开「翻译」。面板按语言显示进度、失败原因和需重新校对的旧译文，并支持重试、人工修订和逐语预览。

通用按钮、系统预设栏目标题、字段名和表头可复用程序内置译文，或者复用按文案标识、源语、目标语和原文保存的自动译文。品牌模板审核会冻结当时已完成的字段译文。二维码从创建时绑定的模板版本继承与当前原文及源语一致的译文，并保留本页已有译文和待校对的人工修订。剩余字段才进入翻译任务，语言预览和发布继续检查译文完整性。

人工保存逐字段核对原文和目标语言的译文版本。发生冲突时保留本次输入，员工对照最新译文后可逐项决定采用哪一版。翻译任务记录发起员工，调用翻译服务及保存结果前复核员工当前权限、编辑状态和原文版本。升级前遗留的未完成任务若缺少发起人，由具备当前权限的员工重新发起。

系统按字段跟踪原文和译文。原文修改后，仅排队翻译新增或变更的字段，人工译文保留并提示重新校对。型号二维码送审时冻结完整原文、英语及其他已就绪译文。英语原稿本身可作为回退语言。缺译、失败、待更新的其他语言不阻止送审，也不进入本次发布，消费者访问时回退到已发布英语。正在执行的翻译任务需先结束。甲方 §5、§8 的正式多语言验收仍须验证全部 25 语。紧急版独立环境仍支持管理员确认直接发布单语页面。

二维码送审后冻结原文、完整译文、图片和附件引用。审批通过后，发布进程生成并核验各语言 HTML，扫码链接仍沿用二维码的固定地址。消费者首次打开时按浏览器语言匹配，主动选择语言后按该选择显示。请求语言不受支持或缺少已发布译文时，优先显示同一已发布版本的英语页面。未发布英语的存量单语页面仍可读取该版本的默认内容。

## 本机开发

前期在宿主机运行 FastAPI，数据库由名为 `pbdmps` 的 Docker Compose 项目管理。`docker/.env` 设置 PostgreSQL 密码和宿主机端口，`backend/.env` 的 `DATABASE_URL` 指向同一端口。本机当前数据库地址为 `127.0.0.1:5433`，FastAPI 地址为 `127.0.0.1:3000`。新机器使用 [Docker 环境示例](../docker/.env.example) 和[后端环境示例](./.env.example) 建立这两个文件，设置自己的密码并核对端口。进程环境中的同名配置优先。

首次从旧版命名卷切换的环境，先完成[旧卷迁移](#迁移旧命名卷)。新环境或已完成迁移的环境，从项目根目录启动数据库并进入后端目录。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml up -d --wait db
Set-Location backend
```

首次用 Python 3.13 建立虚拟环境并安装依赖。已有虚拟环境时，依赖锁文件变更后在原环境中重新执行安装命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
```

先应用数据库迁移，再启动相同版本的 FastAPI。若之前启用了容器化 API，先在项目根目录执行 `docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app stop api`，释放相同的监听端口。初次开户时用实际员工用户名替换示例中的 `administrator`，执行开户命令后按提示输入两次密码。已有管理员的环境只需迁移和启动，跳过开户命令。

```powershell
.\.venv\Scripts\python.exe -m app.migrate
.\.venv\Scripts\python.exe -m app.modules.auth.bootstrap --username administrator --display-name '公司管理员'
$env:PBDMPS_ALLOW_INSECURE_LOCAL_AUTH = '1'
.\.venv\Scripts\python.exe -m app.main
```

在另一个 PowerShell 窗口执行 `Invoke-RestMethod -Uri 'http://127.0.0.1:3000/health/ready'`，返回 `ready` 即表示本机 API 已能读取品牌和会话结构。员工从前端同源入口登录。若 API 端口改动，在前端启动终端用 `PBDMPS_API_TARGET` 指向实际本机 API 地址。[前端启动说明](../frontend/README.md)

本机回环 HTTP 模式用于开发。生产管理入口用 HTTPS，代理保留原始 Host 并覆盖客户端传入的转发头。若由 HTTPS 网关终止 TLS，在 API 进程环境（容器部署用 `docker/.env`）配置 `FORWARDED_ALLOW_IPS` 为实际受信管理网关地址，使 API 能读取其 `X-Forwarded-Proto`。登录写入校验 Origin，`PBDMPS_AUTH_ORIGINS` 可设置员工入口的完整来源。Cookie 在生产使用 Secure、HttpOnly、SameSite=Lax，数据库保存会话令牌摘要。登录、退出和初始开户在同一事务记录对应操作与审计。

新登录签发的员工会话与浏览器 Cookie 从登录起有效 7 天。已签发会话按原到期时间处理，重新登录后使用 7 天有效期。

### 首次指定总管理员

升级前确认目标数据库，先应用 [0071 总管理员迁移](./migrations/0071_super_admin.sql) 并更新 API、任务进程及管理端。迁移不会自动提权。每个平台的独立数据库最多允许一个总管理员。首次指定前，核实目标账号的用户名、绑定邮箱和持有人，确认该账号是已启用的普通管理员。新环境可先按上文开户。

在受控的后端运行环境中进入 `backend` 目录，用已核实的用户名替换示例中的 `administrator`，执行一次：

```powershell
.\.venv\Scripts\python.exe -m app.modules.auth.super_admin --username administrator
```

命令保留账号、密码和业务记录，在同一事务中更新角色、撤销原会话、清除未使用的邮箱登录、绑定和密码重置验证码，写入成员角色变更审计。请持有人重新登录并在「成员角色管理」核对角色。已存在总管理员时，命令拒绝再次指定或替换。请勿把该命令加入常规启动脚本。

总管理员拥有全部业务权限，可以管理普通管理员和维护专员。普通管理员仅可管理维护专员。注册、邀请和后台成员编辑均不能授予总管理员身份。个人资料和密码仍通过个人信息页自行修改，原有审核回避规则继续生效。

### 成员操作权限与审计

更新应用或任务进程前应用 [成员操作权限迁移](./migrations/0027_member_permissions.sql)、[审计记录追加保护](./migrations/0028_audit_append_only.sql)和[成员页面权限迁移](./migrations/0029_member_page_permissions.sql)。所有启用的员工可查看全部品牌的业务页面。管理员在「成员和角色管理」中按人设置维护专员可以执行的操作。系统读取历史页面授权时，将它曾限制的写入和导出动作折算到员工的有效操作权限，供管理员重新核对和保存。成员权限、角色和状态的编辑使用同一版本，避免两个管理员同时改动时静默覆盖。角色、状态或密码重置会撤销原有会话。

业务写入在事务提交前检查账号与操作权限。复制、Excel 导入和多行建档同时校验实际要创建及关联的对象。撤销权限后，原会话加载新权限，未完成的文件上传及二维码任务再次校验。发布、固定地址分配、历史链接登记、提前签发印刷码和正式删除使用管理员入口。已完成的公开快照、二维码地址及删除保护照常生效。

「业务操作日志」详情按记录展示前后值、变动来源和关联编号。只有管理员能访问成员与安全记录。成功的业务变更和审计事件一同写入，授权拒绝作为独立安全事件记录。历史未采集的值保留缺失状态，密码、令牌和高权限密钥不进入审计详情。数据库触发器拒绝常规更新、删除和清空审计表。具有数据库或表所有权的运维账号仍可变更数据库结构，正式部署应隔离迁移和应用的数据库权限，并将审计表纳入独立备份、保留和恢复演练。

#### 业务写入与审核留痕

员工成功登录时记录账号 ID、当时的显示名和登录时间。所有后台页面的业务新增、修改、删除均在业务事务内追加审计，记录人员、操作时间、对象、结果和可展示的前后值。批量操作保留对象或批量任务关联。列表、查询、预览和仅作校验的请求不产生业务变更记录。写入重试返回原结果时沿用原事件。

批次、型号二维码扫码页和品牌扫码页模板审核均执行以下规则。

1. 成功提交审核时追加一条记录，保存申请人的账号 ID、姓名、目标对象及审核单 ID。
2. 管理员同意或退回时追加另一条记录，按同一个审核单 ID 关联申请和冻结版本，同时保存原申请人、管理员、决定以及填写的原因。后台列表直接显示提交和处理说明。
3. 受版本校验、并发或权限拦截的请求按既有拒绝记录机制处理。已经成功提交或处理的审核重试只保留一次对应的成功记录。

扫码页正文、标题、排版和人工译文的日志显示变更前后值。批量资料交换的明细关联导入任务和行号，审核、发布及回滚事件关联对应的审核单和发布版本。

员工从业务入口或审核中心发起申请。应用 [0055 迁移](./migrations/0055_management_change_requests.sql) 和 [0056 迁移](./migrations/0056_management_request_guards.sql) 后，通过 `PBDMPS_MANAGEMENT_REQUEST_TYPES` 配置可发起的类型。品牌、域名和指定对象的删除在审批时校验并落实，安全、成员及文字申请由管理员在原入口办理并登记。 [管理变更申请与验收](../docs/管理变更申请与验收.md)

### 正式批次审核、发布与回滚

升级时先应用 [批次审核表](./migrations/0030_batch_reviews.sql) 和 [公开历史版本](./migrations/0031_batch_publication_history.sql)，再一并更新管理端、API、发布进程和公开 Nginx。正式审批默认启用。独立保留的紧急版环境可通过 `PBDMPS_PUBLICATION_REVIEW_REQUIRED=0` 继续使用管理员确认入口。

维护专员获得「提交批次审核」权限后，可以在批次发布预览确认资料和提交。提交冻结字段、公开显示设置、批次身份、模板及附件版本，待审批次暂停编辑。审核中心显示本轮送审内容和当前已核验公开版本的差异。未参与本轮编辑或提交的管理员可以批准或填写原因退回，审批结果和发布任务在同一事务登记。

发布进程通过品牌 HTTPS 入口核验候选页面和附件时使用单任务临时核验标识，正常访问继续读取原公开版本。核验通过后切换版本并回读正式地址，回读失败时恢复原公开指针。若前面另有 HTTPS 代理，需要转发 `X-Pbdmps-Release-Verify` 头并保留原 Host，对电池页及附件禁用代理缓存。公开版本历史由原发布记录回填；管理员可填写原因、选择已核验的历史版本恢复。回滚使用同一固定地址和新的发布序号，保留本轮审核、发布和回滚审计。

当前批次流程使用已配置的首发语言。完整的 25 语任务和品牌模板独立送审范围见 [开发规划](../docs/项目模块开发规划文档.md#p09)。

### 品牌扫码页模板历史

更新管理端和 API 前应用 [0042 品牌多模板迁移](./migrations/0042_named_brand_scan_templates.sql)。每个品牌都有一套可启用的系统默认模板。原有生效版本、草稿和历史归入「原品牌模板」，保留版本 ID、审核资料和二维码引用。

模板内容、启用和删除分别进入审核中心。内容送审可勾选通过后启用，由未参与本轮修改或提交的管理员一次处理。删除获批后归档，系统默认模板及正在使用的模板受保护。模板修订可从历史恢复为草稿，带 `If-Match` 并在需要时确认替换。新建二维码从当前生效版本复制排版，已有二维码继续使用各自保存的排版及固定地址。

升级到审核影响范围版本时应用 [0043 审核范围快照迁移](./migrations/0043_scan_template_review_impact.sql)。送审前预览当前范围，提交时重新核对并将范围与申请一起持久化。此前的审核记录显示「未记录」。字段、行及附件的排版按稳定标识匹配。可见性同时遵守资料公开开关，送审时从公开附件清单排除隐藏文件，已生成二维码的页面继续依各自版本发布。

H1 与浏览器标题可分别插入资料字段，例如 `产品资料 · {{battery_model}}`。支持品牌公开名称、品牌型号、工厂型号、电池名称、批次号、颜色和制造年月。缺少字段值或字段被隐藏时，该位置显示 `—`。品牌模板预览未选真实样本时使用演示数据。

在型号的扫码资料编辑器中可覆盖品牌标题默认值。新建批次和二维码时复制当时的默认设置。进入具体批次或二维码的「页面排版」，可分别覆盖 H1 和浏览器标题，或清空某一项以恢复其所继承的默认值。此前未继承排版的旧批次可在草稿中主动采用当前默认设置并预览。保存草稿后沿用原有送审、发布与历史回滚流程，发布快照记录当时使用的标题设置和资料。

### 已有员工账号切换为用户名

升级时先停止旧版管理 API，再应用 [用户名迁移](./migrations/0006_staff_usernames.sql) 并启动新版管理 API 和员工端。迁移按现有员工 ID 保留密码、会话与审计归属。旧邮箱 `@` 前的部分符合用户名规则、在历史账号中唯一且避开迁移保留格式时，会沿用为用户名。其他账号分配 `migrated-` 加原员工 UUID 去掉连字符后的 32 位十六进制字符。部署人员可在受控数据库内按员工 ID 核对 `app_users.username`，通过公司认可的渠道把用户名告知员工。

用户名区分于业务日志和界面使用的展示名。用户名去除首尾空白后统一为小写，允许 3–64 个英文字母、数字、点、下划线或连字符，以英文字母或数字开头。预先记录各员工的稳定 ID，方便从旧邮箱切换后核对账号和归属。

### 品牌配置与 Logo 草稿

[配置迁移](./migrations/0007_brand_configuration.sql)按稳定品牌代码给已有工作区补齐六品牌公开名称、官网、主色草稿以及候选域名。候选域名起始状态为待验证。迁移保留已有工作区的 UUID、代码和内部名称。新增工作区可以先无域名，品牌数量可继续增加。

在员工工作台选择品牌后维护工作区和品牌资料。管理员可保存内部名称和说明，管理员及获授权的维护专员可保存公开名称、官网、主色和 Logo 草稿。内部信息和公开草稿使用各自的版本，遇到版本冲突时重新读取最新内容后修改。品牌资料随后由批次首发流程确认，正式素材、域名及证书由甲方确认。Logo 接受 JPG、JPEG、PNG、WebP、GIF、BMP、TIFF、AVIF、ICO 和 SVG，单张至多 2 MiB、原始最长边至多 2048 像素。GIF、TIFF 和 AVIF 使用第一帧或第一页；PNG 和 WebP 须为静态图片。系统转换为最长边至多 512 像素的 PNG，通过员工入口鉴权预览。当前小型 Logo 文件由数据库备份覆盖，通用文件库接入后按历史草稿引用迁移。[工作区和草稿接口](../docs/项目接口API详细设计.md#32-品牌和网站绑定)

2026-12-03 已在本机开发库应用 0007，核对六个初始品牌、待验证域名和现有管理员。用独立 PostgreSQL、FastAPI 和前端浏览器会话验证新增无域名品牌、分别编辑两类资料、Logo 上传预览和移除、刷新恢复、并发冲突后重新加载。后端新增集成测试覆盖六品牌初始配置、幂等和审计、跨品牌 Logo 请求拒绝、旧草稿文件保留及无会话请求拒绝。

### 管理员与品牌工作台本机验证

2026-12-03 使用隔离 PostgreSQL 17 应用全部迁移和创建两名测试管理员。通过 Antdv 开发入口的两个独立 Chromium 上下文验证实际登录、会话独立、六品牌列表读取、选择与刷新恢复，以及退出后再次请求员工接口得到 401。第二个浏览器退出前仍可读取品牌列表。通过本机公开 Nginx 向品牌 Host 请求员工 API 返回 404。后端全量 62 项和前端单元测试 843 项通过，管理端通过类型检查和生产构建。正式验收时，在约定的 HTTPS 管理入口用两台获准员工电脑复测。

2026-12-03 在本机开发库应用 `0006_staff_usernames.sql`，核对员工表已使用 `username` 且已移除 `login_email`。用迁移前的密码在 Antdv 员工入口输入带空白和大写的用户名，拖动滑块后进入品牌工作台。登录和会话返回规范化用户名，通过页头退出后回到登录页，原会话返回 401，旧邮箱字段请求返回 422。隔离库覆盖同名账号分配及密码、会话和审计关联保留。后端全量 64 项、前端单元测试 843 项、管理端类型检查和生产构建均通过。

### 型号、颜色与批次建档

升级型号 Excel 导入前顺序应用[工厂型号选填迁移](./migrations/0021_optional_factory_model.sql)、[待建档批号迁移](./migrations/0022_model_import_batch.sql)和[颜色复用迁移](./migrations/0023_import_color_reuse.sql)。工作台提供[空白示例模板](../frontend/apps/web-antd/public/templates/欧盟电池法信息导入模板-空白版.xlsx)。竖表每张产品工作表填写一个型号，读取 A 至 C 列。5,000 行横表使用[批量资料导入导出](#批量资料导入导出)。

「型号管理 → 快速建档」使用[快速建档模板](../frontend/apps/web-antd/public/templates/型号快速建档模板.xlsx)。第 1 行横向排列「品牌」「品牌型号」「是否生成二维码」。第 2 行起每行填写一条，第 3 列选择「是」或「否」。填写说明位于第 4 行表格右侧。一次可处理 200 条。同一批上传中重复的品牌和型号保留第一次填写，后续重复项跳过。确认后按品牌和型号新建或复用型号，填写「是」时为该型号新增一张二维码和独立扫码页草稿。

- 工作台导入需要品牌和内部型号。Excel 未填写品牌时可在上传区指定默认品牌。同品牌同型号复用唯一匹配的启用记录。
- 「同时生成二维码」默认勾选。确认后，每张选中的产品工作表生成一张二维码及独立的扫码页草稿，使用本次 Excel 的电池资料。码图和固定地址可在工作台查看，扫码页通过编辑入口进入本环境的发布流程。
- 取消勾选时只建档型号。扫码页字段跳过校验和保存。实际批号、制造年月、生产颜色通过「批次管理」维护。
- 预检和确认使用相同的导入选项。确认时按品牌复核权限并在同一事务保存。同一确认请求可用原幂等键重试。未传导入选项的旧调用沿用原批次导入逻辑。见[解析测试](./tests/test_model_import_parser.py)和[导入测试](./tests/test_model_import.py)。

2026-12-03 在隔离 PostgreSQL 17 上应用 `0001`–`0008` 并运行全部 69 项后端测试。覆盖同品牌同型号的异色同批号、同色同月多批、跨品牌引用限制、源批号保真、创建幂等、并发版本冲突和操作审计。实际浏览器使用隔离数据建一个型号、两种颜色和三个批次，核对批号搜索、负责人、批次独立编辑和品牌切换。已在本机开发库应用 `0008`。

手动建档沿用品牌、型号颜色规格、年月和原始批号判重。上述跨月拦截仅适用于型号 Excel 导入。颜色规格的只读 `route_slug` 为 12 位小写字母和数字，新建时自动分配的 `color_key` 采用相同值。已有颜色标识和已分配地址保持不变。短路径启用进度见[批次二维码标准](../docs/批次二维码生成与验收标准.md#4-选型依据与实施状态)。[建档迁移](./migrations/0008_catalog_identity.sql) · [回归测试](./tests/test_catalog_entries.py) · [接口设计](../docs/项目接口API详细设计.md#33-型号颜色与批次)

应用 [0026 迁移](./migrations/0026_model_soft_deletion.sql) 后，管理员可删除无关联批次的型号。删除会归档型号及颜色，保留资料版本、共享附件和历史地址占位。已有批次须按批次流程处理，未公开且未出码的测试批次可单独删除。已删除型号从在用和归档列表中隐藏，同名型号重新建档或导入时使用新的记录 ID 和颜色短码。删除成功与受保护拦截都记入业务操作日志。

### 型号默认资料与批次草稿复用

在型号详情编辑默认基本资料，保存后的版本供以后建档。新建批次可按型号与颜色查看来源并带入资料，每批保留独立草稿及初次采用的来源版本。建档期间来源发生变化时需重新读取并核对，已手动输入或清空的字段可以继续保存。保存已有批次时校验该批次版本。此阶段复用现有内容对象和版本表，无需新增迁移。

2026-12-03 在隔离库运行全部 72 项后端测试，通过跨品牌关系、幂等、版本冲突、已有结构和附件版本引用复制等校验。浏览器用同一版默认资料建两批，修改第一批后第二批保留原值和来源版。测试建档期间默认资料由第 2 版更新到第 3 版，重读后保留了手填字段，并采用第 3 版的其他字段。实际文件上传和选用在 03.01–03.02 接续，原线上页由发布联调验证。[复用测试](./tests/test_draft_reuse.py) · [接口设计](../docs/项目接口API详细设计.md#33-型号颜色与批次)

### 首批批次多行录入

应用 `0009` 后，管理员可在品牌的批次列表进入「多行录入」。单次支持 100 行，先预检品牌、型号颜色、制造年月、原始批号和负责人，再明确确认保存。预检记录和逐行结果由发起人查看。全部通过后，服务端重新检查权限、批号和默认资料版本，在一个事务中生成独立草稿和审计记录。发生变更应重新预检。网络中断后，沿用原确认幂等键、预检版本与摘要可安全重试。

此表单通过现有 FastAPI 和 PostgreSQL 运行。CSV/XLSX 文件上传和完整资料往返走「型号管理 → 批量资料导入导出」。[表单迁移](./migrations/0009_bulk_intake.sql) · [批量回归测试](./tests/test_bulk_intake.py)

### 批量资料导入导出

应用迁移 `0046_bulk_exchange.sql` 后运行同版本 API 与 worker。型号和批次可下载空白或示例模板，按表头填写后上传 CSV 或 XLSX。完整资料包含型号、颜色、批次以及各二维码的独立草稿。完整 XLSX 由多张工作表组成，完整 CSV 从 ZIP 上传，包含同类 CSV 数据表及版本清单。请在 Excel 中将型号、色号和批号按文本保留。文件上限为 32 MiB，每个业务表最多 5,000 行。

预检列出工作表、实际行号和出错原因。更正源文件后重新上传。全部通过才可确认，worker 重新验证资料版本并用一笔事务写入草稿。更新已有二维码草稿时按记录 ID 匹配，继续使用该码的原地址。导入到另一实例时，关联资料通过业务键匹配，新建的二维码从目标实例分配地址。文件引用在目标实例重新校验品牌授权。

导出支持品牌、型号、制造年月和状态筛选。归档记录可导出留档，导入模式只操作在用记录及新草稿。已有译文可作为草稿资料随完整文件保存和回导。导入后沿用各对象的审核发布流程。

在「任务记录」查看进度、下载业务资料或错误清单。源文件、产物及错误明细保留七天，业务审计记录按原有规则保留。[前端入口](../frontend/README.md) · [批量交换回归](./tests/test_bulk_exchange.py)

2026-12-03 隔离 PostgreSQL 上通过全部 78 项后端测试。新增回归覆盖字段与重复检查、权限、重试、来源版本过期，以及在写入首行后发生数据库冲突时整批回滚。联调使用 100 行完成预检和保存，101 行返回 422。浏览器验证下载模板、手动选择型号和颜色、三行表格粘贴、重复与无效年月拦截、下载错误清单和返回修正，最终保存两条保留前导零的批次草稿，列表显示「尚未发布」。

### 批次固定地址

应用 `0010` 后，管理员可在批次详情分配固定地址。首次分配要求该品牌已启用一条完成 DNS、HTTPS 验证且证书尚有效的正式域名绑定。[短码迁移](./migrations/0024_batch_route_short_codes.sql)补齐已有批次的 12 位短码。首次占位使用颜色规格和批次的短码生成路径，登记域名及路径。已有 UUID 路径和公开快照继续提供访问。对同一批次重试返回已登记的地址。预留地址在详情显示为「已占位」，公开可访问状态由发布后的 HTTPS 核对确定。

六品牌初始域名为待验证。本机用隔离测试库检查地址分配，真实域名接通和公开发布按后续阶段实施。[路由迁移](./migrations/0010_batch_routes.sql) · [接口设计](../docs/项目接口API详细设计.md#batch-link-api)

2026-12-03 在隔离 PostgreSQL 上通过全部 82 项后端测试。新增回归覆盖待验证域名、并发重试、跨品牌和异色同批号隔离、批号修改及新发码域名切换。另核对过期证书无法用于新地址，以及数据库保护既有域名和路径。隔离浏览器完成确认分配及改名回读，批次详情仍显示「尚未发布」。[路由回归](./tests/test_batch_links.py)

### 历史二维码登记

应用 `0011` 后，管理员可从批次详情的「历史地址」录入旧码完整 HTTPS 地址、码样或交接清单引用，以及登记原因。批次需先分配主地址。旧码域名须属于同一品牌并通过有效的域名和证书验证。系统原样保存网址。同一路径若承载多个批次，登记时应根据码样确认区分批次的查询键。

旧地址归属只允许追加，地址登记、主路由版本及审计在一个事务中写入。遇到竞争时，界面保留录入内容并刷新版本，供管理员核对后重新提交。内部解析按 Host、路径及批次身份参数确定归属。真实旧码资料、公开页面接入和公网回扫仍待后续联合验收。[数据库迁移](./migrations/0011_legacy_qr_routes.sql) · [接口设计](../docs/项目接口API详细设计.md#batch-link-api) · [隔离库回归](./tests/test_legacy_qr_routes.py)

2026-12-03，88 项后端测试通过。隔离数据验证了旧网址原文保留、修改型号和颜色后的归属、同名批次重建、并发占址及历史登记的更新和删除保护。隔离浏览器验证了登记、回读及编辑版本过期后的恢复。

### 基础操作记录与测试批次删除

应用 `0012` 后，管理端可查询跨品牌业务操作记录。测试批次删除需管理员核对最新身份、填写原因并确认。量产、曾公开、已签发和已有旧码的批次受保护。成功删除释放批号的建档占用，原草稿和固定地址仍保留。实际发布和二维码导出的结果日志随对应入口写入。操作权限与日志范围见[成员操作权限与审计](#成员操作权限与审计)。[接口设计](../docs/项目接口API详细设计.md#33-型号颜色与批次) · [数据库迁移](./migrations/0012_audit_and_test_batch_deletion.sql) · [地址并发回归](./tests/test_batch_delete_concurrency.py)

2026-12-03 在隔离 PostgreSQL 通过全部 92 项后端测试。隔离浏览器验证了取消、删除、占位保护、日志筛选和详情，以及版本冲突后回读最新身份并重新确认。[删除与日志回归](./tests/test_batch_delete_and_audit.py)

### 基础文件库

所有启用员工可从全局文件库搜索、筛选和预览文件。获得上传权限的员工可点击多选或拖拽上传，按需填写品牌和型号标签。系统以文件名生成显示名称，并使用默认分类「其他资料」。上传完成后按 SHA-256 提示复用。品牌和型号标签用于筛选，可在文件详情修改。各品牌可选用库中的具体文件版本，文件详情提供版本列表、用途清单和各状态引用计数。

更换附件时，先在文件详情上传新版本，再到需要更新的扫码页、批次或模板选择该版本并送审。其他页面继续引用原版本。批量关联在文件库内选定品牌和多个批次，将附件追加到各批次草稿。报告或说明书也可保存外部 HTTPS 链接，外链由消费者浏览器打开。

品牌资料可从文件库选用 Logo 和 favicon、调整 Logo 宽度及跳转地址。发布任务冻结素材和附件版本，核验后由品牌域名提供公开入口。撤下某处引用后，其他有效引用仍可使用。文件或版本还有有效引用时会阻止回收。回收站可恢复，最终清理需管理员操作并达到配置的保留期。

#### 上传配置与现有附件兼容

应用 `0013` 后，管理员可上传 PDF、JPEG、PNG、WebP 或 GIF。浏览器按会话流式上传，worker 校验实收大小、SHA-256 与文件格式。校验通过后在管理端明确保存至文件库。物理存储按摘要复用，文件及版本按稳定 ID 访问。管理端下载和预览使用员工同源入口，支持 Range。图片校验限制单张最大 2500 万像素，PDF 检查文件头及末尾的交叉引用和结束标记。已发布的匿名附件入口另随公开发布接入。

应用 `0014` 后，员工从批次详情打开「编辑批次附件」，选择当前品牌有权使用的具体版本，调整名称、说明、顺序和展示状态后保存草稿。批次草稿保存时检查 ETag，在同一事务写入新修订、版本引用和审计。其他批次及此前的修订保留其各自引用。原件由文件库继续管理。[引用迁移](./migrations/0014_batch_attachment_references.sql) · [隔离库回归](./tests/test_batch_attachments.py)

### 发布前预览与确认

应用 `0015` 后，员工可从批次详情打开发布前预览，查看草稿、公开品牌样式、固定地址、附件以及发布检查。甲方确认首发语言后，在宿主机的 `backend/.env` 或 Compose 的 `docker/.env` 设置 `PBDMPS_EMERGENCY_PUBLICATION_LANGUAGES`。格式为品牌稳定代码到语言数组的 JSON 对象，例如测试配置 `{"charmast":["en"]}`。正式环境按甲方确认值填写，空对象保持确认入口停用。当前预览使用草稿原文，首发语言缺少实际资料时停止确认。

管理员确认量产草稿时填写原因并勾选资料已核对。服务端重新检查草稿和预览摘要、正式固定链接、HTTPS 核验记录、文件授权及存在性，再将确认、操作日志和构建任务一起提交。管理端展示排队、构建、失败和当前快照。失败后可在发布预览页重试；升级前已确认的记录由管理员在同一页发起首次构建。[发布确认迁移](./migrations/0015_emergency_publication_confirmations.sql) · [发布确认回归](./tests/test_batch_publication.py)

### 快照构建与切换

升级时应用数据库迁移，再启动同一版本的 API、Compose worker 和公开 Nginx。worker 读取确认时冻结的草稿、品牌配置和附件版本，在公开卷的独立发布目录构建 HTML 与文件清单。附件按 SHA-256 流式校验后共用一份公开副本。品牌固定地址只从当前快照取文件。同一附件位置更换内容后生成新的摘要地址，被替换的入口失效。历次产物保存在发布卷中，供后续保留与回滚逻辑使用。

构建期间旧页继续服务。Worker 再次检查域名、权限和附件授权后原子切换当前目录，并通过该批次的品牌 HTTPS 地址回读。默认页和已确认语言页逐字节比对快照摘要，每个附件和 Logo 分块校验长度、媒体类型及 SHA-256，同时检查公开响应的 `no-store`。核验通过后记录同一代数、确认人与草稿版本以及核验时间，员工界面显示已生效。线上核验期间消费者可能短暂读到候选内容。核验失败时恢复上一个已记录的快照，首次发布则撤回新快照。工作进程中断时由启动恢复流程按已提交的代数和回执对账，先恢复再重试。

管理员可在发布预览页重试失败的原任务，或核验升级前已经切换的既有版本。升级前的快照继续提供访问，只有 HTTPS 回读成功才认定生效。失败原因、核验项及 HTTP 状态可在发布预览查看，每次 HTTPS 核验结果写入业务操作日志。

生产回读默认使用 HTTPS 443 和系统 CA。隔离测试环境可在 worker 设置 `PBDMPS_PUBLICATION_VERIFY_HTTPS_PORT` 和 `PBDMPS_PUBLICATION_VERIFY_CA_FILE`，用只读挂载提供测试 CA，并让测试品牌主机名在测试网络内解析到启用 HTTPS 的 Nginx。回读始终校验证书主机名，且只请求确认记录里的固定品牌 Host 和路径。见[真实 Nginx 回归](./tests/test_publication_activation.py)。

公开卷的 `hosts/` 存放当前指针，`releases/` 存放构建产物，`objects/` 存放去重后的公开文件副本。Nginx 只读挂载该卷。不要用手工修改指针处理失败。备份发布卷时需要保留相对符号链接及归属关系。本机 FastAPI 可继续在 Windows 开发，发布 worker 通过 Linux Compose 运行，其卷需支持原子重命名和符号链接。当前实现使用同机共享卷，内网管理端与公网服务器分开部署时需接入跨机发布协议。[发布迁移](./migrations/0016_batch_publication_activation.sql) · [切换故障回归](./tests/test_publication_activation.py)

本机和 Compose worker 共用 `docker/volumes/pbdmps-api-1/files`。本地 API 以该宿主目录为默认文件根，可用 `PBDMPS_FILE_ROOT` 覆盖。Compose API 和 worker 将该目录绑定到 `/var/lib/pbdmps/files`。Linux 部署时先建立目录并赋给容器用户 UID/GID 10001，HTTPS 管理代理的请求体限额和超时按配置上限设置。Nginx 的公开页容器独立挂载发布目录。

默认单文件额度 100 MiB，文件库额度 100 GiB，分别由 `PBDMPS_MAX_FILE_BYTES` 和 `PBDMPS_FILE_CAPACITY_BYTES` 配置。上传前同时核对已登记物理用量与有效上传会话预留。上传会话有效 2 小时，单次流式请求限 8 分钟；本次传输受短时租约保护，失败可在同会话中重传。worker 定期清理过期、失败和已入库的临时文件。日常备份应把 PostgreSQL 与私有文件根保存在对应的恢复点。[文件库接口](../docs/项目接口API详细设计.md#61-文件库与上传) · [隔离库回归](./tests/test_file_library.py)

配置完整桶名 `PBDMPS_COS_BUCKET` 和地域 `PBDMPS_COS_REGION` 后，新上传会话将 COS 作为落盘位置。服务按 SHA-256 复用已登记的文件，并保留已有本地文件的存储类型。默认域名可通过 `PBDMPS_COS_ENDPOINT` 覆盖。Windows 开发直接读取当前用户的 `PBDMPS/COS/dev` 普通凭据，默认项目目录为 `pbdmps/test`。通过 `PBDMPS_COS_CREDENTIAL_FILE` 提供只读凭据文件的环境默认使用 `pbdmps/prod`。`PBDMPS_COS_PREFIX` 可显式指定各环境独立的目录。COS 的单次上传上限为 5 GiB，应用继续按配置的单文件额度及会话时限校验，客户端重试完整传输。更换凭据后重启读取它的应用进程。 [生产凭据约定](../docs/生产部署与运维手册.md#51-腾讯云-cos-生产凭据)

2026-12-03，94 项后端测试通过。隔离浏览器验证了 PDF 和 PNG 上传、校验后入库、刷新读取原件及按名称搜索。Compose 已应用迁移，确认任务进程能写入私有挂载。

开发队列和公开页时，可在项目根目录执行以下命令，将任务进程和 Nginx 一并启动。FastAPI 仍由本机 Python 进程提供。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app up -d --build db migrate worker public
```

### 本机挂载目录

下表使用默认 Compose 项目名 `pbdmps`，路径均相对于项目根目录。自定义项目名时，目录名中的项目前缀随之调整。数据库和发布文件在容器重建后仍留在工作目录。worker 和 Nginx 共享同一份公开文件，各自的挂载权限见下表。

| 宿主机目录 | 容器内位置 | 用途 |
|---|---|---|
| `docker/volumes/pbdmps-db-1/data/` | `db` 的 `/var/lib/postgresql/data` | PostgreSQL 17 的数据库集群，包括品牌数据、任务和迁移历史。 |
| `docker/volumes/pbdmps-worker-1/work/` | `worker` 的 `/var/lib/pbdmps/work` | 临时文件和批量任务的工作空间，由任务进程读写。 |
| `docker/volumes/pbdmps-api-1/files/` | `api` 和 `worker` 的 `/var/lib/pbdmps/files` | 私有库原件和上传暂存。开发期本机 FastAPI 可直接使用同一宿主目录。 |
| `docker/volumes/pbdmps-public-1/published/` | `worker` 和 `public` 的 `/srv/published` | worker 写入已发布文件，Nginx 只读提供页面。 |

首次在 Linux 宿主机准备目录时，将空的 `work` 和 `published` 目录的属主和属组设为 `10001:10001`。工作目录权限可设为 `0700`；公开目录及其公开子目录应允许 Nginx 的 UID 101 遍历，公开文件应允许其读取，通常分别使用 `0755` 和 `0644`。PostgreSQL 数据目录交给数据库镜像的入口程序设置属主和权限。运行数据已通过 `docker/.gitignore` 排除。

## 当前可运行的服务

| 服务 | 当前能力与数据边界 |
|---|---|
| `api` | 提供健康探针、管理员登录和退出、当前会话、品牌工作区与资料草稿、Logo、型号、颜色和批次建档。连接池按需建立，最多四个连接，闲置连接可回收。 |
| `db` | 保留既有品牌主键、唯一代码与创建时间，存储六品牌的初始草稿、候选域名、Logo、型号颜色、批次草稿和幂等记录。员工账号、会话、登录限流、审计、任务和迁移历史保存在同一个数据库。 |
| `worker` | 一个独立 Python 进程执行数据库与工作盘诊断、文件校验、暂存清理和快照构建。任务入队支持幂等键、失败退避重试和重启恢复。容器的临时文件写入挂载目录。 |
| `public` | Nginx 从只读挂载的发布目录按域名和固定批次路径提供已发布静态文件，支持语言选择和英语回退。员工 API、数据库和任务进程停机期间可继续读取已存在的页面。 |
| `migrate` | 部署时一次性运行。迁移完成后启动管理 API 和任务进程。三种 Python 入口使用同一镜像，生产镜像只安装运行依赖。 |

目前已接通批次建档、固定地址登记、文件库引用、确认发布、紧急版消费者页面、公开附件和二维码导出。首批正式 HTTPS 域名与量产码仍按[模块开发规划](../docs/项目模块开发规划文档.md)进行线上验收。发布目录初始为空，此时批次地址应返回 404。

## 全容器联调与部署

需要验证完整容器部署时，从项目根目录启用 `app` 配置。先停止占用同一端口的本机 API，让容器接管端口；若使用本地 worker，也先停止该进程。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app up -d --build
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app ps -a
Invoke-RestMethod -Uri 'http://127.0.0.1:3000/health/live'
Invoke-RestMethod -Uri 'http://127.0.0.1:3000/health/ready'
```

迁移容器应以 0 退出。存活探针返回 `{"status":"ok"}`。数据库品牌表可读时，就绪探针返回 200 和 `{"status":"ready"}`；连接失败、表缺失或访问权限不足时返回 503 和 `{"status":"unavailable"}`。响应包含服务端生成的 `X-Request-Id`。正常探针不写访问日志，失败请求记录状态和耗时。

| 环境项 | 设置位置和用途 |
|---|---|
| `POSTGRES_PASSWORD`、`POSTGRES_PORT` | Compose 初始化数据库应用账号，默认只向本机发布 5432。已有数据库的密码轮换需同步修改 PostgreSQL 角色和应用配置。 |
| `API_PORT`、`PUBLIC_PORT` | 私有管理 API 和公开 HTTP 源站的宿主机端口，分别默认绑定 `127.0.0.1:3000`、`127.0.0.1:8080`。远程管理通过员工 VPN 或受控网关接入。 |
| `DATABASE_URL`、`DIRECT_URL` | 原生运行读取数据库连接串。迁移优先使用可单独注入的 `DIRECT_URL`。Compose 默认从数据库密码构造内部连接串。旧连接串的 `schema=public` 兼容，特殊字符密码需要在 URL 中编码。 |
| `HOST`、`PORT`、`CORS_ORIGINS` | 原生 API 默认使用回环地址和 3000 端口。携带凭据的跨域请求需要精确的 HTTP(S) 来源白名单，以逗号分隔。同源部署可留空。 |
| `PBDMPS_AUTH_ORIGINS`、`FORWARDED_ALLOW_IPS` | 前者限制员工登录写入的 Origin，后者在 API 进程环境限制可设置协议和来源的管理网关。员工入口及代理地址由实际部署确定。 |
| `TMPDIR` | Compose 将 worker 的临时目录设为磁盘挂载点 `/var/lib/pbdmps/work`。批量任务在此分批处理，预留临时空间并在结束或失败后清理。 |

若宿主机已有其他服务占用 5432、3000 或 8080，在 `docker/.env` 中改用空闲的宿主机端口。原生开发的 `DATABASE_URL` 随 `POSTGRES_PORT` 一起调整；容器之间继续使用内部数据库地址。

### 公开域名与 HTTPS

已有 TLS 网关时，只将已验证的品牌域名转发到 8080，保留原始 `Host`。可以让同一个 Nginx 直接处理 HTTPS。准备签发给已启用品牌域名的证书，在 `docker/.env` 中给 `PUBLIC_TLS_DIRECTORY` 填写服务器上的证书目录绝对路径。目录内提供 `fullchain.pem` 和 `privkey.pem`，授权容器 UID 101 读取，私钥保存在仓库外。覆盖配置默认将宿主机 443 映射到该 Nginx 的 8443，可用 `PUBLIC_HTTPS_BIND`、`PUBLIC_HTTPS_PORT` 调整绑定。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml -f docker/docker-compose.tls.yaml --profile app up -d --build
```

上线前核对 DNS、证书名称、续签和重新加载。公开域名只连接 Nginx。管理端口通过约定员工网络访问，数据库保留在内部网络。各品牌资格与资料就绪后再开放对应域名。[域名映射](../docker/nginx/brand-hosts.map) · [HTTPS 部署覆盖](../docker/docker-compose.tls.yaml)

### 公开文件与语言

发布目录挂载在 `/srv/published`。管理端按员工入口部署，独立的 Compose `public` 服务按品牌域名直接读取该目录中的静态页面和附件。消费者模板与管理端代码使用同一仓库，随 worker 镜像交付。生产可由公开 Nginx 直接处理 TLS，已有 TLS 网关也可保留原始 Host 转发到公开 Nginx。扫码访问由公开服务完成，管理端 API、数据库或发布任务进程短时停机时仍可打开已发布资料。

有效批次路径形如 `/battery-info/m-{型号标识}/b-{批次标识}`。Nginx 从 `/srv/published/hosts/{品牌域名}/` 下该路径的当前快照读取 `index.html`。指定合法语言时读取同一快照对应的语言文件。目标语言缺失时优先回退已发布的英语，否则使用该快照默认语言，并保留 `fallback` 与扫码来源。未知域名、未发布批次、目录及内部清单返回 404。查询参数不会改变地址的品牌和批次归属。[公开入口配置](../docker/nginx/nginx.conf)

03.05 的消费者页展示冻结的品牌、批次身份、首发语言、基本资料及授权附件。PC 版沿用画板的页头、批次摘要和目录，预设资料与附件共用逐行样式。只发布一种语言时显示当前语言。页面仅有该批附件时才生成附件区、查看和下载入口。已切换的旧版继续由原地址提供，排队升级时已经完整构建的旧格式快照按原文件摘要验证。新的确认版本会使用新页面模板。完整一期的栏目数据、模板编辑和全部语言随相应模块接入。[消费者页模板](./app/modules/catalog/publication_page.py) · [构建回归](./tests/test_publication_page.py)

发布任务在同一磁盘卷构建所需语言与引用，再原子切换当前快照指针。更新资料后，出货二维码仍访问原路径。公开 Nginx 只提供当前快照中的附件入口。新快照的附件地址根据引用标识、文件版本、品牌授权和内容摘要生成。隐藏、替换或移除附件并成功切换后，已失去引用的旧地址返回 `404`，其他批次仍可通过自己的有效地址下载。历史快照、内部清单和物理文件键留在受控发布卷中。已发布的旧格式快照和已构建的待切换快照继续支持原有地址。

公开响应设置 `Cache-Control: no-store`，关闭源站文件描述符缓存及基于修改时间和 ETag 的缓存重验证。公网网关应保留原始 `Host` 和响应缓存头，对批次页、附件、语言跳转和 404 旁路缓存。PDF 和图片继续支持 Range 读取，路径不存在时返回 `404`。使用已有网关上线时，核对旧批次页和旧文件地址均无网关缓存条目。[公开配置](../docker/nginx/nginx.conf) · [真实源站回归](./tests/test_publication_activation.py)

### 型号二维码

「型号管理 → 编辑 → 二维码管理」按型号建码，颜色、实际批号和生产年月均可留空。固定地址采用 `https://{品牌域名}/battery-info/m-{型号 UUID 十六进制}?qr={随机值}`。数据库先登记完整地址，之后生成及下载均使用该地址。型号重命名后可在原码上继续预览和发布，删除后撤下页面并保留地址占用。需要重发时使用「新建二维码」。

每条二维码独立复制型号资料或品牌模板。同品牌沿用公开页样式。新建后弹出的预览展示码图、固定地址和扫码页，支持下载 PNG 或 SVG。员工通过「编辑扫码页」维护资料和提交发布。正式模式下逐码送审，冻结资料和附件，仅本轮未参与编辑和提交的管理员可批准或退回。批准后工作进程通过品牌 HTTPS 核验候选、原子切换并回读，失败恢复上一发布版。紧急模式可由管理员确认发布。已登记的正式域名可用于提前出码，公开发布仍依赖正确的域名和 TLS 接入。

「型号管理 → 二维码管理」与「链接与二维码」共用型号二维码记录。两处都可勾选一张或多张码，一键导出 ZIP。包内包含 PNG、SVG、CSV 和 XLSX，清单列依次为品牌、品牌型号、二维码、完整 URL、PNG 文件、SVG 文件。XLSX 在二维码列嵌入 PNG，CSV 的同列记录对应的 PNG 文件名。导出核验逐张独立解码两种码图并比对固定 URL。

批次在现有型号的「批次管理」内一次建档一条或多条。每条可独立选择零至多个现有颜色，也可在表单内补建该型号的颜色。批号和生产年月可留空。已有批次码沿用登记的地址与归属。

### 批次二维码导出

新码参数、历史长链接处理和量产放行步骤见[批次二维码生成与验收标准](../docs/批次二维码生成与验收标准.md)。下文记录当前导出流程。

应用 `0018` 后，管理员从「链接与二维码」选择已通过发布核验的生产批次。后台任务读取永久地址及固定入口参数，单批生成 PNG 和 SVG，批量每次最多 1,000 个批次。每份码图有 SHA-256 与独立解码结论，任务对小批逐一回读页面，大批按品牌抽查，优先覆盖不同颜色。版本、权限或实测内容变化会让作业失败，失败任务保留逐批错误供重新导出。

批量下载 `qr-export.zip` 后，根目录包含沿用原文件名的 PNG 和 SVG、UTF-8 清单 `manifest.csv`、原值核验记录 `verification.json` 和 Excel 清单 `manifest.xlsx`。Excel 每批一行，「二维码」列嵌入该批已核验的 PNG，实际批号按文本写入，保留前导零。Excel 仅随 ZIP 交付，原有单码和 CSV 下载接口保持不变。

应用 [0025 迁移](./migrations/0025_qr_preprint.sql) 后，管理员可确认登记的正式子域名，提前生成和批量导出量产批次的印刷码。系统保存固定地址并逐张核验码图，以 `PREPRINT-` 文件名和线上待核验状态区分此批产物。正式环境完成预印后记录 `preprinted_at`，正式签发与线上核验时间仍由发布和正式导出流程记录。旧地址保护同时覆盖提前印刷的批次。

使用相同版本的 API 与 Compose worker，双方通过现有私有文件卷读写 `qr-exports/`。任务成功后发起人可在 7 天内鉴权下载，下载时复核批次发布状态及文件摘要。作业重试复用稳定批次地址，正式首发时间仅记录一次。测试 CA 或非默认核验端口需要 API 与 worker 同时设置，对应产物会加 `TEST-` 标记并保留正式签发字段。验证二维码与签发的区别、接口和证据见[开发规划](../docs/项目模块开发规划文档.md#p04)与[隔离库回归](./tests/test_qr_exports.py)。

## 调试 worker 与运行测试

诊断及文件校验可本机直接调试 worker。存在待处理发布任务时使用 Linux Compose worker。若容器 worker 已启动，先在项目根目录执行 `docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app stop worker`。进入 `backend` 后，在独立的终端运行以下命令，使用与容器相同的宿主机工作目录。

```powershell
$workerPath = New-Item -ItemType Directory -Force -Path '../docker/volumes/pbdmps-worker-1/work'
$env:TMPDIR = $workerPath.FullName
.\.venv\Scripts\python.exe -m app.worker
```

在另一个终端的 `backend` 目录中可运行诊断和测试。任务排队期间可再次运行状态查询。

```powershell
$jobId = .\.venv\Scripts\python.exe -m app.worker enqueue-check
.\.venv\Scripts\python.exe -m app.worker status $jobId
.\.venv\Scripts\python.exe -m pytest -q
```

完整数据库集成测试需在运行 pytest 前将 `TEST_DATABASE_URL` 指向具有 `CREATEDB` 权限的隔离 PostgreSQL 测试实例。测试会创建并清理专属临时数据库。未设置该变量时只运行无需真实数据库的测试。依赖范围在 [pyproject.toml](./pyproject.toml) 中维护，生产和开发测试对应两份锁定清单。升级依赖时在 `backend` 中重新解析并执行全套测试。

```powershell
uv pip compile pyproject.toml --universal --python-version 3.13 --no-annotate --no-header --output-file requirements.txt
uv pip compile pyproject.toml --group test --constraint requirements.txt --universal --python-version 3.13 --no-annotate --no-header --output-file requirements-test.txt
```

新版二维码全流程在 Linux 容器中运行 `python -m pytest -q tests/test_model_qr_release_acceptance.py`。除 `TEST_DATABASE_URL` 外，将 `PBDMPS_TEST_PUBLIC_ROOT` 指向测试进程和 Nginx 共用的临时发布卷，并配置 `PBDMPS_TEST_PUBLIC_ORIGIN` 为隔离网络中的 Nginx 容器地址、`PBDMPS_TEST_PUBLIC_HTTPS_PORT` 为测试 HTTPS 端口、`PBDMPS_TEST_PUBLIC_CA` 为本地测试证书文件。Charmast 与 Veger 的扫码域名须在测试网络内解析到该 Nginx，测试证书涵盖这两个域名。用例使用合成的 25 语资料和 PDF，核验并发审批、证书校验失败、幂等重试、固定地址回滚、审核撤下及跨品牌隔离。六品牌正式域名、生产证书和真实资料按甲方 §8 联合验收。 [外包开发需求与验收标准](../docs/外包开发需求与验收标准-最新版.md)

## 旧库升级与运行保障

1. 升级前备份数据库和实际存在的发布文件，保留可恢复的上个版本。沿用当前 Compose 项目名、数据库账号和端口，核对三个工作目录挂载与备份范围。
2. [迁移程序](./app/migrate.py)验证既有 `brand_workspaces` 的关键结构，保留品牌 UUID、唯一代码、名称和时间。旧 Prisma 迁移表和 pg-boss 历史可继续保留。新版本记录 SQL 文件名和校验和，重复部署自动跳过已应用版本，失败整次回滚。原仓库的 pg-boss 没有业务处理器。自行增设过处理器的环境应先排空或明确迁移未完成任务。
3. [后台任务](./app/worker.py)可与业务事务一起入队。重试同一业务请求时传稳定的幂等键，重复提交会得到原任务 ID。处理器的数据库改动与成功状态一起提交；外部翻译、对象存储或文件发布还需按任务或版本 ID 去重。默认一次执行一项任务，收到停止信号后等待当前处理完成，意外中断由新 worker 按剩余尝试次数恢复。
4. 日志按容器轮转。公开日志记录品牌、路径、语言、时间、请求来源标记和浏览器标识。正式接入报表时按保留期限持续汇总；使用 CDN 时采集边缘命中的访问，从已验证的来源获取地区。备份应覆盖数据库、权限、固定路由、文件版本和公开快照，并实际演练恢复。
5. 生产容量验收要同时观察扫码响应 P95、后台保存耗时、任务等待时间、可用内存和临时磁盘峰值。业务接入后以 5,000 行 CSV/XLSX 导入和 1,000 个批次二维码导出测试，PNG 和 SVG 渲染结果均独立解码核对。完整业务压测、第三方存储和正式品牌域名验收另需真实环境与资料。

迁移、API 和 worker 的运行日志可从项目根目录查看。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app logs --tail 100 migrate api worker public
```

### 迁移旧命名卷

从原有三份命名卷迁移的机器，须在首次用新挂载启动数据库之前操作。新安装可跳过本节。在维护窗口停止本机 API 和任务进程，将数据库与文件备份到独立位置。先停止容器中的应用，记录数据库集群标识、品牌数、任务数与已应用的迁移数，再让 PostgreSQL 正常退出。以下命令均从项目根目录运行。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app stop api worker public
$inventory = 'SELECT system_identifier, (SELECT count(*) FROM brand_workspaces) AS brands, (SELECT count(*) FROM background_jobs) AS jobs, (SELECT count(*) FROM pbdmps_migrations) AS migrations FROM pg_control_system()'
docker compose --env-file docker/.env -f docker/docker-compose.yaml exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d pbdmps -c $inventory
docker compose --env-file docker/.env -f docker/docker-compose.yaml stop db
docker compose --env-file docker/.env -f docker/docker-compose.yaml --profile app ps -a
```

一次性[迁移配置](../docker/migrate-volumes.yaml)以只读方式挂载旧的 `pbdmps_postgres-data`、`pbdmps_worker-work` 和 `pbdmps_published-pages`。它检查 PostgreSQL 17 和目标空目录，保留文件属性进行冷复制，并逐个目录比较内容。旧环境使用自定义项目名时，要为两个 Compose 配置传入相同的原项目名。

```powershell
docker compose --env-file docker/.env -f docker/docker-compose.yaml -f docker/migrate-volumes.yaml --profile app run --rm --no-deps -T copy-data
if ($LASTEXITCODE -ne 0) { throw '旧卷尚未完整迁移，暂缓启动新挂载。' }
docker compose --env-file docker/.env -f docker/docker-compose.yaml up -d --wait db
docker compose --env-file docker/.env -f docker/docker-compose.yaml exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d pbdmps -c $inventory
```

核对两次查询结果，抽查已有公开文件的哈希。启动本机 API 并确认 `/health/ready` 返回 `ready`。保留原卷作为切换时点的回退副本。若须回退，先停止新实例，备份并处理切换后产生的写入，然后用原 Compose 配置和原命名卷启动。

## 本次换栈的验证记录

2026-12-02 在隔离环境执行。HTTP、配置、迁移与任务共 24 项自动测试通过，数据库测试使用 PostgreSQL 17。用旧版 SQL 创建品牌表后写入测试品牌，连续迁移两次，保留 UUID、代码、名称、创建时间、旧迁移历史和旧队列记录。断开数据库后，同一 API 进程的就绪状态从 200 转为 503，恢复连接后回到 200，存活探针持续返回 200。

Compose 测试验证六个域名在相同批次路径上各自返回对应品牌、缺译回退、历史路径隔离和整批目录切换及回滚。停止管理 API、worker 和数据库后，公开服务器仍能读取已发布测试页。直接 HTTPS 模式使用本地测试证书验证了证书链和主机名，管理路径及未知域名均返回 404。

静态读取并发测试使用 Windows Docker Desktop / WSL2、本机回环 HTTP、一个限制为 1 vCPU 和 128 MiB 的 Nginx 容器及 32 KiB 测试页。32 个客户端各预热一次后复用连接，共发起 2,048 次 GET，所有响应均为 200 且内容一致，用时 8.51 秒，完整响应 P95 为 176 毫秒。该记录只覆盖本地静态路径；欧洲网络、真实附件及批量业务的混合负载仍按前述生产验收方式实测。
