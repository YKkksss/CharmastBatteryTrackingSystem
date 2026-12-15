# 项目接口 API 详细设计

本文约定本项目一套系统、六品牌共用后台的 HTTP 接口，供 FastAPI、Vue Vben Admin 工作台、Nginx 公开源站、测试和运维联调。原稿明确的紧急版、完整一期和选配范围分别标注。健康检查、统一错误响应和员工登录阶段的 A01、A02、A04、A05、G01 已实现。其余业务接口和发布接收协议按设计契约随各模块落地。

需求以甲方 v1.5 为准。页面和用户操作见模块规划，字段和约束见表设计，实施顺序及完成证据在开发规划登记。[甲方需求原稿](./外包开发需求与验收标准-最新版.md) · [项目模块规划](./项目模块规划文档.md) · [数据库表设计](./数据库表设计文档.md) · [开发规划](./项目模块开发规划文档.md)

## 1. 接口分区与现状

| 分区 | URL 和调用方 | 状态与部署边界 |
| --- | --- | --- |
| FastAPI 技术探针 | 内部 `/health/live`、`/health/ready`，每条支持 GET、HEAD | 已实现。存活为 200 和 `{"status":"ok"}`。可读品牌和会话结构时就绪为 200 和 `{"status":"ready"}`，不可用为 503 和 `{"status":"unavailable"}`。HEAD 保留状态及响应头，正文为空。 |
| 员工管理端 | 受控管理入口，同源 `/api/v1/…` | 已支持管理员开户、登录、退出、查询当前会话和品牌工作区。开发 Vite 转发 /api，正式环境的管理入口可经受控 IP 与端口转发 FastAPI。 |
| 公开读 | 经验证的品牌 HTTPS 域名，`/battery-info/{model_key}/{batch_key}` 及公开文件 | 独立 Nginx 按 Host、批次路径和当前快照提供获准页面及附件。真实域名验收随 03.07、04.01 接续。 |
| 内网投递发布 | 管理后台 worker 主动出站，访问受限发布接收服务 | 拟新增，仅发布服务之间使用。内网与公开端同机时可复用同一清单校验与切换逻辑，通过本机受控接收端或进程入口执行。 |
| 前端开发模拟 | `/api/auth/login`、`/api/auth/refresh`、`/api/auth/logout`、`/api/auth/codes`、`/api/user/info`、`/api/menu/all` | 仅开发模拟服务，使用临时口令及前端模板的 Bearer 令牌逻辑。切换真实 API 时按第 2 节适配。 |

**设计清单共 176 个方法与路径组合。** 155 个为紧急版、完整一期或其运维所需，21 个属于独立选配。此计数另计当前已实现的两个健康检查路径，GET、HEAD 均已支持。共享接口供多个流程复用，按同一路径及方法计一次。

业务模块可在 FastAPI 内按领域拆分 router、请求/响应模型和事务服务。实现每个路由时，为其声明响应模型、权限、状态码和稳定的 operation_id，建议沿用本文件编号作为前缀。受控开发、测试环境可生成接口规范供联调，员工探针保留现有路径，品牌公开站仅提供本设计的公开路由。[现有 FastAPI 入口](../backend/app/main.py) · [开发模拟接口](../frontend/apps/backend-mock/api/)

| 规划模块 | 接口索引 |
| --- | --- |
| M01 员工入口、账号与审计 | §3.1 A01–A23 |
| M02 品牌与网站绑定 | §3.2 G01–G13、§7 P06–P07 |
| M03 型号、颜色与批次 | §3.3 D01–D13 |
| M04 资料与字段编辑 | §4 C01–C08 |
| M05 统一文件库 | §6.1 F01–F25 |
| M06 品牌模板、预览与受影响批次 | §4 C01–C09、§5 W13 |
| M07 翻译与人工校对 | §4 T01–T08 |
| M08 审核、发布与回滚 | §5 W01–W13、§7 S01–S06 |
| M09 公开批次页、附件与 SEO | §7 P01–P07 |
| M10 固定链接与二维码 | §6.2 Q01–Q05、Q02A、Q03A |
| M11 批量交换与任务 | §6.3 B01–B08、J01–J02 |
| M12 访问统计和运行提醒 | §8 O01–O16 |
| M13 运维、教程与交接 | §1 健康探针、§8 O17–O21 |
| M14 选配扩展 | §9 E01–E21 |

## 2. 管理端通用契约

### 2.1 鉴权与数据边界

- `staff` 代表启用的 `admin` 或 `editor`。**紧急版只开管理员能力**，交付完整一期后关闭紧急确认发布入口。完整一期所有启用员工可读取六品牌业务资料，写入按角色及状态判定。负责人用于分工和通知。
- 管理站正式登录使用 HTTPS 同源请求及服务器生成的高熵不透明会话 Cookie。服务端只保存令牌摘要，Cookie 使用 `HttpOnly`、`Secure`、`SameSite=Lax`、主机专属范围和 `Path=/api/v1`。浏览器内存仅保留当前用户、界面能力及 CSRF 值。管理页面刷新通过会话接口恢复登录状态。开发使用同源转发，生产 Cookie 属性交给员工管理入口落实。
- `GET /api/v1/auth/csrf` 返回短时 CSRF 值。登录前与主机专属预会话绑定，登录后与有效会话绑定。管理端 POST、PATCH、PUT、DELETE 发送 `X-CSRF-Token`，校验同源 Origin 及绑定状态。登录或退出后前端重新领取与当前身份绑定的 CSRF 值。CSRF GET 签发预会话凭证，业务 GET、HEAD 不执行资料变更。
- FastAPI 按角色、账号启用状态、会话权限版本及对象关系授权。测试需覆盖停用或降级之后的旧会话、已排队任务、并发判权和交付物下载。前端菜单的能力码供界面展示，所有业务 API 仍独立判定。服务凭据用各自入口，公开页凭 Host 和发布映射访问。
- 业务管理 API 用 UUID 识别员工、品牌、型号、批次、资料版本及文件。查询依照路径逐级核对归属。有效员工传递跨品牌错配或跨批次版本，返回 404，避免以单个资源 ID 越过路径的身份链。所有员工可切换到正确品牌的管理上下文访问该品牌数据。
- 前端 `VITE_GLOB_API_URL` 使用 `/api/v1`。登录 store、路由守卫和请求拦截器通过 `GET /auth/session` 取得用户和能力码，验证会话并显示员工菜单。开发代理也使用该接口。后端始终以自身授权为准。[Vben 请求适配](../frontend/apps/web-antd/src/api/request.ts) · [登录 store](../frontend/apps/web-antd/src/store/auth.ts)

### 2.2 JSON、分页和二进制

管理 JSON 使用 UTF-8，字段采用 snake_case。时间点返回 ISO 8601 UTC，制造年月为 `YYYY-MM`，品牌代码、实际批号、型号、证书编号和测量单位保留原值。精确数值用十进制字符串和独立单位。新写接口拒绝未知写入字段，`PATCH` 省略表示保持原值，`null` 只用于允许清空的字段。布尔和数值的 `false` 与 `0` 有独立含义。

~~~http
HTTP/1.1 200 OK
Content-Type: application/json
X-Request-Id: d16968de-30b3-4e10-bb69-850388d71d6c
ETag: "7"

{"code":0,"data":{"id":"cbbfe44a-01d0-42c8-aaa8-41bc4c62e55d","version":7},"request_id":"d16968de-30b3-4e10-bb69-850388d71d6c"}
~~~

- 表内成功响应字段描述 `data` 的内容。创建同步资源返回 201 并提供 `Location`，更新一般返回 200 和新版本，204 无响应体。公开 HTML、文件、204、304、既有探针和独立发布协议按各自格式响应。
- 列表默认 `page=1&page_size=20`，列表 `data={items,page,page_size,total}`。通用支持每页 10、20、50、100，端点的特定限制优先。排序默认按更新时间及 UUID 兜底，`sort` 只接受该列表声明的字段，减号表示降序。多值筛选使用重复查询参数，搜索词 `q` 为普通文本。
- API 不在 JSON 里传整份 PDF、图片、公开批次页的 HTML 或 ZIP。上传可走受控单流或限时对象存储授权，下载由鉴权端返回流、合规 Range 或按端点批准的短时跳转。文件名经过清理，服务端显式设置类型和 `Content-Disposition`。
- 异步受理为 202，数据为 `{job_id,resource_id,status}`，`status=queued` 表示受理，`Location: /api/v1/jobs/{job_id}` 指向进度。模板影响多个批次时 resource_id 指同一领域操作，作业结果返回各批次发布 ID 与可查询链接。前端按 `Retry-After` 或本地退避轮询，最终看领域结果和发布回执。

### 2.3 并发、幂等与审计

- 可编辑详情响应携带强 `ETag`，例如 `"7"`。端点要求时，写请求携带上次读取的 `If-Match` 原值。缺少返回 428，已过期返回 412 并给出 `current_version` 或当前可见 ETag；审核、提交流程已进入终态时返回 409 可读状态。服务端在事务内以预期版本或行锁再次核对。
- 文档标注幂等的命令必须带 `Idempotency-Key`。键按员工或服务身份、操作、资源路径划定范围，对请求体、相关文件摘要及有意义的请求参数做指纹。同键同指纹返回原操作或同一作业引用，同键异指纹 409。资源路径本身已构成唯一业务键的首次占位（如 Q02A）不另要求幂等键，重试按品牌和批次路径读取原结果。首次执行先鉴权，同键重放也重新鉴权，禁止向失权员工吐出历史作业或下载地址。审批、发布、发码等持久性操作还有数据库唯一键和状态守卫。
- 保存业务记录、参与人、状态变更、审计和必要的入队记录在同一事务内完成。外部发布、翻译、文件同步及码包生成用持久任务，外部结果带请求关联标识及确认回执。每次重试应核对资源、真实主体及其当时的期望版本。
- `X-Request-Id` 由服务端生成，`request_id` 返回同值。所有变更记录实际人员、品牌、对象、变更和结果。凭据、一次性口令、临时签名、私有路径和个人秘密不进入审计详情。业务日志供全部启用员工查看；安全凭据相关事件仅向有权管理员暴露脱敏信息。

### 2.4 错误响应

~~~json
{
  "code": "VALIDATION_FAILED",
  "message": "请核对制造年月",
  "details": {"fields": [{"path": "/manufacture_month", "code": "YEAR_MONTH_REQUIRED"}]},
  "request_id": "d16968de-30b3-4e10-bb69-850388d71d6c"
}
~~~

| HTTP | 机器可读错误码示例 | 客户端处理 |
| --- | --- | --- |
| 400 | BAD_REQUEST、IDEMPOTENCY_KEY_REQUIRED | 核对编码、请求头或参数格式。 |
| 401 | SESSION_REQUIRED、SESSION_EXPIRED、INVALID_CREDENTIALS | 登录页提示凭据无效；已登录页面回到登录流程。 |
| 403 | ACCESS_DENIED、CSRF_INVALID、SELF_REVIEW_FORBIDDEN | 禁止当前动作，提示权限或换独立审核员。 |
| 404 | RESOURCE_NOT_FOUND | 检查入口和品牌、型号、批次的归属关系。 |
| 405 | METHOD_NOT_ALLOWED | 按 `Allow` 核对这个资源支持的方法。 |
| 409 | STATE_CONFLICT、IDEMPOTENCY_CONFLICT、BATCH_DUPLICATE、ROUTE_PROTECTED、PUBLIC_DOMAIN_NOT_VERIFIED、BATCH_ROUTE_CONFLICT、BATCH_ROUTE_REQUIRED、LEGACY_DOMAIN_NOT_VERIFIED、LEGACY_ROUTE_CONFLICT | 显示当前业务状态，刷新或修正请求。 |
| 412 / 428 | VERSION_MISMATCH / PRECONDITION_REQUIRED | 重新读资源并比较，保留员工尚未保存的修改。 |
| 410 | ARTIFACT_EXPIRED | 提示产物已过保留期，可按当前权限重新创建导出。 |
| 413 / 415 / 416 | FILE_TOO_LARGE / UNSUPPORTED_MEDIA_TYPE / INVALID_RANGE | 提示容量、格式或下载范围。 |
| 422 | VALIDATION_FAILED | 根据 details.fields 指示字段、草稿行键、原导入行号或语言。 |
| 429 / 503 | RATE_LIMITED / SERVICE_UNAVAILABLE | 使用 Retry-After；异步流程查原操作，继续使用相同幂等键。 |
| 500 | INTERNAL_ERROR | 向维护人员提供请求 ID。前端保留尚未保存的表单数据。 |

业务模块在边界层可用 `ApiError(status_code, code, message, details=..., headers=...)` 传递可公开错误，沿用以上结构。请求校验只返回公开字段的 JSON Pointer 和稳定错误类型。无法安全识别的路径回退到已知父级，根路径用空字符串。服务端的意外错误日志保留异常类型与调用位置，凭请求 ID 对应前端报错。健康检查的既有响应仍按 §1。

未注册的公开路径返回 404，公开错误页仅输出消费者应见的提示。接口文档内的主机、ID 与编号均为示例。[统一错误基础实现](../backend/app/errors.py)

## 3. 登录、品牌与批次建档

本节覆盖 M01–M03，依据原稿 §0、§2、§4、§5.1、§5.4 和 §9.1。接口表的“紧急”表示该操作为首批后台需要，“一期”表示完整版提供。紧急环境里的 staff 仅包括管理员。其余章节沿用相同写法。

### 3.1 员工账号、会话与多因素

`UserSummary` 返回 `id, username, display_name, role, status`，管理员账号管理额外返回 `created_at, updated_at, version, mfa_enabled`。`SessionView` 返回 `id, created_at, last_seen_at, expires_at, current` 和经整理的设备标签。个人会话详情另含 `user, capabilities, mfa_verified_at`。能力码示例为 `catalog.read`、`draft.edit`、`review.decide`、`team.manage`。审核详情的本人资格仍按具体申请计算。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| A01 | GET | `/api/v1/auth/csrf` | 受控入口访客 / 紧急 | 有会话则带 Cookie | 200 `csrf_token,expires_at`。按当前会话或短时预会话签发，`Cache-Control: no-store`。 |
| A02a | POST | `/api/v1/auth/question` | 登录访客 | `purpose` 取 email 或 password，校验 CSRF。 | 返回一次性算术题，密码方式另含临时公钥。 |
| A02b | POST | `/api/v1/auth/login` | 登录访客 | `username,encrypted_password,question,answer`，支持用户名或邮箱，校验 CSRF。正式入口使用 HTTPS。 | 200，设会话 Cookie，返回 `step=authenticated,user,expires_at`。 |
| A02c | POST | `/api/v1/auth/email-login/request` | 登录访客 | `email,question,answer`，校验 CSRF。 | 受理后返回 `challenge,expires_at,resend_after`，60 秒冷却。 |
| A02d | POST | `/api/v1/auth/email-login/verify` | 登录访客 | `email,challenge,code`，校验 CSRF。 | 校验邮箱、浏览器及登录专用验证码，成功响应同 A02b。 |
| A03 | POST | `/api/v1/auth/mfa/verify` | 持当前挑战 / 一期 | `challenge_id,method,code`，method 为 `totp` 或 `recovery_code` | 200 `step=authenticated,user,expires_at` 并设会话 Cookie。挑战核销、OTP 防重放与会话签发在同一事务。 |
| A04 | GET | `/api/v1/auth/session` | staff / 紧急 | 会话 Cookie | 200 当前 `SessionView`、用户和能力码，包含 `user.username`。 |
| A05 | POST | `/api/v1/auth/logout` | 当前或已过期会话 / 紧急 | 无业务体；携有效 Cookie 时校验 CSRF | 204。撤销当前会话并清除 Cookie，可重复退出。 |
| A06 | GET | `/api/v1/me/sessions` | staff / 一期 | 支持分页 | 200 本人设备会话，含 current 标志。 |
| A07 | DELETE | `/api/v1/me/sessions/{session_id}` | staff 本人 / 一期 | 路径 ID | 204，撤销该设备会话；目标为当前会话时清除对应 Cookie。 |
| A08 | POST | `/api/v1/auth/password-reset` | 受控入口访客 / 一期 | `username`，规范化后按目标和来源限频 | 204 统一确认接受。有效账号通过甲方确认的受控渠道收到一次性凭证。 |
| A09 | POST | `/api/v1/auth/password-reset/complete` | 持找回凭证 / 一期 | `token,password` | 204，核销后更新密码并使旧会话失效。 |
| A10 | POST | `/api/v1/auth/invitations/accept` | 持邀请凭证 / 一期 | `token,password` | 204，开户凭证核销并激活账号，员工随后正式登录。 |
| A11 | POST | `/api/v1/me/mfa/enrollments` | 登录管理员 / 一期 | 当前密码；已启用 MFA 时做现有因素验证 | 201 `factor_id,provisioning_uri,expires_at`。供个人绑定录入，一次性显示，禁止缓存或记录。同一人只允许一个待确认的绑定。 |
| A12 | POST | `/api/v1/me/mfa/enrollments/{factor_id}/confirm` | 登录管理员本人 / 一期 | `code` | 200 `enabled,recovery_codes`。恢复码一次生成、一次展示。新因素完成验证后才替换旧因素。 |
| A13 | DELETE | `/api/v1/me/mfa/factors/{factor_id}` | 登录管理员本人 / 一期 | 最近再次认证的会话 | 204，依据公司 MFA 策略停用因素、失效恢复码并留痕。 |
| A14 | GET | `/api/v1/team/users` | admin / 一期 | `q,role,status`，分页 | 200 员工管理列表。支持按规范化用户名精确查找及按展示名检索。 |
| A15 | POST | `/api/v1/team/users` | admin | `username,password,role`，角色可省略，默认 `editor` | 201 成员记录并立即启用，展示名取规范化后的用户名。 |
| A16 | GET | `/api/v1/team/users/{user_id}` | admin / 一期 | 路径 ID | 200 员工详情及 ETag。 |
| A17 | PATCH | `/api/v1/team/users/{user_id}` | admin / 一期 | `display_name,role,status` 部分更新，If-Match | 200 用户及新版本。升降级或停用使旧会话失效；保留最后一名有效管理员。 |
| A18 | POST | `/api/v1/team/users/{user_id}/resend-invitation` | admin / 一期 | 幂等键，目标为 invited | 204，替换邀请凭证、发起通知，旧邀请失效。 |
| A19 | GET | `/api/v1/team/users/{user_id}/sessions` | admin / 一期 | 分页 | 200 员工有效会话列表，返回脱敏设备信息。 |
| A20 | DELETE | `/api/v1/team/users/{user_id}/sessions/{session_id}` | admin / 一期 | 路径归属核对 | 204，立即撤销目标会话并审计。 |
| A21 | GET | `/api/v1/staff-options` | staff / 紧急 | `q,page,page_size` | 200 负责人选项 `id,display_name,status`；新增分工只允许有效员工。 |
| A22 | GET | `/api/v1/audit-events` | staff / 紧急 | 可按 `brand_id,actor_id,object_kind,object_id,action,outcome,from,to` 筛选，`actor_id_contains` 和 `object_id_contains` 支持 ID 片段。默认第 1 页、20 条，支持 10、20、50、100 条。 | 200 `{items,total,page,page_size}`，按发生时间降序和 ID 升序。摘要含 `id,occurred_at,actor,brand_id,object,action,outcome`。 |
| A23 | GET | `/api/v1/audit-events/{event_id}` | staff / 紧急 | 路径 ID | 200 摘要及 `reason,correlation_id`。安全日志或未知 ID 均返回 404。 |
| A24 | POST | `/api/v1/me/password` | staff 本人 | `current_password,new_password` | 204，校验原密码后更新密码、撤销旧会话并清除会话 Cookie。 |

