# 员工管理前端

本目录使用 Vue Vben Admin 的 Ant Design Vue 应用对接本项目的 FastAPI。员工页面入口位于 [apps/web-antd](./apps/web-antd/)，共享布局、表单、权限和路由工具在 `packages/`，构建和代码检查配置在 `internal/`。消费者扫码页由公开服务单独发布。

## 本机启动

使用 Node.js 22.18 及以上的 22.x 或 24.12 及以上的 24.x 版本，包管理器为 `pnpm@11.16.0`。先按后端说明启动 FastAPI、应用数据库迁移和创建本机管理员，再在 `frontend/` 目录执行以下 PowerShell 命令。[后端启动与开户](../backend/README.md#本机开发)

```powershell
pnpm install --frozen-lockfile
pnpm dev
```

打开 `http://127.0.0.1:5666`，填写员工用户名和密码，按提示拖动 Vben 滑块，再提交登录。登录后从列表选择品牌。浏览器刷新时，通过服务端会话恢复登录，当前标签页恢复已选的品牌。结束调试时按 `Ctrl+C`。

滑块由 Vben 登录表单校验。FastAPI 负责验证员工凭据、请求来源和 CSRF，并限制登录尝试次数。

页面重新加载时会向后台恢复员工会话。网络中断或后端重启时，页面保留原访问地址，在「暂时无法连接后台」自动重试一次，也可点击「重试连接」。服务恢复且会话仍有效时会回到原页面。服务确认会话无效时进入员工登录页。

当前侧栏的工作台、型号与颜色、批次列表是平级入口。详情和编辑从列表进入。工作台和建档页面共享本标签页的品牌选择，建档页在标题区提供切换控件。桌面页面按 Pencil 画板使用居中正文，上限 1440 px，表格在自身容器内滚动。[桌面设计清单](../docs/ui-design/前端页面清单与交互设计.md#module-a22)

在型号详情点击「编辑型号默认资料」维护下一批次可复用的基础字段。批次建档抽屉选择型号和颜色后，可查看并带入默认资料，也可直接填写批次自己的值。保存后在批次详情核对建档来源和草稿版本。默认来源在建档途中更新时，重新加载来源会保留已经录入的字段。

管理员可从品牌的「批次列表」进入「多行录入」，逐行编辑或粘贴 Excel 表格和 CSV 文本。可先下载表头模板；批号列在 Excel 中按文本保存，以保留前导零。点击「开始预检查」查看每行结果，按问题行返回修改或下载错误清单。全部通过时可确认保存为独立草稿，结果页可打开对应的批次详情。[录入和结果设计](../docs/ui-design/前端页面清单与交互设计.md#ui-a30)

批次详情的「版本与状态」显示固定访问地址。品牌的正式域名完成验证并启用后，管理员可确认分配并复制链接。固定地址已分配的批次继续沿用该地址，线上状态单独显示。[固定链接接口](../docs/项目接口API详细设计.md#batch-link-api)

## 与 FastAPI 联调

员工端使用同源 `/api/v1`，开发代理默认指向 `http://127.0.0.1:3000`。如果后端使用其他本机端口，启动前设置 `$env:PBDMPS_API_TARGET = 'http://127.0.0.1:3319'` 等对应地址。本机回环 HTTP 调试按后端说明在 API 进程显式开启。正式管理入口使用 HTTPS 和服务端会话。

使用测试账号做浏览器联调时，选独立浏览器配置或独立主机名。同一浏览器配置中，同主机名的不同端口共享会话 Cookie，测试登录会覆盖员工后台的会话。

## 构建和检查

| 命令 | 用途 |
| --- | --- |
| `pnpm build` | 生成 Antdv 生产静态资源，输出到 `apps/web-antd/dist/`。生产环境由员工入口将同源 `/api/` 请求转发给 FastAPI。 |
| `pnpm preview` | 本机预览已构建的静态资源。登录联调使用开发代理或带 API 的部署环境。 |
| `pnpm check:type` | 检查工作区的 TypeScript 类型。 |

第三方文件保留原始许可和版权声明，见[模板许可证](./LICENSE)和[项目第三方开源许可清单](../docs/第三方开源许可清单.md)。

## 上游开发参考

以下源码来自最初引入的 Vue Vben Admin 提交 `1b46346`，集中放在前端工作区外，按需查阅。

- Antdv 的组件示例及页面入口。[示例页](../references/vue-vben-admin/apps/web-antd/src/views/demos/antd/index.vue) · [示例路由](../references/vue-vben-admin/apps/web-antd/src/router/routes/modules/demos.ts)
- Playground 示例包含表单、表格和弹窗等组件用法。[示例源码](../references/vue-vben-admin/playground/src/views/)
- 官方指南和组件文档的 Markdown 原稿及配套素材。[文档源码](../references/vue-vben-admin/docs/src/) · [参考源码许可证](../references/vue-vben-admin/LICENSE)