A14 和 A15 的成员项包括 `id,username,display_name,role,status,created_at,updated_at`。A15 和 A24 采用现有的密码散列与会话权限校验，开户和改密登记安全审计。密码只在受控后台入口提交。

已启用员工可查看全部品牌的业务页面，写入、导出和审核由各接口按具体操作授权。成员授权接口继续返回 `pages` 和 `available_pages` 供历史客户端读取。新版客户端保存 `permissions,version`。历史客户端仍传入 `pages` 时，服务端将其用于收敛本次操作权限，员工仍可读取全品牌业务页面。

A22/A23 根据有效员工会话授权并默认跨品牌查询。管理员和维护专员均可在账号启用后登录。`actor_id` 和 `object_id` 用于精确筛选，`actor_id_contains` 和 `object_id_contains` 匹配不区分大小写的 ID 片段。`from` 包含下界，`to` 排除上界，时间参数须带时区，响应时间为 UTC。`actor` 为 `{id,kind,name}`，显示名取写入事件时的快照。`object` 为 `{kind,id}`。02.08 读取品牌维护、型号颜色批次新增与修改、首批多行录入、地址占位、历史登记和测试批次删除。两种查询共用业务动作范围，排除登录、退出和开户，原始变更 JSON 留在服务端。实际发布与二维码导出接入后登记各自结果。更完整的脱敏差异、审核与防篡改留存见 05.10。

初始管理员通过受控部署命令的 `--username` 参数建立并记录审计。新增账号、重置密码和自行改密时，新密码须为 12–30 个字符。已设置的密码仍可用于登录和验证当前密码。用户名先去除首尾空白再转小写，长度为 3–64 个字符，以英文字母或数字开头，只允许英文字母、数字、点、下划线和连字符。规范化用户名在管理系统内唯一。新会话自登录起 7 天到期，会话 Cookie 的 `Max-Age` 为 604800 秒。已签发的会话按其记录的时间到期。CSRF 值有效期最长 10 分钟。登录限流按全局、来源和规范化用户名分桶，错误密码、未知或停用账号使用一致的外部提示。[开户与会话联调](../backend/README.md#本机开发)

邀请和密码找回的身份核实方式、收件人定位方式及凭证交付渠道由甲方确认。登录使用用户名，一期恢复流程使用渠道所需的独立联系信息。MFA 挑战仅存短时摘要，与员工、权限版本及预会话绑定，过期、成功或达尝试次数后失效。该短时挑战的存储随一期认证迁移明确。启用 MFA 后只有完整认证才签发正式会话。邀请、密码找回、MFA、数据库和存储凭证应从持久业务日志排除。员工调岗或离职后，角色变化以数据库即时生效。

### 3.2 品牌和网站绑定

`Brand` 返回 `id,code,internal_name,description,status,public_name,draft_logo_file_id,primary_domain,default_template_subject_id,version,updated_at`。G01 与 G03 同时返回 `planned_domain,domain_state`，分别表示候选域名和验证状态，无候选时均为空。`primary_domain` 仅在域名完成验证并启用新路由后返回。`public_name` 是已生效的消费者展示名称，首发前为空。品牌卡片通过 `draft_logo_file_id` 和 G17 预览当前草稿的 Logo，无图时显示品牌缩写。品牌资料草稿使用独立版本。G14–G17 维护品牌模板中的公开名称、官网跳转、主色和 Logo。favicon、H1/title、Home 和其余样式随第 4 节完整模板交付。工作区未绑定域名也可以维护草稿。

`Domain` 返回 `id,brand_id,host,platform,official_site_url,state,active_for_new_routes,dns_verified_at,tls_verified_at,tls_expires_at,last_checked_at,last_error,version`。版本可由持久版本或原子比较的并发字段提供。展示和错误信息不含验证凭据。平台请求值为 `shopify,wordpress,custom`，界面分别显示 Shopify、WordPress、自建站。六品牌初始化登记甲方给出的候选主机名和官网，平台待甲方确认时为空，状态为 `pending`。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| G01 | GET | `/api/v1/brands` | staff / 紧急 | `q,status`、分页 | 200 Brand 列表。返回全部可见品牌，包含未绑定域名工作区。 |
| G02 | POST | `/api/v1/brands` | admin / 紧急 | `code,internal_name,description`，幂等键 | 201 Brand，初始化本品牌默认模板的内容对象。品牌代码跨工作区唯一。 |
| G03 | GET | `/api/v1/brands/{brand_id}` | staff / 紧急 | 路径 ID | 200 Brand 及 ETag，包含首发需要的域名和模板简况。 |
| G04 | PATCH | `/api/v1/brands/{brand_id}` | admin / 一期；紧急可维护内部名称和说明 | `internal_name,description,status`，If-Match；归档需 `reason` | 200 Brand，内部更名不更新消费者内容。归档前检查已出货、已分配路由和业务引用，保持可读映射。 |
| G05 | GET | `/api/v1/brand-domains` | staff / 紧急 | `brand_id,host,platform,state`，分页 | 200 六品牌域名集中列表，返回 Domain 与品牌代码。 |
| G06 | POST | `/api/v1/brands/{brand_id}/domains` | admin / 紧急 | `host,platform,official_site_url`，幂等键 | 201 待验证 Domain。主机名归一化后全系统唯一。 |
| G07 | GET | `/api/v1/brands/{brand_id}/domains/{domain_id}` | staff / 紧急 | 路径 ID | 200 Domain 及 ETag，区分 DNS、HTTPS 和最近失败。 |
| G08 | PATCH | `/api/v1/brands/{brand_id}/domains/{domain_id}` | admin / 紧急 | `platform,official_site_url,active_for_new_routes`，If-Match | 200 Domain。启用新发码前完成验证；每品牌最多一个新发码域名。已有 URL 的域名、归属保持固定。 |
| G09 | POST | `/api/v1/brands/{brand_id}/domains/{domain_id}/verify` | admin / 紧急 | 幂等键，If-Match | 202 域名校验作业。核对实际 DNS、品牌入口和 HTTPS；失败写明原因。 |
| G10 | POST | `/api/v1/admin-change-requests` | staff / 一期 | `request_type,reason` 及对应对象和变更内容，`Idempotency-Key` | 201 待审核。品牌新增传 `brand`，品牌编辑传 `brand_id,changes`，品牌删除传 `brand_id`。人工落实类型传 `target_label,proposed_description`，可附 `brand_id,current_description`。 |
| G11 | GET | `/api/v1/admin-change-requests` | staff / 一期 | `brand_id,request_type,state`，分页 | 200 申请列表及 `enabled_types`。发起人查看自身申请，管理员可看全部。 |
| G12 | GET | `/api/v1/admin-change-requests/{request_id}` | 发起人或 admin / 一期 | 路径 ID | 200 申请正文、当前状态、目标版本、处理人和结果，带 ETag。 |
| G13 | POST | `/api/v1/admin-change-requests/{request_id}/decision` | admin / 一期 | `decision,note`，`If-Match` | 200，非申请人管理员同意或拒绝。品牌变更复核对象版本并执行，其他类型转入待落实。拒绝时须填写意见。 |
| G14 | GET | `/api/v1/brands/{brand_id}/profile-draft` | staff / 紧急 | 路径品牌 UUID | 200 `BrandProfileDraft` 及强 `ETag`。 |
| G15 | PATCH | `/api/v1/brands/{brand_id}/profile-draft` | admin / 紧急 | `If-Match`，传入 `public_name,official_website_url,primary_color,logo_file_id` 中拟修改的字段 | 200 `BrandProfileDraft` 及当前强 `ETag`。保存到品牌模板草稿。使用已有 Logo 时校验文件属于当前品牌。 |
| G16 | PUT | `/api/v1/brands/{brand_id}/profile-draft/logo` | admin / 紧急 | `If-Match`。请求正文为原始图片字节，`Content-Type` 使用下列任一支持类型 | 200 `BrandProfileDraft` 及当前强 `ETag`。校验、转换图片并将 Logo 关联写到品牌模板草稿。 |
| G17 | GET | `/api/v1/brands/{brand_id}/profile-draft/logo-files/{file_id}` | staff / 紧急 | 路径品牌和文件 UUID | 200 `image/png`，`Cache-Control: private, no-store`。无该品牌对应文件返回 404。 |
| G18 | POST | `/api/v1/brands/settings` | admin / 紧急 | `code,description,profile`，可选 `internal_name,logo`，`Idempotency-Key` | 201 Brand。原子新建工作区及首版资料草稿。省略 `internal_name` 时取本次 `profile.public_name` 作为独立初始值。 |
| G19 | PUT | `/api/v1/brands/{brand_id}/settings` | admin / 紧急 | `workspace_version,profile_version,description,profile`，可选 `internal_name,logo` | 200 Brand。任一版本冲突返回 412 且整次修改回滚。省略 `internal_name` 时保留既有后台名称。 |
| G20 | DELETE | `/api/v1/brands/{brand_id}` | admin | 路径品牌 UUID，`If-Match` 匹配工作区版本 | 200 `{id,deleted:true}`。逻辑删除品牌并移出后台品牌列表，保留原有记录及审计。版本过期返回 412，受发布或扫码地址保护返回 409 `BRAND_DELETE_PROTECTED`。 |
| G21 | POST | `/api/v1/admin-change-requests/{request_id}/apply` | admin / 一期 | `note`，`If-Match` | 200 已落实。管理员通过相应维护入口执行后，登记待落实申请的结果和说明。 |

`BrandProfileDraft` 返回 `public_name,official_website_url,primary_color,logo_file_id,version`。G14 返回的强 `ETag` 属于品牌模板草稿，G03 的强 `ETag` 属于工作区信息。G15 和 G16 使用草稿版本。保存草稿前检查权限及版本，旧版本请求按 412 返回当前版本。官网使用 HTTPS 地址，主色用 `#RRGGBB`，charmast 的公开名称固定为全小写。品牌资料写入保留原有模板其余字段，实际变更追加草稿版本并记录审计。公开版随后由发布流程从确认的版本构建。

G20 以甲方 §5.1、§5.4、§5.6 的删除保护与审计要求为依据。普通品牌删除需管理员确认，服务端在事务中重新核对当前状态与受保护的域名、发布和扫码地址记录。删除后保留品牌标识、工作区资料与历史引用，对象仍可关联到业务日志中的 `brand_delete` 事件。

G16 接受 `image/jpeg`（JPG、JPEG）、`image/png`、`image/webp`、`image/gif`、`image/bmp`、`image/tiff`、`image/avif`、`image/x-icon` 和 `image/svg+xml`。兼容 `image/jpg`、`image/pjpeg`、`image/x-ms-bmp` 和 `image/vnd.microsoft.icon`。单张至多 2 MiB，最长边至多 2048 像素。服务端识别真实图片格式，GIF、TIFF 和 AVIF 取首帧或第一页，PNG 和 WebP 保持静态要求。SVG 使用自包含矢量图，校验后栅格化。所有格式统一转换为去除元数据、支持透明通道、最长边不超过 512 像素的 PNG。同一品牌相同规范化图片复用文件 ID。无权限、超大、类型不支持和尺寸超限分别按 403、413、415 和 422 返回。图片由后台内部入口预览。

「品牌资料」表单从 G03、G14 读取两组版本，保存使用 G18 或 G19。`profile.public_name` 必填，官网和主色可先留空。新 Logo 通过 `logo` 的 `content_type` 与 `data` 提交，`data` 为不带 URL 前缀的 Base64 图片，解码后最多 2 MiB，沿用 G16 的格式、尺寸、规范化和去重规则。移除 Logo 时提交 `profile.logo_file_id: null`。工作区、草稿、素材引用及审计在同一事务内提交。公开生效版本由发布流程更新。

02.02 交付 G01–G04 的紧急版工作区功能及 G14–G17。归档保护按 05.05 交付。六品牌候选域名通过 G01/G03 查阅，域名维护和实际校验按 05.03 交付。带真实域名、Logo 与公开资料的正式发布结果按 03、04 阶段验收。

验证域名及附件外链时仅访问获准的公开目标；限制协议、网络目的地、跳转、超时和响应大小，过滤私网与保留地址。停用发新码的域名继续保留旧二维码入口。紧急环境由管理员在受控部署配置为每个品牌登记甲方确认的首发语言范围，W03 从该配置读取并冻结，完整一期依 T01 的必需语言清单校验。域名和证书到期监测见第 8 节。

### 3.3 型号、颜色与批次

D01–D12 的建档、查询和在用记录编辑已进入 02.03 实现。GET `/api/v1/catalog/owners` 为员工提供分页的有效负责人选项，支持 `q,page,page_size`，条目只含 `id,display_name`。型号和颜色的显示名称独立于稳定键。列表使用统一分页，批次按绑定的颜色变体得到真实型号和品牌。

`Model` 返回 `id,brand_id,model_key,factory_model,brand_model,status,default_subject_id,updated_at,updated_by,version`。颜色 `Variant` 返回 `id,brand_id,model_id,color_key,color_name,status,default_subject_id,updated_at,updated_by,version`。型号或颜色当前维护值可供后台使用，发布页按获批快照更新。

`Batch` 返回 `id,brand_id,model_id,variant_id,batch_code,manufacture_month,usage_class,owner,status,content_subject_id,route,published_state,updated_at,updated_by,version`。`route` 未分配时为 `null`，02.06 首占后为 `{id,url,state}`，其中 `url` 即 `canonical_url`，`state` 最初为 `reserved`；`published_state` 在该阶段仍为 `unpublished`。批次详情可附最新审批和发布记录 ID，历史记录入口在第 5 节。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| D01 | GET | `/api/v1/brands/{brand_id}/models` | staff / 紧急 | `q,status,sort,page,page_size` | 200 Model 列表，可按工厂或品牌型号搜索。 |
| D01A | GET | `/api/v1/catalog/models` | staff / 紧急 | `q,status,sort,page,page_size` | 200 全部品牌的 Model 列表，统一排序和分页。与 D01 都返回 `brand_id,brand_code,brand_name`，支持按工厂型号、品牌型号、颜色搜索。 |
| D02 | POST | `/api/v1/brands/{brand_id}/models` | staff / 紧急 | 必填 `brand_model`，可选 `factory_model`、`model_key`、同品牌 `product_template_id` 和 `color_names`，幂等键 | 201 Model。选用模板时复制独立的型号扫码资料草稿，提交颜色时在同一事务中建立型号和颜色。 |
| D03 | GET | `/api/v1/brands/{brand_id}/models/{model_id}` | staff / 紧急 | 路径 ID | 200 Model 及 ETag，附颜色数量和默认资料 ID。 |
| D04 | PATCH | `/api/v1/brands/{brand_id}/models/{model_id}` | staff / 紧急；归档 admin | `factory_model,brand_model,status`，If-Match，归档理由 | 200 Model。保持 `model_key`，展示变更纳入待审资料；归档复核经营及路由保护。 |
| D04A | DELETE | `/api/v1/brands/{brand_id}/models/{model_id}` | admin | 型号路径 ID，If-Match 使用型号版本。 | 204 软删型号并归档颜色。仍有关联批次时返回 409 `MODEL_DELETE_PROTECTED`，详情包含批次数与保护原因。 |
| D05 | GET | `/api/v1/brands/{brand_id}/models/{model_id}/variants` | staff / 紧急 | `q,status`、分页 | 200 Variant 列表。 |
| D06 | POST | `/api/v1/brands/{brand_id}/models/{model_id}/variants` | staff / 紧急 | `color_name`，可选稳定 `color_key`，幂等键 | 201 Variant；同型号内 color_key 唯一。 |
| D07 | GET | `/api/v1/brands/{brand_id}/models/{model_id}/variants/{variant_id}` | staff / 紧急 | 核对品牌和型号关系 | 200 Variant 及 ETag。 |
| D08 | PATCH | `/api/v1/brands/{brand_id}/models/{model_id}/variants/{variant_id}` | staff / 紧急；归档 admin | `color_name,status`，If-Match，归档理由 | 200 Variant，展示名变更随审批后生效，固定路由维持绑定。 |
| D09 | GET | `/api/v1/brands/{brand_id}/batches` | staff / 紧急 | `q,model_id,variant_id,month_from,month_to,owner_id,unassigned,usage_class,status,published_state,publication_job_state,draft_state,sort,page,page_size` | 200 Batch 列表，型号与颜色筛选须匹配；每页 10、20、50、100 条。条目中的 `route` 为 `{id,url,state}` 或 `null`。`publication_job_state` 按最近任务筛 `publishing` 或 `failed`。 |
| D09A | GET | `/api/v1/catalog/batches` | staff / 紧急 | 同 D09。型号和颜色可用全局唯一的 UUID，指定两者时颜色须属于该型号。 | 200 全部品牌的 Batch 列表，统一排序和分页，支持按批号、工厂型号、品牌型号、颜色搜索。每条记录的 `brand_id` 为其所属品牌。删除的测试批次不参与查询和统计。 |
| D10 | POST | `/api/v1/brands/{brand_id}/batches` | staff / 紧急 | `variant_id,batch_code,manufacture_month,usage_class`，可选 `owner_id,basic_info,expected_source_revision_id`，幂等键 | 201 Batch。服务端取真实型号、品牌，从选定的模板或默认资料形成独立草稿。 |
| D11 | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}` | staff / 紧急 | 路径 ID | 200 Batch、草稿 ID、固定地址摘要 `{id,url,state}` 或 `null`、当前公开状态和 ETag。首次通过 Q02A 占位后批次聚合 `version` 加一，ETag 随新版本返回。 |
| D12 | PATCH | `/api/v1/brands/{brand_id}/batches/{batch_id}` | staff / 紧急；归档 admin | `owner_id,batch_code,manufacture_month,usage_class,status`，If-Match；受保护改动需理由 | 200 Batch 及新版本。分工元数据可独立更新；影响公开结果的改动进入草稿并登记操作者。存在待审轮时拒绝影响已冻结内容的修改。 |
| D13A | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/delete-test` | admin / 紧急 | 批次 ID。打开确认窗口时读取。 | 200 `{eligible,blocker,has_reserved_address,version,batch}`，附确认视图的强 ETag。 |
| D13 | POST | `/api/v1/brands/{brand_id}/batches/{batch_id}/delete-test` | admin / 紧急 | D13A 的 `If-Match`、`Idempotency-Key`、CSRF，JSON `{confirm_delete:true,reason}`。 | 204，原批次标为 `deleted_test` 并保留草稿、修订和地址占位。 |
| D14 | GET | `/api/v1/brands/{brand_id}/models/{model_id}/default-basics` | staff / 紧急 | 路径 ID | 200 型号基本默认资料，含工作稿版本及已经采用的版本，ETag 为工作稿版本。 |
| D15 | PATCH | `/api/v1/brands/{brand_id}/models/{model_id}/default-basics` | staff / 紧急 | `basic_info`，If-Match 使用 D14 的版本 | 200 更新后的默认资料。紧急版保存后供以后建档复制。 |
| D16 | GET | `/api/v1/brands/{brand_id}/models/{model_id}/variants/{variant_id}/batch-defaults` | staff / 紧急 | 核对同品牌及型号、颜色关系 | 200 `basic_info,source`，预览该颜色新建批次时采用的来源。 |

工作台调用 `GET /api/v1/dashboard/summary`，需有效员工会话，返回 `brands[]`，每项包含品牌 `id,code,internal_name` 与批次数 `effective,publishing,failed`。生效按当前已通过核验的版本计算，发布中与失败按最新确认对应的任务计算，与 D09 的相应筛选一致。一个批次可以已有生效版本，同时最近一次发布失败。最近动态沿用 A22，按总览所选品牌筛选。

产品标识和实际批号按文本处理。研发候选唯一范围为品牌、颜色变体、制造年月、原始批号，最终范围由甲方真实样本确认后作为数据库约束。实际批号保持原样。首次固定地址由 02.06 的管理员占位请求读取型号颜色短码与批次短码生成并登记，D09/D11 读取 `{id,url,state}`；未登记为 `null`，登记后 `state=reserved`、`published_state=unpublished`。颜色身份通过变体及独立的批次路径明确。已出货对象的品牌、型号、颜色归属受保护。原入口、别名及试用地址占位的管理见第 6 节。并发创建撞车返回 409 `BATCH_DUPLICATE`，错误详情只返回该员工有权限读的冲突项目。[批次身份与永久地址数据字典](./批次身份与永久地址数据字典.md)

D10/D12/D15 可接收 `basic_info`，其中 `product_name,battery_category,chemistry,rated_voltage,rated_capacity,nominal_energy,approximate_weight,manufacture_location,country_of_origin` 各为最多 300 字符的文本，可附单位。D10 先复制默认资料，再覆盖本次明确提交的字段。省略的字段继承来源，显式 `null` 或空文本清除该项。D12 省略 `basic_info` 时保留草稿，提交该对象替换上述简版文本项，`owner_id=null` 清除分工。D15 的工作稿版本独立于型号身份编辑版本。

D13A 的 `batch` 含 `{brand_name,brand_model,color_name,manufacture_month,batch_code,usage_class,canonical_url}`。确认版本由品牌、型号、颜色与批次四个版本组成。D13 锁定这些记录后重新核对实际保护状态。量产批次、曾公开、已签发二维码或已登记历史码的保护原因依次为 `production_batch`、`published_batch`、`issued_qr`、`legacy_address`。返回 409 `BATCH_DELETE_PROTECTED` 并写入 `blocked` 日志。确认字段须为布尔真，理由去除首尾空白后为 1–500 字符。版本过期返回 412，弹窗刷新确认视图、保留理由，并要求再次勾选。归档品牌沿用只读限制。

首次成功追加 `batch_delete_test` 审计。相同操作者在同品牌同批次使用相同幂等键和理由时重放 204。同键更改理由返回 409 `IDEMPOTENCY_CONFLICT`。跨品牌、未知批次和已删批次的新操作返回 404。已分配的未使用路径保留为 `tombstone`，同名重建会获得新批次 ID 和路径。

D14、D15 返回 `subject_id,basic_info,version,adopted_revision_id,adopted_version`。D16 与批次响应的 `source` 为 `{kind,revision_id,version}` 或 `null`，按 §4.1 的来源顺序选择。D10 可传预览得到的 `expected_source_revision_id`。显式 `null` 表示预览时无采用来源，省略该字段的既有调用继续采用当前来源。来源已变化时返回 409 `DEFAULT_SOURCE_CHANGED`，重新读取后可再提交。批次保存保留初次采用的版本信息与已有附件版本引用，受控文件选择在 03.01–03.02 接通。当前草稿为 `draft`、公开状态为 `unpublished`；固定地址由 02.06 的 Q02A 登记，线上状态仍由 03.05 及后续发布提供。

~~~http
POST /api/v1/brands/0587a032-28ab-4c73-86aa-0c1b4141985e/batches
Content-Type: application/json
X-CSRF-Token: example
Idempotency-Key: 09a93ce7-3f3b-4f05-9b6d-f4e487953501

{"variant_id":"f54e9bab-0ad9-4b3d-b00c-2023a1198f52","batch_code":"0011-02","manufacture_month":"2026-11","usage_class":"production"}
~~~

响应 201，`data.id` 供管理端路由使用，`data.content_subject_id` 供进入资料编辑页，`route=null`、`published_state=unpublished` 表示尚未登记固定地址或完成正式发布。完成 Q02A 后 `route={id,url,state}` 且 `state=reserved`，但 `published_state` 仍为 `unpublished`，此时没有公开页面或二维码。相同按钮提交可以用同一幂等键取回同一批次。

## 4. 资料、模板与翻译

覆盖 M04、M06、M07，依据甲方 §5.2、§5.3、§5.5、§5.8、§9.2。持久化由 §4「内容、译文、审核与公开版本」中的 `content_subjects`、`content_revisions`、`revision_file_refs`、`supported_locales`、`translation_values`、`translation_tasks`、`translation_providers` 支撑。以下为拟实施业务接口。[模块规划](./项目模块规划文档.md) · [数据库表设计](./数据库表设计文档.md#approval-data)

### 4.1 内容对象、草稿与预览

#### 产品资料模板与统一编辑器的已实现接口

以下管理接口均经 `/api/v1` 且要求员工会话。`{brand}` 为品牌 ID，`{model}`、`{batch}` 和 `{template}` 分别为型号、批次和模板 ID。

| 方法 | 路径 | 契约 |
| --- | --- | --- |
| GET | `/catalog/content-layout` | 读取摘要、01–12 栏字段及可重复条目定义。 |
| GET | `/catalog/product-templates` | 按模板名称或说明跨品牌搜索及分页。结果包含每项的 `brand_id`。 |
| GET / POST | `/brands/{brand}/product-templates` | 按品牌分页搜索或创建模板。创建需 `Idempotency-Key`。 |
| GET / PUT | `/brands/{brand}/product-templates/{template}` | 读取或保存模板版本。保存需 `If-Match`。 |
| PUT | `/brands/{brand}/models/{model}/product-template` | 设置初始资料模板，`template_id` 为 `null` 时取消绑定。仅接受同品牌模板，使用型号版本的 `If-Match`。 |
| GET / PUT | `/brands/{brand}/models/{model}/draft/content` | 读取或保存型号扫码资料，返回草稿及 `model`、`source`、`has_saved_content`。首次可从绑定的产品模板带入初值。`has_saved_content` 表示型号已保存独立的扫码资料。以型号草稿版本 `If-Match` 保存。可附带 `model_identity` 的 `brand_model`、`factory_model` 和型号 `version`，同事务保存；只改型号时传 `save_content: false`，保留原资料来源。 |
| POST | `/brands/{brand}/models/{model}/draft/content-preview` | 用提交的资料渲染内部预览，返回 `html`。优先采用 `model_identity` 里的拟改品牌型号和工厂型号，省略时读取已保存的型号。批号、颜色及制造年月使用空占位。 |
| GET | `/brands/{brand}/models/{model}/scan-page-preview` | 读取已保存的型号资料并按消费者页面版式返回完整 `html`。预览保留可见栏目，用字段名与占位符展示空字段，遵循保存的显隐及移除配置。型号级预览省略具体批次身份。 |
| POST | `/brands/{brand}/models/{model}/copy` | 复制型号、颜色和资料至同品牌的新可编辑型号。需要 `Idempotency-Key`，成功返回 201 及新型号资料。独立生成型号与颜色标识，引用原资料的文件版本。批次、链接与发布历史归属原型号。 |
| POST | `/models/import-preview` | 以 multipart 的 `files` 提交工作簿，可选 `fallback_brand_id`。逐工作表匹配启用的品牌代码、内部名称或公开名称（含草稿）；未填品牌时使用默认品牌。每项返回实际 `brand_id,brand_name,brand_source`。全部归入同一品牌时返回顶层 `brand_id`。 |
| POST | `/models/import` | 接收 `Idempotency-Key` 与 `{items,fallback_brand_id?}`。每项传回归属 `brand_id` 及表内 `brand_hint`，后端重新判定品牌。所有项通过后在同一事务中导入，结果逐项返回 `brand_id` 和原有建档字段。 |
| POST | `/brands/{brand}/models/import-preview` | 以 multipart 的 `files` 字段提交 `.xlsx`，可附同品牌 `template_id`。按甲方样表读取 A 至 C 列，核对表内品牌。返回各条 `items` 的来源 `filename,sheet,row`、合并后的资料与附件、提示及错误。选用模板时另返回 `template` 的 `id,name,version` 和各条的 `template_revision_id`。 |
| POST | `/brands/{brand}/models/import-validate` | 接收待确认的 `items`，复核品牌、型号、颜色匹配、批号、资料和所用的 `template_revision_id`，按来源返回问题。 |
| POST | `/brands/{brand}/models/import` | 接收确认后的 `items` 和 `Idempotency-Key`。同一事务中新增或复用型号和颜色、按颜色建立量产批次草稿。逐项返回来源、`model_id`、`reused_model`、`batch_number`、`manufacture_month` 和按颜色顺序排列的 `batch_ids`。没有批次时返回空数组。 |
| GET / PUT | `/brands/{brand}/batches/{batch}/draft/content` | 读取或保存整份批次草稿。以草稿版本 `If-Match` 同事务保存字段和引用。 |
| POST | `/brands/{brand}/batches/{batch}/draft/content-preview` | 用提交的未保存资料渲染本项目消费者页面，返回 `html`。 |
| POST | `/brands/{brand}/product-template-preview` | 用模板资料和样例身份渲染内部预览。 |

编辑记录包含 `locale`、`basic_info`、`content` 和 `attachments`。`content` 存储各栏显隐、字段、稳定明细标识、排序、自定义栏目及可选的 `removed_sections`。后者记录已删除的预设栏目，旧草稿省略该字段时仍保留完整预设。附件引用同品牌授权的文件版本，产品图和符号图需为图片，符合性声明文件需为 PDF。隐藏栏目保留草稿资料。删除栏目会同步移出排序及当前草稿的栏目字段，通过编辑器删除时也会移除该栏的草稿附件引用。

**型号 Excel 竖表** · 每张产品工作表读取 A 至 C 列。源表须填写内部型号 `brand_model`。全局导入支持 `fallback_brand_id`，仅用于表内 `brand_hint` 为空的工作表。表内填写品牌时按原值匹配，需要唯一的启用品牌。品牌路径接口继续校验表内品牌和路径品牌一致。二维码链接不导入，填写时提示历史链接另行登记。完整的 5,000 行横表导入另见 §6.3。

**颜色与批次校验** · 可选的「本批次生产颜色」按 `/`、`／` 或 `、` 切分，例如 `黑色/白色/蓝色`。去除首尾空白、忽略空段，以 Unicode NFKC、大小写折叠及空白规范化后的名称去重，保留第一个展示名和原顺序。预检返回 `color_names`，最多 100 个不同颜色。仅填写分隔符时报错。批次/序列号 `batch_number` 与生产日期 `manufacture_month` 可以分别留空。填写颜色且两项齐全有效时，每种颜色生成一条同批号、同制造年月的批次草稿。尚需手动建档的新型号将已填且有效的批次值保存在 `import_batch_code` 与 `import_manufacture_month` 中供预填。其余原值保留在隐藏的「Excel 待核对资料」。批号保留前导零和大小写，日期统一为 `YYYY-MM`。

**预检与确认** · 预检只读。同一次导入中，同一品牌下的同名型号只能出现一次，跨品牌独立核对。仅当填写颜色且同品牌下唯一匹配到启用的品牌型号时允许复用。工厂型号可留空，填写时须与原记录一致。该型号下同名的启用颜色复用原记录，缺少的颜色新增。型号或颜色已归档、存在多个匹配时均阻止导入。同品牌、型号、颜色和批号的重复批次即使跨月也拦截。此跨月规则仅适用于型号 Excel 导入。

| 预检条目字段 | 用途 | 复核与确认 |
| --- | --- | --- |
| `brand_id`、`brand_source` | 全局预检解析的品牌及来源。来源为 `workbook` 或 `fallback` | 确认传回 `brand_id`，服务器以表内值和所选默认品牌复核 |
| `existing_model_id` | 复用的型号 ID | 按预检结果原样传回 |
| `color_matches` | 按颜色顺序返回 `{name,variant_id}`，`variant_id` 指向复用的颜色，新增时为空 | 按预检结果原样传回 |
| `planned_batch_count` | 预计创建的批次草稿数 | 仅显示，后端确认时再次计算 |
| `template_revision_id` | 本次所选模板的修订版 | 选用模板时原样传回 |
| `review_fields` | 仅在预检展示关键单元格的 `{cell,label,value}`，供核对电芯、有害物质、临界原材料、灭火介质、回收料和 UN38.3 报告编号 | 供确认前人工核对，写入使用按表内字段映射的资料 |

工作台遇到任一 `files[].error` 或非空 `items[].errors` 时阻止整批提交。确认时服务端再次核对品牌、必填值、型号与颜色匹配、重复批次和资料。匹配已变化时重新预检，任一写入失败整批回滚。Excel 已填资料优先，留空的扫码资料采用选定模板，复用型号且未选模板时采用原默认资料。复用时合并结果只写入新批次草稿，原型号、颜色资料和已有批次保持不变。后续修改模板不会覆盖已建批次。按甲方 v1.5 §5.4、§5.7，导入不分配固定地址、不触发发布或签发二维码，子账号的改动仍须管理员审批后才公开。

编辑器的预览接口跟随当前品牌的消费者页版式，保留可见栏目的空字段与空栏目占位。输入中的不完整 HTTPS 地址可作为文字预览，保存时仍按完整地址校验。正式发布使用同一渲染器读取已确认的版本，并省略未公开或没有可展示内容的栏目。当前接入中文和英文原文编辑，完整 25 语任务按 §4.2 实施。

批次创建时依次采用颜色已生效资料、型号已保存的完整扫码资料、绑定产品模板的当前修订、原有型号默认资料、品牌默认资料。首次复制后持久化来源修订。既有批次保留各自的资料、附件和二维码。单条建档和多行录入共用这条继承规则。

品牌建档时初始化品牌模板内容对象，型号或颜色建档时初始化各自默认资料对象，批次建档时从当时生效的默认资料复制出对应批次内容对象。各建档接口返回 `content_subject_id`。每个业务对象只有一个对应的内容对象，客户端不能提交任意归属 ID 创建孤立资料。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| C01 | GET | `/api/v1/brands/{brand_id}/content-subjects` | staff / 一期 | 筛选 `kind, model_id, variant_id, batch_id, review_state`，按更新时间倒序分页 | `200`，条目为 `ContentSubjectSummary`；可查同品牌的模板、型号默认、颜色默认和批次内容。 |
| C02 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}` | staff / 紧急至一期 | 两个路径 ID | `200 ContentSubjectSummary`，返回归属对象、来源修订、有效继承修订、工作版本及编辑状态。 |
| C03 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/draft` | staff / 紧急至一期 | 两个路径 ID | `200 DraftDocument`，带草稿 `ETag`；返回后台完整值、具体文件版本和公开状态预检摘要。待审仍可读并显示锁定原因。 |
| C04 | PUT | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/draft` | staff / 紧急至一期 | 草稿 `If-Match`；`DraftWrite`。移除有值字段/行或更改类型时须提交 C05 返回的影响摘要 | `200 DraftDocument`，返回新修订 ID、新 `ETag` 和逐语言状态。整稿原子更新，保留已发布内容。 |
| C05 | POST | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/draft/validate` | staff / 紧急至一期 | 当前草稿 `If-Match`；`DraftWrite`；`mode: save / submit` | `200 {valid, errors, warnings, destructive_changes, change_digest}`。按字段、行、槽或语言定位；仅校验，不保存。 |
| C06 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/revisions` | staff / 一期 | `kind, created_from, created_to`，分页 | `200`，返回历史修订摘要、父修订、审核及实际公开记录引用，按修订号倒序。 |
| C07 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/revisions/{revision_id}` | staff / 一期 | 同一内容对象的修订 ID | `200 RevisionDetail`，含当时正文、冻结翻译状态、文件版本和摘要；历史由只读接口返回。 |
| C08 | POST | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/preview` | staff / 紧急至一期 | `basis, locale, device`。`basis.type=draft` 携带 `expected_draft_version`；`revision` 携带 `revision_id`；`review_target` 携带 `round_id, target_id`；模板草稿或模板历史可传 `sample_batch_id` 或启用品牌测试样本，二选一 | `200 PreviewDocument`，包含受控文本和结构、合法内部文件入口、实际语言、回退提示、使用的版本与样式。仅供后台页面以内嵌预览渲染。 |
| C09 | POST | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/template-impact` | staff / 一期 | 仅品牌模板；`draft_version, scope, page, page_size`。`scope` 提供 `mode=selected` 和明确的 `batch_ids`，或 `mode=all_eligible` | `200 {impact_digest, total, items, skipped}`。逐批回报 `batch_id, model_id, current_publication_id, current_generation, planned_template_revision_id, affected, reason`；W02 用同一范围及摘要冻结目标。 |

**对象定义**

| 对象 | 合同字段及规则 |
| --- | --- |
| `ContentSubjectSummary` | `id, brand_id, kind, model_id, variant_id, batch_id, draft_revision_id, draft_version, effective_revision_id, template_revision_id, model_source_revision_id, variant_source_revision_id, open_round_id, editable, lock_reason, updated_at`。`kind` 为 `brand_template / model_default / variant_default / batch`；按类型仅一项主要归属 ID 有值，品牌模板无子归属。 |
| `DraftWrite` | `schema_version` 初始为 `1`；`source_locale` 从语言清单选择；`document` 为完整结构，含 `summary, theme, blocks, fields, attachments`；`change_digest` 可空。完整快照整体替换，遗漏已有项目视为拟移除，客户端保留未知但服务端支持的结构节点。草稿不接收 `brand_id`、`subjects`、员工身份、冻结状态、发布状态、原文哈希或线上指针。 |
| `DraftDocument` | `subject, document, source_locale, schema_version, translation_summary, validation_issues`。`subject` 带当前 `draft_version`；`document` 可见和隐藏字段均返回，查看权限与发布权限独立。 |
| `RevisionDetail` | `revision_id, revision_no, revision_kind, schema_version, parent_revision_id, subject_id, source_locale, template_revision_id, model_source_revision_id, variant_source_revision_id, identity, document, locale_snapshot, content_hash, created_at, created_by`。`revision_kind=draft / submission / template_target`。冻结对象以送审或复核当时的实际内容为准，不动态读当前型号资料或最新文件。 |
| `PreviewDocument` | `identity, renderer_schema_version, source_revision_id, template_revision_id, requested_locale, served_locale, fallback_reason, device, summary, theme, blocks, visible_files, validation_issues`。`device=mobile / desktop`。受鉴权且 `Cache-Control: private, no-store`；预览附件使用内部鉴权入口。渲染器公开部分只接收安全文本、结构和经核准资源，禁止把预览直接作为线上验收结果。 |
| 校验问题 | `path` 为 JSON Pointer，`code` 为稳定机器码，另有 `message, severity, block_id, field_id, row_id, slot_key, locale`，仅返回相关定位字段。`destructive_changes` 包含 `operation, path, previous_kind, affected_count`；摘要与当前草稿版本和请求正文绑定。 |

`document` 的存储投影为 `content_revisions.source_data`，附件关系写入 `revision_file_refs`。`block_id`、`field_id`、`row_id`、`column_id` 是稳定 UUID，同一对象内重排时不重新生成。内建 `semantic_key` 固定，自定义标题独立支持翻译。同一对象中同级按 `sort_order` 升序、稳定 ID 兜底，字段值和显隐分开保存，隐藏时保持原值。父容器隐藏时子项从公开投影过滤。没有内容可显示的区块省略标题。

| 结构 | 传输字段 |
| --- | --- |
| `summary` | `visible, title, regulation_name, subtitle, field_ids`；`field_ids` 复用正文值，身份通过服务端读取真实品牌、型号、颜色及批次。 |
| `theme` | `public_brand_name, official_website_url, logo_slot_key, favicon_slot_key, logo_size_px, logo_link_url, h1, title, home:{visible,label,url,links_by_locale}, palette, layout`。`palette` 提供 `primary,h1_text,section_title,table_header_background,table_header_text,table_border,table_background` 的 HEX 值；`layout` 组合受支持的卡片、分区、表格、间距和附件布局键。`h1`、浏览器 `title` 独立，受保护变量只允许已登记的占位符，例如 `{{battery_model}}`、`{{batch_code}}`。Logo 已显示时省略紧邻的重复品牌名；Home 的按钮文案通过 T06 按语种校对，`links_by_locale` 可按已启用语种配置已校验的 HTTPS 地址。无语种地址时读取 `home.url`，再回退品牌官网；链接作为受保护值随模板版本冻结。 |
| `blocks[]` | `block_id, parent_block_id, semantic_key, title, description, visible, sort_order`。`parent_block_id` 可空，父链须无环；允许在规定的区块内增加自定义子块。 |
| `fields[]` | `field_id, block_id, semantic_key, label, help_text, type, required, visible, sort_order, value, source_field_id`，可选 `columns`。`source_field_id` 为同版可核对的复用值来源，原值与复用引用二选一；校验引用存在、类型兼容、无环。原文修改只能走 C04 的可编辑原文。 |
| `attachments[]` | `slot_key, role, category_id, display_name, description, version_label, visible, sort_order`，外链填写 `external_url`，库文件填写 `file_version_id` 与 `grant_id`。`slot_key` 稳定且同修订唯一。`role=report / declaration / manual / product_image / symbol / logo / favicon / attachment`。只允许经过验证的 HTTPS 外链，外链和库文件字段互斥。 |
| `field.type` 与 `value` | `text / multiline_text` 为纯文本，`email / telephone` 为经校验的结构化字符串，`https_link` 为 `{url,label}`，`measurement` 为 `{decimal,unit}`，`date` 为 `{precision,value}`（`year / month / day` 对应 `YYYY / YYYY-MM / YYYY-MM-DD`），`image` 为 `{slot_key,alt,caption}`，`list` 为 `[{row_id,visible,sort_order,value}]`，`table` 为 `[{row_id,visible,sort_order,cells}]`。表格列定义为 `{column_id,label,type,sort_order}`，`cells` 按列 ID 取类型一致的值。`decimal` 为十进制字符串。 |

结构化字段按照原稿 01–12 栏目配置。01 基本身份与额定测量值，02 制造商，03 欧盟授权代表，04 特性表和图片，05 化学成分，06 灭火剂，07 有害物质声明，08 警告及注意事项，09 废弃物六子项和符号表，10 类别专属声明，11 欧盟符合性声明，12 测试文件。C03 返回初始化后的区块、列和字段定义。C04 允许修改源文、顺序和显隐。各栏可使用不同的数据形状，例如 05 的成分质量占比用 `measurement` 加 `%`，09 的标记图用 `image` 引用槽，12 中每个附件使用独立槽、分类、排序和显隐。原稿中甲方确认的法规、危害和适用性结论由员工编辑并进入审核。

**C04 请求节选**。以下只展示容量字段、重复引用和报告槽；正式 PUT 随附当前完整草稿。

```json
{
  "schema_version": 1,
  "source_locale": "en",
  "document": {
    "summary": {"visible": true, "field_ids": ["624bccb7-c018-474f-a701-f8831561eb54"]},
    "theme": {"h1": "Battery {{battery_model}}", "title": "Batch {{batch_code}}"},
    "blocks": [
      {"block_id": "170ecfdb-a750-4641-a202-7e3711541a57", "semantic_key": "battery_basic", "title": "Basic information", "visible": true, "sort_order": 10},
      {"block_id": "4deb45f6-2ec4-49a1-890a-4aa958517662", "semantic_key": "battery_characteristics", "title": "Battery characteristics", "visible": true, "sort_order": 40}
    ],
    "fields": [
      {"field_id": "624bccb7-c018-474f-a701-f8831561eb54", "block_id": "170ecfdb-a750-4641-a202-7e3711541a57", "semantic_key": "rated_capacity", "label": "Rated capacity", "type": "measurement", "required": true, "visible": true, "sort_order": 10, "value": {"decimal": "2.600", "unit": "Ah"}},
      {"field_id": "ac04882c-46b6-4a59-a350-65bbf488e8a2", "block_id": "4deb45f6-2ec4-49a1-890a-4aa958517662", "semantic_key": "rated_capacity_reference", "label": "Rated capacity", "type": "measurement", "source_field_id": "624bccb7-c018-474f-a701-f8831561eb54", "visible": true, "sort_order": 10}
    ],
    "attachments": [
      {"slot_key": "reports/8fefbc2d-a68a-4771-86e2-7967b35aa1b3", "role": "report", "file_version_id": "e1c13e7c-5226-4756-97fb-0b60f9587dd6", "grant_id": "67a5878b-2f14-42b4-ad4b-18d7aae8d17f", "display_name": "Test report", "visible": true, "sort_order": 10}
    ]
  }
}
```

C04 将修订、附件引用、参与者、草稿指针和审计放入同一事务。草稿允许暂缺值和译文，提交时重新按阶段校验。草稿被送审锁定时写入返回 `409 DRAFT_LOCKED`。当前版本落后返回 `412 VERSION_MISMATCH`，利用返回的当前版本和改动定位辅助人工合并，重新读取再提交。批次初始化沿用已生效的默认资料和文件版本。修改品牌或型号默认资料只影响以后从该版初始化、或经过明确确认应用模板更新的对象。

### 4.2 25 种语言与翻译任务

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| T01 | GET | `/api/v1/locales` | staff / 紧急至一期 | 可选 `required_only` | `200 {items,default_locale}`；语言项为 `code,native_name,admin_name,sort_order,is_default,is_required`。 |
| T02 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/translations` | staff / 一期 | 可选 `revision_id`；缺省读取草稿 | `200 TranslationSummary`；冻结版按该版本语言集合报告覆盖率、缺译和回退。 |
| T03 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/translations/{locale}` | staff / 一期 | 可选 `revision_id, status, unit_prefix, q`，分页 | `200`，条目为 `TranslationEntry`。草稿查询返回草稿 `ETag`；冻结视图只读。 |
| T04 | POST | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/translation-jobs` | staff / 一期 | `Idempotency-Key`、草稿 `If-Match`；`locales, unit_keys, mode`，其中 `mode=missing_or_changed / retry_failed`。空筛选表示当前范围全部可处理项；重试只受理已确认失败且仍与当前原文匹配的明细 | 有实际任务时 `202 {job_id,resource_id,status}`，`resource_id=subject_id`；全部可复用时 `200 {scheduled:0,reused,unresolved}`。 |
| T05 | GET | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/translation-tasks` | staff / 一期 | 可筛选 `locale, status, source_revision_id, job_id`，分页 | `200`，条目为 `task_id,unit_key,target_locale,source_revision_id,source_hash,generation,status,attempts,provider_code,last_error,finished_at`。外部错误经脱敏。 |
| T06 | PATCH | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/translations/{locale}` | staff / 一期 | 草稿 `If-Match`；`items:[{unit_key,row_version,source_hash,action,text}]`，`action=save_manual / confirm_manual / use_machine`。首条人工值的 `row_version=null` | `200 {items,draft_version,translation_summary}` 加新 `ETag`；最多 100 条每批，全部校验后一起写。`confirm_manual` 将仍保留的人工值确认为当前源版本；`use_machine` 仅在当前源哈希存在机器候选时撤销草稿的人工覆盖。旧人工值只留在审计和此前冻结版。 |
| T07 | GET | `/api/v1/translation-providers` | admin / 一期 | 可选 `enabled` | `200`，条目为 `provider_code,display_name,supported_pairs,priority,budget_policy,enabled,credentials_configured,updated_at,version`；工作区共享供应商配置。 |
| T08 | PUT | `/api/v1/translation-providers/{provider_code}` | admin / 一期 | 更新现有配置时提供从 T07 对应条目取得的 `If-Match`；新建用 `If-None-Match: *`；`display_name,supported_pairs,priority,budget_policy,enabled,credential_binding` | 更新 `200`、新建 `201` 并返回供应商公开配置。`credential_binding` 只能选用部署时预先登记的服务端凭据标识，响应只报告是否可用。启用前校验可用语言对和配额配置。 |

- T01 默认英语 `en`，完整一期清单为 `bg, hr, cs, da, nl, en, et, fi, fr, de, el, hu, ga, it, lv, lt, mt, pl, pt, ro, sk, sl, es, sv, zh-CN`。紧急版的放行语言由甲方确认，冻结清单明确记录范围。语言位只接受清单中的规范码。
- `TranslationSummary` 包括 `source_locale, source_revision_id, required_locales, ready_locale_count, missing_locale_count, items`；每项包含 `locale, total_units, original_units, machine_ready_units, manual_ready_units, missing_units, pending_units, failed_units, stale_units, conflict_units, ready`。某语言按该版本有效的全部要求键确定 `ready`，原文语言单独计原文，不伪造翻译条目。
- `TranslationEntry` 为 `unit_key, source_text, source_hash, source_revision_id, source_locale, target_locale, machine_text, machine_source_hash, manual_text, manual_source_hash, effective_text, effective_origin, status, row_version, updated_at`。`status=missing / pending / machine_ready / manual_ready / stale / conflict / failed`。冻结视图只返回对应版本记录的候选和有效值，过时草稿值不出现在冻结快照。
- 译文键来自语义槽和稳定 ID，例如 `field/{field_id}/label`、`row/{row_id}/column/{column_id}/value`、`attachment/{slot_key}/display_name`、`theme/h1`、`theme/title`、`ui/home.label`。有数字、单位、型号、批号、URL、编号的源文，提交前按固定占位符规则验证机器与人工输出。PDF 原文按文件版本处理。
- 保存原文自动派发新增、变动及缺失的键，未变内容按源语、源哈希、语义上下文和目标语复用。只排序不派发。源文变动时旧人工版保留供校对，晚到回包在事务内核对源哈希、任务代次与编辑状态；过时回包标记 `superseded`。人工修订与有效机翻独立保存，默认优先人工；重复响应不改已冻结内容。
- T06 不匹配时返回 `412 VERSION_MISMATCH` 或 `409 SOURCE_CHANGED`，给出当前源文摘要及待复核键。请求状态未知时 T05 标为 `reconciliation`，根据服务商回执核查后再决定重发。额度用尽标记可见失败并提示，浏览器不访问翻译供应商。

## 5. 审核与发布

覆盖 M08，并承接 M04、M06、M07、M09 的版本边界。依据甲方 §0、§4、§5.4–5.6、§5.8、§9.1–9.3。保存草稿与提交审核使用内容版本，审批决定使用轮次版本，线上替换使用批次发布代数。对应数据为 `review_rounds`、`review_participants`、`review_targets`、`publications`、`publication_heads` 和 `background_jobs`。[模块规划](./项目模块规划文档.md) · [数据库表设计](./数据库表设计文档.md#approval-data)

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| W01 | GET | `/api/v1/brands/{brand_id}/reviews` | staff / 一期 | `subject_kind, subject_id, state, submitted_by, submitted_from, submitted_to, publication_state`，分页 | `200`，条目为 `ReviewSummary`。展示待办、已处理、退回和实际发布进度。 |
| W02 | POST | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/submit` | staff / 一期 | `Idempotency-Key`、草稿 `If-Match`；`note` 可空；品牌模板必填 C09 核定的 `scope,impact_digest` | `201 ReviewDetail`，轮次进入 `submitted`；返回 `Location` 指向 W04 和轮次 `ETag`。同一轮草稿转为只读。 |
| W03P | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/publication-preview` | staff / 紧急版 | 批次 ID | 200 返回品牌、型号、颜色、批次、当前草稿和品牌资料修订、正式地址、可见资料和附件、首发语言、阻塞原因、最新确认及 `publication`。 |
| W03 | POST | `/api/v1/brands/{brand_id}/batches/{batch_id}/confirm-publish` | admin / 紧急版 | `Idempotency-Key`，预览草稿版本对应的 `If-Match` 和 `{preview_digest,reason,materials_confirmed:true}` | 首次记录确认并入队，返回 `201 {id,draft_version,confirmed_at,status:"confirmed"}`。相同请求重放返回 200，复用原任务。公开状态依实际 HTTPS 回读确定。 |
| W03R | POST | `/api/v1/brands/{brand_id}/batches/{batch_id}/publication-confirmations/{confirmation_id}/retry` | admin / 紧急版 | 同品牌同批次的最新发布确认 ID，无请求体 | `202` 返回 `publication` 结构。恢复失败任务、核验升级前已切换的版本，或为尚未入队的确认建立任务。进行中、已核验的请求重放返回当前状态，过时确认返回 `409 PUBLICATION_SUPERSEDED`。 |
| W04 | GET | `/api/v1/brands/{brand_id}/reviews/{round_id}` | staff / 一期 | 已存在的轮次 ID | `200 ReviewDetail` 加轮次 `ETag`；返回提交人、参与者、决定、冻结版本、目标汇总及当前用户可执行动作。 |
| W05 | GET | `/api/v1/brands/{brand_id}/reviews/{round_id}/targets` | staff / 一期 | 可选 `batch_id, publication_state`，分页 | `200`，按目标返回 `ReviewTarget`。默认资料单独审核时目标可以为零。 |
| W06 | GET | `/api/v1/brands/{brand_id}/reviews/{round_id}/diff` | staff / 一期 | `target_id` 可空；选择模板影响批次时必填；可筛选 `locale, change_kind, block_id`，分页 | `200 {base_revision_id,submitted_revision_id,target_id,items}`。逐项返回差异类型、稳定键、字段路径、变更前后值、语言、显隐、顺序、文件版及关联人员。首发旧值为空。 |
| W07 | POST | `/api/v1/brands/{brand_id}/reviews/{round_id}/decision` | admin / 一期，有资格决定者 | `Idempotency-Key`、轮次 `If-Match`；`decision=approve / reject`，退回必须提供 `reason` | 有发布目标的批准返回 `202 {job_id,resource_id,status}`，`resource_id=round_id`；退回或无公开目标的批准返回 `200 ReviewDetail`。批准状态与公开生效状态独立。 |
| W08 | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/publication-head` | staff / 紧急至一期 | 同品牌批次 ID | `200 {batch_id,generation,current_publication_id,pending_publication_id,current_public_url,updated_at}`。首发前代数为 `0`，当前版本可空。 |
| W09 | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/publications` | staff / 紧急至一期 | `state, operation, created_from, created_to`，分页 | `200`，返回历史发布摘要，标识曾生效、当前线上及可回滚性。 |
| W10 | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/publications/{publication_id}` | staff / 紧急至一期 | 同品牌、同批次、发布 ID | `200 PublicationDetail`。查询核验项、真实 URL、生效证据、失败原因和关联作业。 |
| W11 | POST | `/api/v1/brands/{brand_id}/batches/{batch_id}/publications/{publication_id}/retry` | admin / 紧急至一期 | `Idempotency-Key`；`expected_generation, reason`。源发布记录须失败可重试，或仍应处理其发布回执 | `202 {job_id,resource_id,status}`，`resource_id=publication_id`。恢复或新建执行任务，沿用原发布命令和内容版本。 |
| W12 | POST | `/api/v1/brands/{brand_id}/batches/{batch_id}/rollback` | admin / 一期 | `Idempotency-Key`；`rollback_to_publication_id, expected_generation, reason`；原因非空 | `202 {job_id,resource_id,status}`，`resource_id` 为本次新发布记录 ID。目标必须为本批次曾生效的保留版，文件许可、可用性及固定地址重新核验。 |
| W13 | POST | `/api/v1/brands/{brand_id}/content-subjects/{subject_id}/restore-template-draft` | staff / 一期，仅准备草稿 | `Idempotency-Key`、草稿 `If-Match`；同一模板对象的 `template_revision_id,reason`，选择曾获准的保留版本；有未提交修改时须提供 `confirm_discard_draft=true` | `200 DraftDocument` 加新 `ETag`。创建新草稿修订并记录原始来源；取 C09 最新影响后用 W02 送审，按完整审核流程上线。 |

**审核与发布对象**

W03 在事务内复核操作人的实时管理员权限、品牌与批次归属、草稿版本、正式固定地址与证书、批次为量产、有可展示基本资料、可见附件可读以及甲方确认的首发语言均具备内容。预览摘要覆盖品牌资料修订、具体型号颜色和批次、正式地址、语言、资料及文件版本，同一版本即使草稿号没变，核对范围有变也会返回 412。没有部署语言配置、已核对语言缺少草稿内容、演示地址或附件不可用时返回 409 和阻塞原因。同一确认只写一次确认审计，并在同一事务投递 `publication.activate`。

`publication.job` 返回 `confirmation_id, job_id, state, last_error, verification`。`state` 可为未入队 `waiting`、排队 `queued`、构建与线上核验 `running`、生效 `verified`、失败 `failed` 或已被替代 `superseded`。历史 `activated` 表示升级前快照已切换、等待补核验。线上核验成功返回 `verification {checked_at,languages,file_count}`。线上核验失败返回错误码和 `verification {checked_at,resource,http_status,fallback}`，`resource.kind` 区别 `page`、`language`、`attachment` 和 `logo`，按需包含 `language` 或 `slot_key`。`fallback` 为继续服务上一个版本的 `previous` 或首发撤回的 `unpublished`。

`publication.active` 返回当前已记录快照的 `confirmation_id, generation, activated_at, draft_version, verified_at`。首发核验成功前一般为空，历史快照的 `verified_at` 为空。批次列表和详情只有当前快照带核验时间才返回 `effective`。有旧版生效时，新任务的失败在预览和审核记录展示，批次当前线上状态仍为 `effective`。现有同机实现直接使用共享卷构建和恢复，跨机合同见 S01–S06。

| 对象 | 合同字段及规则 |
| --- | --- |
| `ReviewSummary` | `round_id,round_no,subject_id,subject_kind,policy,state,version,submitted_by,submitted_at,decided_by,decided_at,target_counts,publication_state`。`policy=emergency / full` 由服务端阶段决定；`state=editing / submitted / approved / rejected`；`publication_state` 为目标结果汇总，可空、`queued / publishing / failed / live / superseded / partial`。`partial` 用于多目标部分成功且无在途发布的汇总，单一目标不使用。 |
| `ReviewDetail` | 在摘要上增加 `base_revision_id,submitted_revision_id,participants,decision_reason,target_ids,can_decide,decision_block_code`。`participants[]` 为 `user_id,display_name,first_at,last_at,first_activity,last_activity`；列表归档携带决策时稳定用户 ID。大批次目标只返回分页链接和汇总，完整清单走 W05。 |
| `ReviewTarget` | `target_id,batch_id,batch_subject_id,revision_id,template_revision_id,base_publication_id,expected_generation,publication_id,publication_state`。目标正文是已合成的最终批次候选。 |
| `DiffItem` | `change_kind,unit_key,path,locale,before,after,actor_ids`。`change_kind=added / removed / changed / reordered / visibility / file_version / template`；`before/after` 保持原类型，例如文件版本 UUID、原文结构或优先级。 |
| `PublicationDetail` | `publication_id,brand_id,batch_id,round_id,target_id,revision_id,template_revision_id,operation,state,expected_generation,is_current,rollback_to_publication_id,requested_by,reason,public_url,job_id,manifest_hash,verification,last_error,created_at,activated_at,can_retry,can_rollback`。`operation=publish / rollback`；`state=queued / publishing / failed / live / superseded`；未上线时 `activated_at` 为空。`verification` 包含 `phase,checked_at,domain_ok,identity_ok,language_results,file_results,receipt_status`。仅返回核验摘要、实际可见 URL 和错误码。 |

**W07 管理员批准请求**

```http
POST /api/v1/brands/854effbe-1e7c-474c-964f-720b841236fc/reviews/ccdeeb60-e0be-4d83-ae68-c5aa8fd49b3e/decision
Content-Type: application/json
If-Match: "7"
Idempotency-Key: 6f07b62d-b6ef-4ddd-bddb-9aa561a1c37f

{"decision":"approve","reason":"版本、公开文件及德语译文已复核"}
```

1. **提交冻结轮次。** W02 验证并固化型号、颜色、字段、各语言内容与实际覆盖状态、显隐与排序、文件版本、模板、参考来源和明确受到影响的批次。已公开批次的模板更新以当前线上资料合成，保留明确批次覆盖，待审稿中的未批准资料不参与公开候选。全量一期的初次上线和正常发布要求每项必需语言达到校验门槛；保留缺译/失败状态供审核查看，正式页面发生缺译异常时，由公开层明确回退已批准的英语。紧急版按甲方在品牌工作区预先确认的语言范围执行。
2. **批准与入队同一事务。** W07 锁定轮次，核验已启用角色、完整的轮次参与者集合和送审/当前线上基线，登记决定、审计以及每个目标的发布记录，并持久化共用作业。当 W07 没有公开目标时，只更新该模板或型号/颜色的生效继承指针。审批返回的异步任务可以作为该轮的协调任务，逐批实际状态仍从 W05、W08–W10 读取。两名管理员并发决定时只接受一个有效决定；同一幂等键重放返回已记录结果，其他请求按轮次状态或传入的旧版本收到冲突。
3. **快照预检与生产回读。** 发布端核对正式域名、品牌、真实型号、颜色、批次、每个应有语种、附件可见性及内容校验和，再按当前发布代数和命令切换完整快照。启用后从实际品牌 HTTPS 地址回读核验并获取持久回执，然后写入 `live`。切换或回读期间别的员工可查询发布状态。候选有错保留或恢复原已用版；首发候选必须可靠撤下才能确认已关闭公开入口。结果不明确时 `verification.phase=reconciling`，先对账，禁止在该不确定批次生成量产码。
4. **发布重试与回滚。** W11 保留当前发布命令和冻结文件，可创建新的执行任务。任务重启时读取原命令回执，防止对同一代重复激活。W12 开启新代次且保留固定批次地址，要求目标冻结版的文件授权仍有效、实际附件仍可读取、当前没有冲突中的线上命令。W13 从单一模板历史版恢复版式，通过新轮审核后影响明确的当前批次，独立于 W12 的整批回退。发布任务执行前复核员工实际权限；账户停用或降级后禁止发起新的敏感切换，已经发生的物理切换仅根据回执补记。
5. **阶段与授权。** 仅紧急版本可由有权管理员录入后明确确认同批次发布，确认照样记录参与人、实际确认人、冻结版、核验及历史结果。完整一期中，提交人、本轮任何编辑者或人工翻译确认人，以及本轮采用的未获批变更的实际维护者都不能批准同一轮。角色晋升与退出重登不改变该轮参与记录。全体启用员工可读取本期业务资料。

| 典型错误 | HTTP / 错误码及恢复 |
| --- | --- |
| 修改待审草稿或审批已结束轮次 | `409 DRAFT_LOCKED` 或 `409 REVIEW_ALREADY_DECIDED`；给出轮次和当前状态，客户端刷新。若先匹配到过时 `If-Match` 则按条件请求返回 `412 VERSION_MISMATCH`。 |
| 当前员工是该轮作者或提交人 | `403 REVIEW_SELF_APPROVAL`；界面提示需另一名合格管理员。 |
| 模板影响范围、公开基线或预期代次变动 | `409 REVIEW_BASE_CHANGED` 或 `409 PUBLICATION_GENERATION_CONFLICT`；刷新影响或重新准备和送审核对。 |
| 内容缺漏、附件版本不符、译文未满足放行 | `422 CONTENT_VALIDATION_FAILED`；返回字段路径及槽位或语言。批准名单中的真文件已撤销、域名绑定失效等状态变化返回 `409 PUBLICATION_PRECONDITION_FAILED`。 |
| 旧版清理、权限失效或没有历史可回退 | `409 ROLLBACK_TARGET_UNAVAILABLE`；当前公开版本原样保留。 |
| 线上切换后无可靠回执 | `202` 已受理的发布作业转入待对账阶段，经 W10 查询实际结果。管理端不展示为已生效，不生成冲突的新发布命令。 |

<a id="api-assets"></a>

## 6. 文件库、永久链接、二维码与批量作业

对应 M05、M10、M11。依据原稿 §0、§5.3、§5.6–5.7、§9.3、§9.5。接口设计以 `library_files`、`file_versions`、`file_blobs`、`file_brand_grants`、`revision_file_refs`、`batch_routes`、`bulk_runs`、`bulk_rows`、`bulk_artifacts`、`bulk_qr_items`、`background_jobs` 为基础。

### 6.1 文件库与上传

03.01 已接入 F01–F07、F09、F11、F12 和 F20 的基础能力。管理员从 A39 创建用途为 `library` 的上传会话，按返回的同源流式目标传输文件，确认完成后由现有 worker 校验，状态为 `ready` 时再入库。当前格式为 PDF、JPEG、PNG、WebP、GIF。首次创建会话返回 201，相同幂等请求重放 200。F06 首次建档返回 201，单一候选复用和相同请求重放返回 200。文件管理只返回文件、版本及品牌授权 ID，文件本体通过私有内容接口流式读取。

列表支持搜索文件名或文件 ID，按品牌标签、型号标签、分类和格式分页筛选。品牌和型号是独立的选填标签。未传分类时使用「其他资料」，未传显示名时使用原文件名生成。查看文件版本使用 F07、F09、F11。F12 校验员工会话和文件版本，支持预览、下载和字节范围请求。已校验的文件版本可供各品牌引用，服务端补齐引用所需的品牌版本关系。相同内容共用原件。同一品牌标签下存在多条匹配时返回 `409 FILE_DUPLICATE_AMBIGUOUS`，给出最多 20 个候选版本。也可用 `create_distinct` 建立独立条目。

03.02 通过 F05 的适用品牌查询和 F09 的 `use_brand_id` 选取当前品牌已授权的具体版本。完整的对象存储直传、分类维护、型号适用范围、文件库版本替换及回收按第 07 阶段接入，匿名下载随已审核的公开文件引用接入。

#### 紧急版批次附件草稿

| 方法 | 路径 | 请求与行为 |
| --- | --- | --- |
| GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/draft/attachments` | 已启用员工可读取归属当前品牌的批次草稿。返回 `{revision_id,version,attachments}` 及草稿版本强 ETag。附件按展示次序返回具体文件版本、授权、显示名、说明、可见性及是否仍可用。 |
| PUT | `/api/v1/brands/{brand_id}/batches/{batch_id}/draft/attachments` | 已启用员工使用 GET 的 ETag 作为 `If-Match`，向活跃批次提交 `{attachments: [...]}`。每条为 `{slot_key,file_version_id,grant_id,display_name,description,visible}`，数组顺序即展示顺序。空数组移除当前草稿的全部附件。固定槽位用 UUID，显示名限 160 字，说明限 500 字，每份草稿支持 100 条。 |

一次保存将新版草稿、文件引用和操作日志写在同一事务内，并保留历史草稿。仅修改基础资料时复制上一修订的附件引用。内容相同且版本相符的保存不生成新修订。旧版本返回 412，缺少 `If-Match` 返回 428。版本回收、授权撤回中或授权与品牌、版本不匹配返回 `409 FILE_GRANT_REQUIRED`，包含需要处理的 `slot_key`。跨品牌批次路径返回 404。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| F01 | POST | `/api/v1/file-upload-sessions` | 紧急 admin / 完整 staff | JSON `purpose=library` 或 `import_source`、`original_filename`、`media_type`、`byte_size`，可选 `sha256`。幂等键必填。 | 201 `UploadSession`，上传前校验相应用途、文件大小、配额与活动会话限制，发放专用于本次文件的上传目标。`import_source` 接受 UTF-8 CSV、XLSX 或完整 CSV 数据集 ZIP。 |
| F02 | PUT | `/api/v1/file-upload-sessions/{upload_id}/content` | 仅会话发起人 / 两阶段 | 仅当 F01 返回 `mode=stream` 使用。按返回的 Content-Type 流式传完整文件，长度以会话声明为准。 | 204。原子提交已写完的暂存对象，同会话重传同一内容可返回 204，内容不同时返回 409。不成为文件库版本。 |
| F03 | POST | `/api/v1/file-upload-sessions/{upload_id}/complete` | 仅会话发起人 / 两阶段 | 空 JSON。幂等键必填。资格随当前会话和用途重新校验。 | 202 `{job_id,resource_id,status}`，`resource_id=upload_id`。校验上传完成、真实内容类型、大小、SHA-256；验证完成后 F04 才返回 `ready`。 |
| F04 | GET | `/api/v1/file-upload-sessions/{upload_id}` | 仅会话发起人 / 两阶段 | 无。 | 200 `UploadSession`，包含阶段、已确认字节数、真实文件属性、错误与到期时间。相同内容只提示可复用，最终根据使用方的建档决定执行。 |
| F05 | GET | `/api/v1/files` | 紧急 admin / 完整 staff | `q`、品牌标签 `owner_brand_id`、型号标签 `model_id`、引用品牌 `use_brand_id`、`category_id`、`format`、`trashed`、分页。 | 200 分页 `FileSummary`。指定引用品牌时，返回该品牌可用版本及 `grant_id`。品牌和型号标签筛选可分别使用。 |
| F06 | POST | `/api/v1/files` | 紧急 admin / 完整 staff | 必填 `upload_id` 和幂等键。可选 `owner_brand_id`、`model_ids`、`category_id`、`display_name`、`version_label`、`duplicate_action=return_existing/create_distinct` 和 `reuse_file_version_id`。默认 `return_existing`。 | 201 `{file,version,grant_id,reused_blob}`。仅有一条相同内容候选时默认复用并返回 200，也可明确指定候选版本。存在多条候选而未提供选择时返回 409。 |
| F07 | GET | `/api/v1/files/{file_id}` | 紧急 admin / 完整 staff | 无。 | 200 `FileSummary` 加引用计数、版本入口、回收状态、品牌和型号标签以及当前展示的库内版本。返回该文件的 ETag。 |
| F08 | PATCH | `/api/v1/files/{file_id}` | admin / 完整 | `display_name`、`category_id`、`owner_brand_id`、`model_ids` 至少一项。使用 If-Match。 | 200 新 `FileSummary` 与 ETag。品牌标签以 `null` 清空，型号标签以空数组清空。既有冻结槽位的名称或分类保持冻结值。 |
| F09 | GET | `/api/v1/files/{file_id}/versions` | 紧急 admin / 完整 staff | `state=active/trashed/all`、公共分页。 | 200 分页 `FileVersion`，按版本号倒序。 |
| F10 | POST | `/api/v1/files/{file_id}/versions` | admin / 完整 | `upload_id`、可选 `version_label`。幂等键必填，使用逻辑文件的 If-Match。 | 201 新 `FileVersion`。沿用所属品牌和物理去重规则。旧草稿、送审版本和线上页面继续绑定各自原版本。 |
| F11 | GET | `/api/v1/files/{file_id}/versions/{file_version_id}` | 紧急 admin / 完整 staff | 无。 | 200 `FileVersion` 及 ETag。文件版本必须归属路径中的文件。 |
| F12 | GET | `/api/v1/files/{file_id}/versions/{file_version_id}/content` | 紧急 admin / 完整 staff | `disposition=inline/attachment`，默认 `inline`。下载可携带 Range。 | 200/206 真实媒体类型流，或受保护的内部传输；CSP、缓存和 MIME 策略按预览边界执行，不返回持久公开存储地址。 |
| F13 | GET | `/api/v1/files/{file_id}/versions/{file_version_id}/thumbnail` | staff / 完整 | `size=small/medium`，默认 `small`。 | 200 常用图片缩略图或对应 PDF 首图。未支持或不存在的缩略图返回 404，前端仍可走 F12。 |
| F14 | GET | `/api/v1/files/{file_id}/references` | staff / 完整 | 可选 `file_version_id`、`brand_id`、`scope=draft/in_review/live/history`、公共分页。 | 200 通用分页，附加 `counts`。条目含 `brand_id,subject_kind,subject_id,revision_id,slot_key,visible,scope` 及相关 `batch_id,publication_id`。所有保留引用参与清理校验，包括当前隐藏的引用。 |
| F15 | POST | `/api/v1/files/{file_id}/lifecycle-actions` | admin / 完整 | `action=trash/restore/purge`、`reason`、可选 `file_version_id`。幂等键必填。用 F07 的文件 ETag 或 F11 的对应版本 ETag。 | 200 返回文件或版本状态与 `eligible_for_purge_at`；清理返回 202，`resource_id=file_version_id` 或 `file_id`。回收停止新引用。永久清理同时检查保留期和实时引用。 |
| F16 | GET | `/api/v1/files/{file_id}/versions/{file_version_id}/grants` | staff / 完整 | 可选目标 `brand_id`、公共分页。 | 200 分页 `FileGrant`，含适用型号 ID。 |
| F17 | POST | `/api/v1/files/{file_id}/versions/{file_version_id}/grants` | admin / 完整 | `brand_id`、`reason`，可选 `model_ids[]`。幂等键必填。 | 201 `FileGrant`。校验目标品牌、同品牌型号、精确文件版本与实际操作者。仅授权后续引用。 |
| F18 | PATCH | `/api/v1/files/{file_id}/versions/{file_version_id}/grants/{grant_id}` | admin / 完整 | `model_ids[]` 完整替换适用型号标记，使用 If-Match，空数组表示未指定型号。 | 200 `FileGrant` 和 ETag。适用型号标记作为检索和展示信息，授权边界在品牌和版本层。 |
| F19 | POST | `/api/v1/files/{file_id}/versions/{file_version_id}/grants/{grant_id}/revocation` | admin / 完整 | `reason`、If-Match、幂等键。 | 200 `FileGrant` 与受影响引用摘要。开始撤回后阻止新挂接；存在公开引用时标记 `revocation_pending`，直到相关批次经审核替换或隐藏且公网确认并更新缓存。 |
| F20 | GET | `/api/v1/file-categories` | 紧急 admin / 完整 staff | 可选 `is_active`、公共分页。 | 200 分页 `{id,code,display_name,sort_order,is_active}`；初始报告分类按 §5.2。 |
| F21 | POST | `/api/v1/file-categories` | admin / 完整 | `code`、`display_name`、`sort_order`。幂等键必填。 | 201 新分类，返回该分类 ETag。稳定代码重复返回 409。 |
| F22 | PATCH | `/api/v1/file-categories/{category_id}` | admin / 完整 | 修改 `display_name,sort_order,is_active`。使用 If-Match。 | 200 新状态与 ETag。停用后不进入可选列表，已冻结历史分类仍能读取。 |
| F23 | DELETE | `/api/v1/file-categories/{category_id}` | admin / 完整 | If-Match。 | 204，限确实未被使用的分类。被引用返回 409，可通过 F22 停用。 |
| F24 | GET | `/api/v1/file-quota-policy` | staff / 完整 | 无。 | 200 `{max_file_bytes,max_batch_bytes,max_total_bytes,trash_retention_days}` 及物理存储使用量，ETag 只随可修改的策略变动。 |
| F25 | PATCH | `/api/v1/file-quota-policy` | admin / 完整 | 四个额度字段至少一项，使用 If-Match。 | 200 新策略与 ETag。三类限额在实际上传和提交引用时复核，历史快照保留原有引用。 |

`UploadSession` 结构为 `{id,purpose,status,original_filename,declared_media_type,declared_byte_size,received_byte_size,media_type,byte_size,sha256,expires_at,error,upload_target}`。状态为 `pending`、`uploaded`、`verifying`、`ready`、`failed`、`consumed`、`expired`。成功校验后才返回真实媒体类型和 SHA-256。传输方式由服务端选择，客户端按 `upload_target={mode,method,url,headers,expires_at}` 执行。`direct` 返回限定目的对象、方法、有效期和可校验条件的签名直传，`stream` 指向 F02。完成接口校验上传者、已签发目标和实际持久对象，对外响应不返回内部存储键。临时上传以会话 ID 和用途隔离，原对象写入私有暂存区。会话元数据采用实现时补充的 `file_upload_sessions`，至少记发起人、用途和状态、临时对象键、声明/实测摘要和长度、到期时间、校验作业及消耗结果。文件分配、导入批次和消耗回执在事务中登记，重复请求读取原结果。失败和过期会话由定时任务回收。上传断开，按完整会话重传。分片断点续传协议若后续纳入报价，单列兼容扩展。

`FileSummary` 至少包含 `{id,owner_brand_id,category_id,display_name,created_by,created_at,trashed_at,current_version,reference_counts}`。`FileVersion` 至少包含 `{id,file_id,version_no,version_label,original_filename,media_type,byte_size,sha256,uploaded_by,uploaded_at,trashed_at}`。`FileGrant` 至少包含 `{id,brand_id,file_version_id,basis,granted_by,granted_at,reason,status,model_ids,revocation_requested_at,revoked_at,version}`，其中业务状态为 `active`、`revocation_pending`、`revoked`。可变文件与授权等资源使用聚合版本或单调状态标记生成 ETag，写事务重读有效引用及授权后再执行。

文件库以服务端计算的 SHA-256 去重，同名不覆盖。上传的存储对象和逻辑文件版本分别登记，通过 F06 或 F10 明确完成挂库。附加到资料的引用字段为 `{slot_key,role,file_version_id,grant_id,external_url,category_id,display_name,description,version_label,visible,sort_order}`。库文件填写版本与目标品牌授权，外链填写独立 HTTPS 地址，两类来源互斥。单个附件可以经内容草稿保存操作挂接、移除或隐藏，批次独立设置可见性、说明及排序，型号和模板亦采用同一引用结构。隐藏附件保留草稿数据，线上失效随该批次的审核发布完成。对象仍有有效引用时，正式清理返回 `409 FILE_VERSION_REFERENCED` 并提示受影响对象及 F14 入口。清理同并发引用写入须串行核查，只有未再被任何文件版本引用的物理对象可由清理任务移除。

文件接口可返回 `413 FILE_SIZE_LIMIT_EXCEEDED`、`415 FILE_MEDIA_TYPE_UNSUPPORTED`、`422 FILE_CHECKSUM_MISMATCH`、`409 FILE_QUOTA_EXCEEDED`、`409 FILE_GRANT_REQUIRED`、`409 FILE_VERSION_REFERENCED` 或 `410 UPLOAD_EXPIRED`。错误具体说明哪个额度触发、当前状态和能否重试，哈希冲突或存储校验失败单列。对库内 PDF 预览或用户下载须通过员工域访问，公开批次的文件入口另按当期公开引用和品牌解析进行校验。

<a id="batch-link-api"></a>

### 6.2 固定链接与二维码

02.06 先交付固定地址占位：Q02A 首次登记一条 `reserved` 路由，Q02 读取同一资源；本阶段不发布线上页面、不生成二维码。02.07 的 Q03/Q03A 只登记已分发旧码的原始网址、身份键和证据；公开旧码解析、真实域名切换和回扫留到公开发布阶段。登记不会把 `reserved` 地址变成可访问页面，也不会改变 `canonical_url` 或 `qr_url`。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| Q01 | GET | `/api/v1/batch-links` | 紧急 admin / 完整 staff | `brand_id`、`model_id`、`variant_id`、`q`、`state`、`verification_status`、`include_preview`、公共分页。 | 200 分页 `BatchLink`。未正式可用的批次标示状态及无法量产导出的原因。传 `include_preview=true` 时附 `preview_png`，已出码并仍符合对应资格的批次返回 PNG 数据地址，其余为 `null`。 |
| Q01A | GET | `/api/v1/batch-links/{batch_id}` | admin | 批次 UUID。 | 200 `{link,single_run_id,test_only}`。`link` 返回当前批次的导出资格及阻塞原因；`single_run_id` 返回发起人同一已核验发布版本、同一环境的可复用单码作业，可为空。 |
| Q02 | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/route` | admin / 02.06 | 无。 | 200 `BatchRouteView`，附当前视图的强 ETag `"<version>"`。未分配时 `state=unassigned`，`route_id,canonical_url,qr_url` 为 `null`。初次分配后 `state=reserved` 并返回规范地址。`legacy_urls` 返回旧码原文，按登记时间降序、ID 升序排列。登记旧码同时推进视图版本。 |
| Q02A | PUT | `/api/v1/brands/{brand_id}/batches/{batch_id}/route` | admin / 02.06 | 正文为 JSON 空对象 `{}`，按管理端规则校验 CSRF。请求以批次资源路径天然幂等。 | 首次 201，`Location` 指向本路径，同时返回强 ETag 及 `state=reserved` 的 `BatchRouteView`。同一批次再次提交返回 200 和原地址，沿用既有登记。非空对象、缺失对象或未知字段返回 422。 |
| Q03 | POST | `/api/v1/brands/{brand_id}/batches/{batch_id}/route/aliases` | admin / 02.07 历史迁移或恢复 | JSON `{legacy_url,evidence_ref,reason,identity_keys?}`，`If-Match` 使用 Q02 的强 ETag，另传 `Idempotency-Key`。省略 `identity_keys` 时推断身份键，显式数组指定身份键，`[]` 表示仅按路径识别。 | 首次 201，`Location` 指向集合。相同请求重试 200。`data` 含 `{id,original_url,identity_keys,evidence_ref,reason,registered_at,status,version}`，`status=registered`，`version` 与响应 ETag 对应当前 Q02 视图。 |
| Q03A | GET | `/api/v1/brands/{brand_id}/batches/{batch_id}/route/aliases` | admin / 02.07 | `page` 默认 1，`page_size` 支持 10、20、50、100，默认 20。可用 `q` 对原始 URL 或证据引用做不区分大小写的包含查询。 | 200 `{items,total,page,page_size}`，每项省略 `version`，按登记时间降序、ID 升序排列。分页不合法时返回 422。 |
| Q04 | POST | `/api/v1/bulk-runs/qr-exports` | 紧急 admin / 完整 staff | `selection.batch_ids` 接受 1–1,000 个不同批次，`delivery=single/package`，幂等键必填。`single` 限一个批次。 | 202，`resource_id=run_id`。冻结本次 URL、发布代数与摘要。正式码只接受已生效真实 HTTPS 批次。 |
| Q05 | GET | `/api/v1/bulk-runs/{run_id}/qr-items` | 紧急作业授权 admin / 完整作业授权 staff | `decode_status`、`sample_status`、公共分页。 | 200 分页 `QrItem`，列出逐批 PNG 与 SVG 解码、线上身份比对和错误。 |
| Q06 | GET | `/api/v1/bulk-runs/qr-exports/{run_id}` | 本人 admin | 路径作业 UUID。 | 200 状态、已核验数量、失败代码、选择集、测试标记和可下载的产物。 |
| Q07 | GET | `/api/v1/bulk-runs/{run_id}/qr-artifacts/{artifact_id}` | 本人 admin | 产物 ID 为 `batch.png`、`batch.svg`、`qr-export.zip` 或 `manifest.csv`。单码 PNG 可用 `preview=true` 内联预览。 | 200 私有文件。预览与下载均复核当前发布与摘要，下载记入审计。过期返回 410，失去本轮放行条件返回 409。 |

Q02/Q02A 的 `BatchRouteView` 为 `{brand_id,model_id,variant_id,batch_id,product_label,color_label,batch_code,route_id,canonical_url,qr_url,legacy_urls,state,publication_id,issued_at,verified_at,verification_status,version}`。`product_label` 和 `color_label` 取当前展示名。02.07 的 `publication_id`、`issued_at`、`verified_at` 为 `null`，`verification_status` 为 `not_checked`。`version` 是批次、型号、颜色及主路由版本之和。未分配时主路由版本按零计，Q03 每笔新登记递增主路由版本。

新分配地址与码图按[批次二维码生成与验收标准](./批次二维码生成与验收标准.md)生成，客户端始终读取服务端返回的 `qr_url`，不得自行重拼。

首次分配只从本品牌 `brand_domains.state=verified`、`active_for_new_routes=true` 且 `tls_expires_at` 非空并晚于当前时间的域名中选择，不退回待验证、失败、停用或证书已过期的域名。地址为 `https://{host}/battery-info/{型号颜色短码}/{批次短码}`，`host` 取归一化小写 ASCII 主机名并随路由快照保存，`canonical_url` 由该 host 和 `exact_path` 拼接。`qr_url` 为 `canonical_url` 加 `?` 与已固定的 `issued_query=source=qr`，但 `issued_at=null`，02.06 不生成 PNG/SVG，也不代表已发码。每品牌最多一个启用新发码的域名；首次登记后再次请求直接读取原地址，新增发码域名或证书变化都不触发换址。`legacy_urls` 在 02.06 保持空数组，02.07 Q03 登记后按原文追加；`publication_id` 在 03.05 前为 `null`；`verified_at` 和 `verification_status` 直到 04.04 完成真实地址与独立解码核验才更新。

首次占位在单一事务内写入一条 `kind=primary`、`state=reserved` 路由，把批次聚合版本加一，并写一条 `batch_route_reserve` 审计。并发的相同请求由唯一约束收敛为一笔登记，后到请求读取原记录；重试不新增路由、版本或审计。员工不调用 Q02/Q02A，通过 D09/D11 读取已有 `{id,url,state}`，管理员专用接口也不改变 `published_state=unpublished`。

- `404 RESOURCE_NOT_FOUND`：品牌、型号、变体或批次不在同一路径归属下，或目标资源不存在。跨品牌路径不暴露对象是否存在。
- `409 STATE_CONFLICT` 对应品牌、型号、颜色或批次已归档时尝试首次分配。已有登记仍按原地址读取。
- `409 PUBLIC_DOMAIN_NOT_VERIFIED`：本品牌没有可用的已验证发码域名，或证书已过期。服务端不使用待验证域名、演示域名或第三方短链兜底。
- `409 BATCH_ROUTE_CONFLICT`：精确路径已被其他路由或兼容登记占用。
- `422 VALIDATION_FAILED`：正文不是空 JSON 对象，或包含未知写入字段。Q02A 的 `{}` 是唯一合法业务输入。

~~~http
PUT /api/v1/brands/0587a032-28ab-4c73-86aa-0c1b4141985e/batches/614a89c9-deab-446b-8f9d-71103cdbdf5f/route
Content-Type: application/json
X-CSRF-Token: example

{}

HTTP/1.1 201 Created
Location: /api/v1/brands/0587a032-28ab-4c73-86aa-0c1b4141985e/batches/614a89c9-deab-446b-8f9d-71103cdbdf5f/route
ETag: "1"
~~~

同一请求重试返回 `200 OK` 和首次登记的地址；未发生后续状态更新时 `ETag` 与首次一致，不写入审计。

`BatchLink` 含 `{brand_id,model_id,variant_id,batch_id,product_label,color_label,batch_code,route_id,canonical_url,qr_url,legacy_urls,state,publication_id,issued_at,verified_at,verification_status}`，用于 Q01 的链接管理。Q02/Q02A 的 `BatchRouteView` 使用同一组身份和地址字段并增加 `version`。路由按品牌正式绑定的域名、路径和内部关联定位。Q02/Q02A 按 02.06 阶段返回 `reserved` 状态和由 `issued_query` 决定的固定二维码候选地址。`legacy_urls` 同样是逐字符保留的原始旧 URL 数组；Q01 只展示登记归属，不应把仅有旧码登记的批次显示为已上线。Q04 的逐张独立解码与导出清单以实际签发后的登记地址为准。首次分配后型号、颜色或标题改名均沿用旧地址，同一个物理批次再次申请仍使用同一固定链接。测试同名重建的记录须拥有不同内部 ID 和分配路径。已分发旧地址在 02.07 只可保留或映射回原批次。公开版本和路由均不存在时，返回可解释的状态；仅有 `reserved` 路由而尚无生效快照时，公开端仍按未上线处理。

04.02–04.04 使用 `background_jobs` 保存选择集和核验结果。Q01 另返回 `brand_name,manufacture_month,usage_class,blocked_reason`，历史地址仍由 Q02/Q03A 查询。Q06 查询队列和产物，Q05 分页读取结果，Q07 下载私有产物。单批提供 PNG、SVG，批量提供 ZIP、CSV。任务结果和资料签发在同一数据库事务中提交，文件按 7 天清理。非默认回读端口或测试 CA 环境生成 `TEST-` 产物并标记 `test_only`，签发状态仅由正式作业写入。

`delivery=package` 时，`qr-export.zip` 根目录保留原文件名的 PNG、SVG、`manifest.csv` 和 `verification.json`，另附 `manifest.xlsx`。该工作簿每批一行，「二维码」列嵌入对应批次已核验的 PNG，实际批号按文本写入并保留前导零。Excel 仅随 ZIP 下载，Q06 和 Q07 的独立产物 ID 保持不变。

提前印刷使用同一创建接口，提交 `purpose=preprint` 及以批次 ID 为键的 `confirmed_hosts`。管理端从批次链接读取可确认的 `preprint_host` 及拦截原因 `preprint_blocked_reason`。服务器核对确认值与登记的量产批次域名，在同一事务内补齐固定地址并排队出码。已有永久地址沿用。预印逐图独立解码，文件名带 `PREPRINT-`，逐批结果以 `sample_status=pending_publication` 表示本次未做线上回读。首次生成印刷码记录 `preprinted_at`，常规发布核验与签发字段仍由原流程维护。

02.06 只完成占位。02.07 的 Q03/Q03A 只登记旧码和兼容路径，不解析公开旧码、不切换真实域名、不做回扫；03.05 才让公开页按当前激活快照提供内容并在 Q02 中返回 `publication_id`；04.01 完成首批真实域名、DNS 和 HTTPS 发布；04.02 实际签发二维码并写 `issued_at`；04.03 生成批量码包；04.04 完成独立解码与线上身份核验，更新链接响应和核验记录中的 `verified_at`、`verification_status`。后续段落保留这些完整设计，不在 02.06 提前执行。

#### 历史旧码登记（Q03/Q03A，02.07）

Q03 只把已分发旧码的原始网址、身份键和证据绑定到已有主路由，不把 `legacy_url` 当作外部访问指令：服务端不请求、探测、截图或跳转该地址；不生成公开页面、不切换真实域名、不触发回扫，也不把 `reserved` 路由变成已上线。`evidence_ref` 是交接清单、码样或迁移记录的引用，不是可执行链接。

请求字段为 `legacy_url`、`evidence_ref`、`reason` 和可选 `identity_keys`。匹配键和幂等摘要由服务端生成，未知字段返回 422。绝对 HTTPS URL 原样保存，最多 2048 字节，拒绝空白、控制字符、账户信息、IP 主机、非 443 端口和片段。证据引用与原因去除首尾空白后分别为 1–200 和 1–500 字符，不允许控制字符。`Idempotency-Key` 匹配 `[A-Za-z0-9._:-]{1,128}`。缺失返回 400 `IDEMPOTENCY_KEY_REQUIRED`。

主机归一为小写 ASCII DNS 名称并去掉一个末尾点。登记使用本品牌已验证、证书尚有效的域名，允许停用新发码的旧域名。`exact_path` 保留原始路径，`path_key` 按 UTF-8 解码一次、折叠连续斜线并去掉末尾斜线，保留大小写。拒绝根路径、`.`、`..`、含反斜线的路径、二次编码及管理系统保留路径。以 `/battery-info` 开头的路径须带完整型号和批次两段。

最多接受 32 个查询字段。查询键和值按表单规则解码一次，`+` 表示空格，非法转义、非法 UTF-8 或非法键名返回 422。省略 `identity_keys` 时，排除 `lang`、`source`、`fallback` 及 `utm_*` 后推断身份键。显式身份键也不能选择上述参数，最多 16 个，不可重复，每个键匹配 `[A-Za-z0-9._-]{1,64}`。选中键在 URL 中须恰好出现一次，值须含非空白字符。身份键排序后用表单规则生成 `identity_query`，最长 2048 字节。`[]` 仅按路径识别。

同一 `(domain_id,path_key)` 采用同一组身份键，否则返回 409 `LEGACY_ROUTE_CONFLICT`。同一选择器的不同原文可登记到同一批次。不同批次争用同一选择器，或标准路径与其他批次历史路径重叠时拒绝。相同完整原文换一个幂等键也冲突。数据库通过域名行锁和触发器保护两种地址的写入，历史登记只允许追加。

首次登记要求已有主路由，并使用当前 Q02 的强 ETag。缺少主路由为 409 `BATCH_ROUTE_REQUIRED`，域名未验证或证书过期为 409 `LEGACY_DOMAIN_NOT_VERIFIED`，跨品牌或未知批次为 404。`If-Match` 缺失返回 428 `PRECONDITION_REQUIRED`，格式不合法返回 400 `BAD_REQUEST`，新请求版本过期返回 412 `VERSION_MISMATCH`，可从 412 响应的 ETag 和 `details.current_version` 读取当前版本。

新登记、主路由版本递增及 `batch_legacy_route_register` 审计在同一事务完成。幂等范围为操作者、品牌和批次，请求摘要由校验后的请求字段生成。同键同输入返回原记录及当前视图版本，即使有效格式的 `If-Match` 已过期。同键异输入返回 409 `IDEMPOTENCY_CONFLICT`。尚无主路由时，Q03A 对有效批次返回空页。

~~~http
POST /api/v1/brands/0587a032-28ab-4c73-86aa-0c1b4141985e/batches/614a89c9-deab-446b-8f9d-71103cdbdf5f/route/aliases
Content-Type: application/json
If-Match: "4"
Idempotency-Key: legacy-2026-02-001
X-CSRF-Token: example

{
  "legacy_url": "https://service.charmast.com/legacy//qr/?lang=en&batch=0001-A&utm_source=qr",
  "evidence_ref": "handover-2026-02",
  "reason": "已分发旧码登记",
  "identity_keys": ["batch"]
}

HTTP/1.1 201 Created
ETag: "5"
Location: /api/v1/brands/0587a032-28ab-4c73-86aa-0c1b4141985e/batches/614a89c9-deab-446b-8f9d-71103cdbdf5f/route/aliases

{
  "data": {
    "id": "b6727d0c-9d9d-4b90-9a0e-72e33d9c0c47",
    "original_url": "https://service.charmast.com/legacy//qr/?lang=en&batch=0001-A&utm_source=qr",
    "identity_keys": ["batch"],
    "evidence_ref": "handover-2026-02",
    "reason": "已分发旧码登记",
    "registered_at": "2026-02-18T09:30:00Z",
    "status": "registered",
    "version": 5
  }
}
~~~

同一键重试返回 200、原登记记录及当前视图版本。Q02 的 `legacy_urls` 增加旧 URL 原文。内部解析先匹配同 Host 的标准路径，再按同 Host、历史路径和身份查询匹配一个批次。未知来源或不明确的身份参数返回无匹配。公开访问接入见 03.05。

`selection` 二选一。显式选择使用 `{batch_ids:[...]}`；筛选快照使用 `{brand_ids:[...],model_ids:[...],from_month,to_month,states:[...]}`，跨品牌导出显示各自域名。筛选至少有一个明确限制。创建作业时去重并固化选择及当期发布版本，执行前和签发前复核域名、路由、发布版本和公开状态，版本变化时重新核验或返回 `409 QR_PUBLICATION_CHANGED`。编码地址由服务端从固定路由读取，包括已保留的规范参数；请求模型拒绝客户端传入任意 URL。准备产物但确认失败时，结果保留在私有诊断区。签发/下载时登记谁在何时获取了哪批实际生产二维码及作业清单，持久标记受保护地址并写入审计。

`QrItem` 至少包含 `{brand_id,batch_id,route_id,publication_id,expected_url,expected_identity,png_name,svg_name,png_sha256,svg_sha256,png_decoded_url,svg_decoded_url,decode_status,verified_at,sample_status,sample_evidence}`。独立解码全部 PNG 与按交付设置栅格化后的 SVG，再逐字符比对实际 URL。线上抽核对照品牌、型号、颜色、实际批号及有效发布状态。`sample_status` 为 `not_selected`、`selected`、`pass`、`fail`。工厂材料和设备的实物打样由双方另行记录。ZIP 内的 CSV、Excel 和 JSON 按批次核对，请求输入及文件完整性随哈希保留。验收基线为 1,000 个不同批次，至少保留全部 2,000 份格式核验结果和约定的实际页面抽核证据。

### 6.3 导入、导出与任务中心

现行 CSV/XLSX 批量资料交换使用 `/api/v1/bulk-exchange`。`GET /templates/{dataset}` 提供空白与示例文件，`POST /imports` 上传文件，`POST /exports` 按筛选条件生成导出任务。`GET /runs` 和 `GET /runs/{id}` 读取状态及进度。预检行明细位于 `GET /runs/{id}/rows`，全量通过后使用 `POST /runs/{id}/confirm` 确认写入草稿。登录后的发起人可从 `GET /runs/{id}/artifacts/{data|errors}` 下载产物。完整数据按型号、颜色、批次和二维码扫码页组织，结构化内容随记录保存，完整 CSV 装在含版本清单的 ZIP 中。[使用说明](../backend/README.md#批量资料导入导出)

下表保留早期接口设计及批次在线录入协议。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| B01 | GET | `/api/v1/bulk-templates/{dataset}` | 紧急 admin / 完整 staff | `dataset=batches/products/full`，`format=csv/xlsx`，可选 `schema_version`、`brand_id`、`example=false/true`。紧急仅提供基本批次 CSV。 | 200 下载版本化模板或示例，返回格式版本和可见字段说明。一期提供产品、批次与完整往返格式。 |
| B02 | POST | `/api/v1/bulk-runs/imports` | 紧急 admin / 完整 staff | `format`、`dataset`、`schema_version`、`brand_id`、`mode=create_drafts/update_drafts`。CSV/XLSX 提供 F04 已验证的 `upload_id`，多行录入 `format=form` 提供 `rows[]`，二选一。幂等键必填。紧急仅基本批次 `create_drafts`。 | 02.05 表单版同步预检，201 `BulkRun` 及 ETag。完整文件导入按 202 返回 `resource_id=run_id`。预检查仅写暂存作业和行，批次草稿在确认时生成。 |
| B03 | GET | `/api/v1/bulk-runs/{run_id}` | 紧急作业授权 admin / 完整作业授权 staff | 无。 | 200 `BulkRun` 与 ETag，含预检查/执行的 `job_id`、汇总、合法操作、错误报告及产物 ID，允许在任务终态后继续读取结果。 |
| B04 | GET | `/api/v1/bulk-runs/{run_id}/rows` | 紧急作业授权 admin / 完整作业授权 staff | `outcome`、`sheet_name`、公共分页。 | 200 分页 `{sheet_name,source_row,record_kind,outcome,issues,resource_ids}`；`source_row` 为含表头的实际行号，CSV 使用固定逻辑表名。 |
| B05 | POST | `/api/v1/bulk-runs/{run_id}/confirm` | 紧急作业授权 admin / 完整有权执行的员工 | `validation_digest`、If-Match、幂等键。紧急表单由发起管理员确认，后续代办权限另行接通。 | 02.05 表单版同步提交整批草稿，成功返回 200 `BulkRun` 及新 ETag。完整文件导入以 202 发起执行任务，复用 `run_id`。仅 `ready` 且全行通过可确认。 |
| B06 | POST | `/api/v1/bulk-runs/exports` | staff / 完整 | `dataset=products/batches/full/links`、`format=csv/xlsx`、`schema_version`、`selection`、可选 `include[]=content/translations/visibility/attachments`。幂等键必填。 | 202，`resource_id=run_id`，按品牌、型号、年月、状态筛选，固化导出的记录和版本范围。 |
| B07 | POST | `/api/v1/bulk-runs/file-linking` | staff / 完整 | `{brand_id,targets:[{batch_id,draft_version}],changes:[{op,slot_key,file_version_id,grant_id,display_name,role,visible,sort_order}]}`，幂等键必填。`op=add/replace/remove`，移除只填槽键。 | 202，`resource_id=run_id`。锁定选择，同一事务完成草稿变更、参与记录与审计；出现版本或授权冲突则全部回滚。 |
| B08 | GET | `/api/v1/bulk-runs/{run_id}/artifacts/{artifact_id}/content` | 紧急作业授权 admin / 完整作业授权 staff | 可选 Range，按产物 ID 查找。 | 200/206 私有下载流。重新核验员工启用及结果读取权限、产物就绪、所属作业和有效期，返回文件名及真实类型。 |
| J01 | GET | `/api/v1/jobs` | 紧急 admin / 完整 staff | `kind`、`status`、`brand_id`、`created_from`、`created_to`、公共分页。 | 200 分页 `JobSummary`，以授权的业务资源、发起人或管理员作业职责限定范围，系统诊断详情仅管理权限可见。 |
| J02 | GET | `/api/v1/jobs/{job_id}` | 紧急 admin / 完整 staff，校验所属领域权限 | 无。 | 200 `JobSummary`，含进度、结果链接和脱敏失败原因。管理端按响应节奏有界轮询终态。 |

首批多行录入使用 `dataset=batches`、`mode=create_drafts`、`format=form` 和 `schema_version=v1`。一次最多 100 行，在线逐行填写或粘贴后提交 JSON。基础 CSV 模板使用 `model_key,color_key,manufacture_month,batch_code,usage_class,owner_id` 作为列名。服务端对 `rows` 校验最长 8 层和 200,000 单位的内容预算，按文本字符和结构节点等计算，超限返回 422。行字段的格式错误仍在逐行结果中反馈。完整文件上传及 5,000 行的性能验收对应阶段 10。

每行含唯一的 `row_no`、`manufacture_month`、`batch_code`、`usage_class` 和可选 `owner_id`。型号及颜色可用当前品牌中选出的 `variant_id`，同时传 `model_id` 时复核从属关系。粘贴可提交同品牌的 `model_key,color_key`。年月按 `YYYY-MM` 校验，批号按文本保留前导零和大小写，用途为 `test` 或 `production`。B04 按行返回 `source_row,outcome,issues,batch_code,model_name,color_name,batch_id,existing_batch_id`。预检检查同表及既有批次重复并锁定供各批次复制的来源版本。

B03、B04、B05 由发起者在仍具有管理员权限时使用。B02、B03 和 B05 的表单版 `BulkRun` 包含 `{id,brand_id,dataset,format,mode,schema_version,status,version,validation_digest,summary}`，`status` 为 `ready`、`invalid` 或 `succeeded`。B04 使用 `page`、`page_size`，行状态为 `valid`、`invalid`、`duplicate` 或 `applied`。行问题码包含 `INVALID_FIELD`、`VARIANT_NOT_FOUND`、`BATCH_DUPLICATE` 和 `DUPLICATE_IN_FORM`。

B05 复核管理员与业务数据，把批次、各自独立草稿、审计和结果在一个事务内写入。存在错误、批号已被占用或默认来源已变化时，整批留待更正或重新预检。预检版本不匹配返回 412；同一确认保留原始幂等键、If-Match 和摘要即可安全重试。生成草稿后，员工逐批核对资料、语言及文件，再走确认发布。

完整文件交换的 `BulkRun` 至少包含 `{id,operation,format,schema_version,status,requested_by,selection,precheck_job_id,execution_job_id,validation_digest,summary,artifacts,created_at,finished_at}`；接口 `status` 对应规划中的 `bulk_runs.state`。导入状态顺序为 `pending` → `validating` → `ready` 或 `invalid`，确认后 `executing` → `succeeded` 或 `failed`。外部条件失效时回到可预检流程，更正需发新预检作业。摘要至少包含 `total,valid,duplicates,invalid,processed`。`artifacts[]` 返回 `id,kind,filename,media_type,sha256,byte_size,expires_at` 及上述登录下载路径。前端以 `precheck_job_id` 或 `execution_job_id` 跟踪当前动作，并读取领域作业确认业务状态。预检查任务成功只代表预检查运行结束，可仍是 `invalid`。

`JobSummary` 至少包含 `{id,kind,status,resource_type,resource_id,progress,attempts,max_attempts,available_at,created_at,finished_at,error,result_links}`。`status` 为 `queued`、`running`、`succeeded` 或 `failed`；业务状态从领域作业读取。`progress={phase,processed,total}`，未知总量用 `null`。`error={code,message,retryable}`。执行层不得额外展示内部队列 payload、账密或存储路径。瞬时故障按任务策略重试，继续使用同一业务标识并复核发起人权限。人工重试权限按业务接口控制。导入遇版本变更需重新预检；导出或二维码作业需按新选择重新创建时使用新的幂等键。产物默认仅发起者或具该类操作管理权的管理员可取，再次下载仍校验账户、角色、任务归属和有效期。过期产物返回 410，异品牌或未经授权返回 404，不验证外部用户提供的存储地址。

完整往返格式使用版本化的关系数据集。XLSX 按 `models`、`variants`、`batches`、`fields`、`values`、`translations`、`attachments` 工作表组织；CSV 完整交换提供同名 CSV 数据集打包及 `manifest.json`，基本批次仍支持单表 CSV。导入的 `dataset=full` 和 `format=csv` 对应结构化 CSV 数据集附件。通过品牌/型号/颜色/批次稳定键、字段定义 ID、可重复项行 ID、槽位键关联，编码保留动态字段、25 语、显隐、排序和文件版本。型号、序列、批号以及小数业务值按字符串声明。CSV 为 UTF-8、首行稳定列名、带逗号/换行/双引号的字段按标准引用，XLSX 按字符串单元格接收业务编号。字段空值规则随模板版本提供，区分缺列、空串、零、false 和明确清空。表格导出规避公式解释并能无损导回原文本。导入文件解析限制展开条目、行列及总量，按标明实体与实际工作表行号输出问题。5,000 行有效批次整体事务写草稿，任一失败整批撤销，可从作业结果定位。只进入草稿与已批准发布的可见期分开验收。

**常见失败。** `409 IMPORT_NOT_READY` 表示未通过预检查，`409 IMPORT_VALIDATION_STALE` 表示确认后输入或依赖条件已变化，`409 QR_ROUTE_NOT_LIVE` 表示量产地址未验证，`409 QR_PUBLICATION_CHANGED` 表示当前版本变化需再次核验。`QR_VERIFICATION_FAILED` 作为任务业务错误提供出错的批次、格式和核验明细。过期或清理后 `410 ARTIFACT_EXPIRED`；请求的行、格式、范围有误返回 422。导入行问题对象为 `{field,code,message}`，在作业行和错误报告一致，包括 `DUPLICATE_BATCH_CODE`、`INVALID_MANUFACTURE_MONTH`、`FILE_GRANT_REQUIRED`，不以顶层 HTTP 失败代替正常的全量预检查结果。

### 6.4 联调示例

创建 PDF 暂存会话后，按服务端指定通道传输。成功完成并校验后再建档，草稿选择 F06 返回的精确版本和归属品牌授权。

```json
{
  "purpose": "library",
  "original_filename": "UN38.3-2026.pdf",
  "media_type": "application/pdf",
  "byte_size": 248560
}
```

导入预检查完成后，B03 返回待确认的场景如下。B05 请求携带该响应的 `validation_digest`、ETag 和幂等键，提交开始后再用 J02 轮询执行结果。

```json
{
  "id": "b917f1e4-c53f-4c4b-8b4c-1d1f41bc2701",
  "operation": "import_data",
  "format": "xlsx",
  "schema_version": "v1",
  "status": "ready",
  "validation_digest": "c30c092e939caccc0fcb7d4f5d480eaa1d8d17bdf5ed4f2a963f844d7ad4a24e",
  "summary": {
    "total": 5000,
    "valid": 5000,
    "duplicates": 0,
    "invalid": 0,
    "processed": 5000
  },
  "artifacts": []
}
```

Q04 使用已存在批次的选择集。返回作业后，通过 Q06、Q05 获取进度、交付对象及校验清单，校验通过再通过 Q07 下载。完整一期的通用作业入口可继续接入这些任务。

```json
{
  "delivery": "package",
  "selection": {
    "batch_ids": [
      "614a89c9-deab-446b-8f9d-71103cdbdf5f",
      "ec2989f7-b733-4343-923d-e7e6e8ba6724"
    ]
  }
}
```

## 7. 公共读取与发布服务

覆盖 M09、M13-S2，落实 §0、§3–4、§5.3、§5.5–5.6、§5.8、§6、§9.1–9.5。消费者入口由公网站点提供；发布协议由任务进程调用。数据库依据为 `batch_routes`、`legacy_qr_routes`、`publications`、`publication_heads`、`publication_file_entries` 及 `brand_seo_settings`。

### 7.1 消费者入口

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| P01 | GET | `/battery-info/{model_key}/{batch_key}` | 匿名 / 紧急、一期 | 使用品牌 HTTPS Host。`lang` 可选，默认读取本次发布的默认语言。`source=qr` 可选 | `200 text/html`，输出当前激活快照及相应审核语言，HTML 标注实际语言。首次验收按当期约定语言集，一期为 25 语。资源不可用、品牌或路由不匹配、未上线返回 `404` |
| P02 | HEAD | `/battery-info/{model_key}/{batch_key}` | 匿名 / 紧急、一期 | 与 P01 相同 | 状态与 GET 相同，返回头无正文，也适用于可用性探测 |
| P03 | GET | `/battery-info/{model_key}/{batch_key}/files/{asset_name}` | 匿名 / 紧急、一期 | 路径中的附件名取自当前批次页面，支持 `Range`。页面的下载链接指定保存文件名 | `200` 或 `206`，按当前发布引用提供 PDF、图片及其 MIME 类型，返回 `Cache-Control: no-store`。无有效引用返回 `404`。完整一期的批准外链按冻结条目提供 |
| P04 | HEAD | `/battery-info/{model_key}/{batch_key}/files/{asset_name}` | 匿名 / 紧急、一期 | 与 P03 共用当前版本和可见性检查 | 返回状态、类型、大小和缓存策略，无正文 |
| P05 | GET | `/assets/{asset_key}` | 匿名 / 紧急、一期 | 仅接受当前 Host 已配置静态资源类别的安全键 | `200` 公共样式、脚本或通用素材。业务 PDF、隐藏附件和未生效预览使用 P03 或受保护预览入口 |
| P06 | GET | `/api/v1/brands/{brand_id}/seo-settings` | staff / 一期 | 品牌 UUID，网站绑定页面权限 | `200 {brand_id,batch_noindex,support_enabled,support_indexable,verified_hosts,verification_host,verification_status,verification_note,search_console_guide_url,updated_at,version}`，附强 `ETag` |
| P07 | PATCH | `/api/v1/brands/{brand_id}/seo-settings` | admin / 一期 | `If-Match`。用 `verification_status?`（`not_started`、`pending`、`verified`）、`verification_host?`、`verification_note?` 登记 Search Console 接入，登记已验证需选择本品牌已核验域名并填写依据 | `200` 更新设置、版本及审计记录。旧版本返回 `412`，尝试开启收录或支持中心返回 `409 FEATURE_NOT_ENABLED` |

- 使用已验证的 Host、固定路径和此批次当前激活清单定位内容。`model_key`、`batch_key` 取已有永久地址，型号／颜色区分落实在分配记录；调整展示名、版式或内部域名策略时保留原固定地址的映射。官方域名首页、批次上级及未知组合返回 `404`。旧码别名在同品牌明确登记后，公开发布阶段才按登记内容解析或转接并逐码验收；02.07 只登记，不产生公开响应。入口无法切换其它品牌。旧码和 `source=qr` 在选择语言后仍保留归因上下文。02.06 的 `reserved` 路由只登记地址，不产生可访问页面；尚未生成并激活快照时仍按未上线处理，03.05 才接入本入口。
- `lang` 接受已配置语言标签。所选语言缺失时，源站同源跳转到已发布的英语，或读取快照的默认语言，保留 `source=qr`。页面和语言在发布时固化。页面、附件、语言跳转及 `404` 返回 `Cache-Control: no-store`，公网网关旁路缓存。继续按品牌域名和批次路径读取当前快照，保留 §7 选配支持中心的独立收录能力。
- `asset_name` 对应当前发布快照内的条目，新生成的附件名绑定引用、`file_version_id`、品牌授权和内容 SHA-256。源站允许从当前快照读取这些文件，并按类型返回。历史目录和原始对象键保持私有。撤下后，使用旧地址发起的 GET、HEAD 或 Range 请求返回 `404`。同一原件的其他批次引用继续有效。外链与统一文件库的其他访问方式按对应模块接入。

### 7.2 内向外发布接收协议

服务端内部发布监听经受控网络访问，采用双向 TLS 或等效可撤销服务凭据并限定品牌、环境和可调用方法。品牌消费者域名无需转发 `/internal/` 或 `/api/v1/`。同机部署可以在进程内复用同样的步骤和回执。`publication_id` 对应 `publications.id`，`command_id` 对应本次激活命令；清单、文件和回执持久化在公开节点，已上线页面在后台断网时可继续提供。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| S01 | PUT | `/internal/v1/brands/{brand_id}/batches/{batch_id}/releases/{publication_id}/prepare` | 发布服务身份 / 紧急、一期 | `Idempotency-Key`；`manifest_schema_version, command_id, expected_generation, manifest_sha256, route, pages[], assets[], entries[]` | 新建 `201`，相同清单重放 `200 {publication_id,state,missing_sha256[]}`，暂存不可匿名访问；相同发布 ID 摘要变化返回 409 |
| S02 | PUT | `/internal/v1/brands/{brand_id}/batches/{batch_id}/releases/{publication_id}/objects/{sha256}` | 发布服务身份 / 紧急、一期 | 原始二进制和 `Content-Length`；`sha256` 须在本发布准备清单中 | 首次确认 `201`，同字节重复 `200 {sha256,byte_size}`。先流式暂存再校验并移入不可变存储，截断、大小或摘要不符不形成有效对象 |
| S03 | POST | `/internal/v1/brands/{brand_id}/batches/{batch_id}/releases/{publication_id}/verify` | 发布服务身份 / 紧急、一期 | `Idempotency-Key`；`command_id,manifest_sha256` | `200 {publication_id,state,checked_at,verification[]}`。逐项检查语言产物、同品牌路径、文件摘要、可见条目和回退页；`RELEASE_INCOMPLETE` 返回未就绪项 |
| S04 | POST | `/internal/v1/brands/{brand_id}/batches/{batch_id}/releases/{publication_id}/activate` | 发布服务身份 / 紧急、一期 | `Idempotency-Key`；`command_id,expected_generation,manifest_sha256` | `200 {command_id,publication_id,generation,manifest_sha256,switched_at}`。比较当前代数条件，按批次将路由、页面和附件清单一次切换；命令重放取相同回执，代数冲突返回 409 |
| S05 | GET | `/internal/v1/brands/{brand_id}/batches/{batch_id}/releases/{publication_id}/activation` | 发布服务身份 / 紧急、一期 | `command_id` | `200 {command_id,receipt,state,current_publication_id,current_generation}`；激活回执与此刻公共指针分别返回，供断电及超时后的对账 |
| S06 | POST | `/internal/v1/brands/{brand_id}/batches/{batch_id}/releases/{publication_id}/compensate` | 发布服务身份 / 紧急、一期 | `Idempotency-Key`；`failed_command_id,expected_generation,restore_publication_id?,reason`，省略恢复版本时须证实首次上线 | `200 {current_publication_id,generation,compensated_at}`，仅可补偿自己仍拥有的当前代数；已有上版时恢复经保留核验的完整旧版，首发时恢复无公开快照状态 |

`route` 由 `host,path,route_id,batch_id` 构成；来源为既定数据库映射。`pages[]` 项用 `locale,object_sha256,byte_size`，`assets[]` 项用 `asset_key,object_sha256,media_type,byte_size`；`entries[]` 使用各批次独立的 `entry_key`，文件条目携带 `file_version_id,sha256,media_type,byte_size,filename`，外链条目携带获批 `external_url,filename`。源站将 `sha256` 映射为私有对象键，限制大小、类型和键字符，验证引用闭合、默认英语页面可用、所有声明语言和附件齐全。摘要针对固定字段顺序的 UTF-8 规范 JSON，不含自身摘要字段；数组顺序随原清单冻结，任务进程与源站使用同一序列化规范。

审批服务先提交获批内容、预计代数和任务，再由 worker 准备、上传、校验与激活；激活回执后，worker 按已绑定白名单的正式 Host 和实际路径逐一回读，验证批次身份、语言和附件。回读通过才更新管理端当前发布指针并允许量产码导出。首发回读失败且无可恢复版本时撤销页面与附件入口，公开读返回 404。补偿也推进源站代数以防陈旧任务；管理端对账写回相同代数，之后才接受新命令。源站暂不可达时保留发布状态 `publishing`，并写 `verification.phase=reconciling`。告警并暂停该批发码；安全重试可取得新 worker 任务 ID，但仍以原 `command_id` 对账。其它品牌和批次的指针继续独立服务。业务管理员发起的回滚沿同一审批授权、产物校验和切换机制，记录新的命令与回执。

## 8. 统计、运行与交接

覆盖 M12、M13 及 §5.9、§6、§8–9。管理 API 提供运行事实、配置和可核对的结果。公开源站、定时采集及外部探测各自独立运行。设置类资源的 ETag 对应服务端持久化的资源修订，配置第一次读取时返回可匹配的初始版本。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| O01 | GET | `/api/v1/analytics/visits` 或 `/api/v1/brands/{brand_id}/analytics/visits` | 全部启用员工 / 一期 | 半开自然日范围 `from_date,to_date`，最多 366 天。全局入口可填 `brand_id`。两入口均可填 `model_id,batch_id,qr_key,region,language,browser,device,source`，按 `group_by=day/brand/model/batch/qr/region/language/browser/device/source` 选择分组并用 `page,page_size` 分页 | `200` 返回 `totals,items,total,trend,coverage,enabled_at,processed_through_at,retention_start,timezone,as_of`。时间趋势使用东八区自然日 |
| O02 | GET | `/api/v1/analytics/settings` | staff / 一期 | 全局访问统计设置 | `200 {enabled_at,coverage_start,processed_through_at,retention_days,can_edit}`，首次实际启用前时间字段为空 |
| O03 | PATCH | `/api/v1/analytics/settings` | admin / 一期 | 全局 `{retention_days}`，允许 1 至 365 的整数 | `200` 返回更新后的统计设置。worker 自动清理过期汇总。 |
| O04 | POST | `/api/v1/analytics/exports` 或 `/api/v1/brands/{brand_id}/analytics/exports` | 全部启用员工 / 一期 | 以 JSON 提交和 O01 相同的筛选与分组条件，选择 `format=csv/xlsx`。沿用员工会话和 CSRF 校验 | `200` 直接下载本次查询的聚合报表，含口径、日期范围、趋势和全部分组。最多 100,000 个分组，超限返回 `422 ANALYTICS_EXPORT_LIMIT` |
| O05 | GET | `/api/v1/monitor-targets` | admin / 一期 | `brand_id?,kind?,enabled?`，分页 | `200` 监测目标分页，含类别、来源、下一到期及最近检测 |
| O06 | POST | `/api/v1/monitor-targets` | admin / 一期 | `Idempotency-Key`；`brand_id?,kind,resource_ref,source_kind,due_at?,evidence_ref?,responsible_user_id?,enabled` | `201` 目标、版本及初始状态。人工登记保留确认来源；非我方负责的资源通过已登记服务引用使用 |
| O07 | PATCH | `/api/v1/monitor-targets/{target_id}` | admin / 一期 | `If-Match`；从创建字段允许调整的日期、来源标记、负责人、启用等 | `200` 更新的目标、版本与审计。域名/账单无可靠来源时允许 `due_at:null`，界面显示未知 |
| O08 | GET | `/api/v1/alert-rules` | admin / 一期 | `target_id?,enabled?`，分页 | `200` 通知规则分页及当前最近一次结果 |
| O09 | POST | `/api/v1/alert-rules` | admin / 一期 | `Idempotency-Key`；`target_id,condition,check_interval_seconds,repeat_after_seconds,external_channel,contact_ref,enabled` | `201` 规则与版本，验证固定后台收件人和至少一个已获准外部渠道 |
| O10 | PATCH | `/api/v1/alert-rules/{rule_id}` | admin / 一期 | `If-Match`；`condition?,check_interval_seconds?,repeat_after_seconds?,external_channel?,contact_ref?,enabled?` | `200` 更新后的规则、版本与审计；关闭规则禁止再触发自动通知，历史证据仍可读 |
| O11 | GET | `/api/v1/alert-events` | staff / 一期 | `brand_id?,status?,from?,to?`，分页；按业务可见范围投影 | `200` 首次发生、最近出现、恢复、影响品牌、确认状态和脱敏证据；投递详情只限负责人及管理员 |
| O12 | POST | `/api/v1/alert-events/{event_id}/acknowledge` | 事件负责人或 admin / 一期 | `Idempotency-Key`；`note?` | `200 {event_id,acknowledged_by,acknowledged_at}`。确认接手保留故障状态，后续真实探测恢复才关闭 |
| O13 | GET | `/api/v1/me/notifications` | staff / 一期 | `unread?,before?`，分页 | `200` 当前员工收件项，返回 `notification_id,event_id,summary,sent_at,read_at` |
| O14 | PUT | `/api/v1/me/notifications/{notification_id}/read` | 收件人 / 一期 | 空请求体或 `{read:true}` | `204` 幂等记录本人已读，首次时间保留；其它人的通知按 404 |
| O15 | POST | `/api/v1/alert-events/{event_id}/deliveries/{delivery_id}/retry` | admin / 一期 | `Idempotency-Key`；`reason` | `202 {job_id,resource_id,status}`，验证对应同一告警及失败状态，重发沿用通知键 |
| O16 | POST | `/internal/v1/monitoring/observations` | 已登记外部监测服务 / 一期 | `Idempotency-Key`；`target_id,source_event_id,observed_at,outcome,evidence` | `200 {accepted,event_id?}`。外部探测和告警送达能在整机失联时独立进行，后续恢复后可重放订正后台事件 |
| O17 | GET | `/api/v1/ops/backups` | 指定维护权限的 admin / 紧急、一期 | `state?,from?,to?`，分页 | `200` 备份时间、状态、恢复点、保留期、摘要及可用性。接口过滤凭据与原始备份对象位置 |
| O18 | GET | `/api/v1/ops/restore-runs/{restore_run_id}` | 指定维护权限的 admin / 一期 | 演练或恢复任务 UUID | `200 {state,started_at,finished_at,restore_point,elapsed_seconds,data_loss_seconds,checks,evidence_ref}`，含旧码、路径、附件哈希、权限核验结果及可审计证据引用 |
| O19 | GET | `/api/v1/help/resources` | staff / 紧急、一期 | `release_label?,kind?`，分页 | `200` 权限适用的中文手册、录屏与联系人，含 `resource_id,title,audience,release_label,sha256,download_url,published_at` |
| O20 | GET | `/api/v1/help/resources/{resource_id}/download` | staff 且满足资料受众 / 紧急、一期 | 资源 UUID，受控大文件可提交 Range | `200` 或 `206` 经受保护入口提供公司持有的持久教程文件；浏览器可下载留存 |
| O21 | GET | `/api/v1/ops/restore-runs` | 指定维护权限的 admin / 一期 | `backup_id?,state?,from?,to?`，分页 | `200` 备份恢复演练批次、结果、恢复时间及对应证据链接；具体检查结果由 O18 返回 |

### 8.1 统计口径

一次符合规则的型号或批次公开文档 GET 计一次 PV。采集过滤已识别的机器人、健康检查、附件、重定向和发布验证。刷新或切换语言后成功加载的公开文档可再次计数。来源 `qr` 表示请求携带约定二维码参数，转发链接也可能携带该参数。普通入口归入 `direct`。地区由可信公开入口的源地址和已配置的国家或地区地址表推断，缺失数据归入未知分组。

`coverage` 取 `complete`、`partial` 或 `not_collected`。趋势为每个自然日返回可用的 PV、访客估计和 `reason`。启用前、留存范围外、尚未处理等未采集日期留空。中断、当天启用及处理中日期标为部分覆盖，展示已采集值。仅完整覆盖的无访问日期显示零。启用时间、留存起始日、实际处理截止时间和报表生成时间分别返回。

访客估计在每个品牌的自然日内合并匿名位图。跨品牌或日期汇总按品牌和自然日的估算值求和，同一访客可能重复计入。不同维度分组可能覆盖相同访客，报表总计重新合并所选范围。后台接口和下载提供聚合结果。

筛选选项使用 `GET /api/v1/analytics/options`，接受 `kind,from_date,to_date,brand_id?,model_id?,q?`，返回最多 40 个 `{value,label}`。其中型号、批次与二维码从业务对象查找，地区、语言、浏览器和设备从所选日期的聚合记录查找。二维码键格式为 `model:<型号二维码 ID>` 或 `batch:<批次 ID>`。

```json
{
  "data": {
    "totals": {"pv": 12, "uv": 9, "uv_available": true, "coverage": "partial"},
    "items": [{"key": "direct", "label": "direct", "pv": 12, "uv": 9, "uv_available": true, "coverage": "partial"}],
    "trend": [
      {"key": "2026-12-01", "label": "2026-12-01", "pv": null, "uv": null, "uv_available": false, "coverage": "not_collected", "reason": "before_enablement"},
      {"key": "2026-12-02", "label": "2026-12-02", "pv": 12, "uv": 9, "uv_available": true, "coverage": "complete", "reason": null}
    ],
    "coverage": "partial",
    "timezone": "Asia/Shanghai",
    "enabled_at": "2026-12-01T16:00:00Z",
    "processed_through_at": "2026-12-02T16:00:00Z",
    "retention_start": "2026-12-02",
    "as_of": "2026-12-03T00:00:00Z"
  }
}
```

事件键由受信采集源与日志位置生成，延迟重放不重复计数。管理端统计导出使用同一过滤和聚合，列出缺口与口径。故障探测目标覆盖代表性公开批次、附件、TLS、发布失败、主机和共享依赖；域名续费、资源账单、配额、支付失败记录服务商来源或人工依据。一个故障期间合并事件，后台收件与外部渠道分别留回执。外部独立探测配置、备份实际执行、解密、生产恢复、密钥管理仍由受控运维流程完成；后台提供可核对的成果和演练证据。报价与授权接管资料按交接管理，维护人员可依手册验证恢复点、恢复耗时和适用的运行流程。

## 9. 选配模块

对应 M14 及 §5.10、§6–7、§10。经确认后按品牌启用功能。实际选配前管理端入口可隐藏，选配接口返回 `404`。以下路径保留独立命名空间，批次地址继续使用 P01。

| 编号 | 方法 | 路径 | 权限 / 阶段 | 请求 | 成功响应及行为 |
| --- | --- | --- | --- | --- | --- |
| E01 | GET | `/api/v1/brands/{brand_id}/classification-tags` | staff / 选配 | `q?,active?`，分页 | `200` 品牌标签 ID、名称、启用状态及绑定数量 |
| E02 | POST | `/api/v1/brands/{brand_id}/classification-tags` | admin / 选配 | `Idempotency-Key`；`name,description?` | `201` 标签字典项；同品牌重名返回 409 |
| E03 | PATCH | `/api/v1/brands/{brand_id}/classification-tags/{tag_id}` | admin / 选配 | `If-Match`；`name?,description?,active?` | `200` 更新项。已停用标签保留历史，因此禁用后不能新加到批次或型号 |
| E04 | POST | `/api/v1/brands/{brand_id}/classification-tags/assignments` | staff / 选配 | `Idempotency-Key`；`target_type=model/batch,target_ids[],add_tag_ids[],remove_tag_ids[]` | `200 {changed_count,unchanged_count}`；同品牌全部目标和标签校验成功后原子写入，供列表通过 `tag_ids` 筛选 |
| E05 | GET | `/api/v1/brands/{brand_id}/support/pages` | staff / 选配 | `kind?,status?,model_id?,q?`，分页 | `200` 支持首页、型号页、FAQ、教程、视频与文章等管理视图，含状态及当前发布版 |
| E06 | POST | `/api/v1/brands/{brand_id}/support/pages` | staff / 选配 | `Idempotency-Key`；`kind,path,model_id?,source_language` | `201 {page_id,subject_id,version}`；型号页须关联同品牌型号，路径须避开批次固定路由和已保留地址 |
| E07 | GET | `/api/v1/brands/{brand_id}/support/categories` | staff / 选配 | `parent_id?,active?` | `200` 栏目层级、草稿/发布状态 |
| E08 | POST | `/api/v1/brands/{brand_id}/support/categories` | staff / 选配 | `Idempotency-Key`；`parent_id?,label_resource,sort_order` | `201` 栏目草稿 ID 与版本；公开导航按审核发布的冻结版本展示 |
| E09 | PATCH | `/api/v1/brands/{brand_id}/support/categories/{category_id}` | staff / 选配 | `If-Match`；`parent_id?,label_resource?,sort_order?,active?` | `200` 栏目草稿及版本。校验同品牌与无环关系；已有公开版保持原导航直至获批上线 |
| E10 | PATCH | `/api/v1/brands/{brand_id}/support/pages/{page_id}/seo` | staff / 选配 | `If-Match`；`title_by_locale,description_by_locale,canonical_path,indexing,category_ids` | `200` SEO 草稿及版本。页面级 SEO 与内容一同审核，规范地址只能指向此品牌批准的路径 |
| E11 | GET | `/api/v1/brands/{brand_id}/support/pages/{page_id}/indexing` | staff / 选配 | 页面 UUID | `200 {indexing,canonical_url,hreflang_locales,sitemap_included,last_checked_at,last_check_result}`；无检查证据时 `last_check_result=unknown` |
| E12 | GET | `/` | 匿名 / 选配 | 已启用品牌 Host；`lang?` | `200 text/html` 输出经批准的支持首页、导航和分类，未启用 404 |
| E13 | GET | `/support/{page_key}` | 匿名 / 选配 | 已启用品牌 Host；`lang?` | `200 text/html` 输出获批型号、FAQ、教程、视频或文章。页内附件按当前支持页面授权，不公开内部批次目录 |
| E14 | GET | `/support/search` | 匿名 / 选配 | `q,locale?,category?,page?,page_size?`；筛选和频控 | `200` 该品牌已审核支持内容的标题、摘要、路径和语言，搜索索引由已生效支持发布构建 |
| E15 | GET | `/sitemap.xml` | 匿名 / 选配 | 已启用品牌 Host | `200 application/xml` 只含同品牌被允许收录的当前支持内容，并保留各语言关联 |
| E16 | GET | `/api/v1/brands/{brand_id}/aftersales/connectors` | 指定售后权限的 admin / 选配 | `enabled?,provider?`，分页 | `200` 已登记的服务方、可用动作、状态和运营说明，不返回密钥内容 |
| E17 | POST | `/api/v1/brands/{brand_id}/aftersales/connectors` | 指定售后权限的 admin / 选配 | `Idempotency-Key`；`provider,allowed_actions[],credential_ref,policy_ref` | `201` 连接器 ID 与版本，初始禁用；实际凭据由运维预置 |
| E18 | PATCH | `/api/v1/brands/{brand_id}/aftersales/connectors/{connector_id}` | 指定售后权限的 admin / 选配 | `If-Match`；`enabled?,allowed_actions[]?,credential_ref?,policy_ref?` | `200` 更新状态及审计；启用前检查所选服务和允许动作 |
| E19 | POST | `/support/aftersales/requests` | 已验证消费者 / 选配 | `Idempotency-Key`；`action=warranty_registration/ticket/return_exchange`、经审批的该动作字段；品牌由 Host 决定 | 连接器接受后 `201 {request_id,status,created_at}`，状态更新可由 E20 查看。具体身份提供方及字段依获准的第三方集成契约 |
| E20 | GET | `/support/aftersales/requests/{request_id}` | 已验证且本人有权限的消费者 / 选配 | 售后请求 ID | `200` 最小必要的工单或售后进度，UUID 不符或不属于当前主体返回 404 |
| E21 | GET | `/support/aftersales/orders/{order_key}` | 已验证且本人有权限的消费者 / 选配 | 经集成契约定义的订单定位键 | `200` 来自同品牌权威订单服务的有限视图，校验所属消费者并按策略遮蔽敏感值 |

支持页正文、FAQ、视频资源、导航、附件和多语言字段复用同品牌内容对象的草稿、翻译和审核接口，`subject_id` 与 `page_id` 在创建时绑定。审核目标为 `support_page` 的发布命令及快照落入独立支持发布记录，链接和附件授权按支持命名空间验证。售后保修、工单、退换货及订单查询在确定第三方、身份校验、常用字段和隐私责任后分别签字定稿。接口需按品牌锁定 `connector_id`，按已验证消费者身份限定数据主体，并用客户端幂等键提交变更，禁止仅持二维码访问订单或个人资料。

## 10. 实施与联调验收

<a id="shared-file-flow"></a>

### 10.1 两个批次引用同一报告的联调样例

批次甲和批次乙各有固定路由，当前线上版本分别为 `A1` 和 `B1`，都引用统一文件库里同一个报告版本 `F1`。员工仅替换批次乙的报告，文件库生成 `F2`。以下代数和对象标签均为测试值，实际接口传受路径约束的 UUID。

| 操作 | 管理接口、任务和公开端 | 必须观测到的结果 |
| --- | --- | --- |
| 追加新报告版本，修改乙的草稿 | F10 写入 `F2`，从 C03 取得草稿 ETag，C04 只修改乙的报告槽。C08 预览乙草稿。 | 甲线上 `A1 → F1`，乙线上 `B1 → F1`，乙的草稿预览读取 `F2`。 |
| 确认发布或完整审批 | 紧急走 W03，完整一期走 W02、W07。冻结乙的修订、`F2`、语言及模板，作业经 S01–S03 预备。 | W08 仍指向 `B1`。J02 可查看任务及失败原因；草稿和送审值保留对应修订 ID。 |
| 模拟文件暂存失败 | 在激活前令 `F2` 传输或校验失败，W10 查失败原因。 | 甲继续提供 `F1`，乙的原路由仍提供 `B1 → F1`。失败作业留有可重新执行的同一命令。 |
| 重试并验证线上 | W11 携带该版本的预期代数和幂等键重试，随后 S04 比较代数并切换。若激活回执丢失，经 S05 对账。 | W08 指向乙的新版本 `B2`，代数增加一次，乙原二维码解析到 `B2 → F2`，甲仍读 `A1 → F1`。 |
| 完整一期回滚 | W12 选 `B1`，验证该历史版仍可访问 `F1` 后创建一个新的回滚发布记录。 | 乙原地址继续有效，当前内容恢复为 `B1` 对应冻结资料，再增加一次代数。甲的线上版本及历史均保持自己的记录。 |

### 10.2 模块联调清单

| 模块 / 规划阶段 | 联调路径 | 检验重点 |
| --- | --- | --- |
| M01–M03 / 02、05 | A01 → A02 → A04 → G01 → D01、D05、D09。首次录入走 D10 或 B02 → B03 → B05 | 多员工独立会话，跨品牌工作区查看，品牌归属错配 404；子账号不可调管理员命令，降级或停用后旧会话和任务失权。 |
| M04–M06 / 03、07–09 | F01 → 传输 → F03 → F04 → F06 → C03 → C05 → C04 → C08；模板用 C09 预计算影响 | 同哈希物理文件复用，同名异文件不覆盖；已发布历史引用保留。排序与显隐保留字段值、稳定行键以及附件版本。两个编辑者持旧 ETag 时，至多一个保存成功。 |
| M07–M08 / 06、09 | T04 → J02 → T02/T05 → T06 → W02 → W06 → W07 → J02 → W08/W10 | 增量翻译，原文变更和迟到结果并发，人工译文可追溯。同轮修改人及提交人不能自审。两位合格管理员同时决定只成功一次。 |
| M08–M09 / 03、06、09 | 紧急 W03 或一期 W07 → S01–S05 → P01/P03；失败 W11，回滚 W12 | 接收端先验证再切换，实际域名和已发布附件对上品牌、型号、颜色和批次。切换后断线先查回执。首次回读失败时撤回候选公开入口，历史存在时按代数补偿；内网中断时旧可用网页仍能访问。 |
| M10–M11 / 02.06、04、10 | Q02A → D09/D11 → Q02/Q01 → Q04 → Q06/Q05 → Q07；批量输入用 B01–B05，数据导出用 B06 | 02.06 首占只登记 `reserved`，重复请求同址且不新增审计；04 阶段量产码再指向真实 HTTPS 页面。每批 PNG、SVG 独立解码、逐字符比较 URL、抽验身份，1,000 个批次码及文件哈希可追溯。5,000 行导入全量预检、全有或全无写入草稿，重复确认重放只得到原结果。停用员工无法取私有下载。 |
| M12–M13 / 11–13 | O01–O04 读统计，O05–O16 验告警，O17–O21 验保留、恢复和教程 | 启用前及缺失时段有说明，不填零。双渠道确实送达。恢复验收以实际旧二维码、权限和文件哈希为证。 |
| M14 / 14 | E01–E21 按各项书面确认后启用 | 可选标签只供内部筛选。支持内容独立启用索引。售后先核定外部系统、消费者身份、授权和留存。 |

### 开发前核对的项目参数

1. 用真实样本确认批号唯一范围、导入列约定及历史地址清单。后端保留实际批号原始字符串，域名和路径一旦发码就维持永久映射。
2. 记录首发品牌资料、受认可的语言、域名和附件。生产文件字节限额、导入时间、并发、下载量和保留窗口由合同或运行配置提供。验收保留 5,000 行和 1,000 个批次两个原稿基线。
3. 确认对象存储账号、发布服务受信网络和受限凭据、翻译服务及预算、MFA 策略和通知渠道。公开域名、员工入口及发布控制入口各按角色部署。
4. 确认统计采集时间、隐私口径、去重及保留策略、备份恢复时间/恢复点要求。选配第三方的具体字段和凭据按书面确认的集成合同冻结。
5. 实现时保持 OpenAPI 操作编号、本文路径、错误码与测试相互可追溯。字符串路径如 `/support/search` 在参数化路由之前注册，固定地址空间应拒绝占用已发行的批次地址。
