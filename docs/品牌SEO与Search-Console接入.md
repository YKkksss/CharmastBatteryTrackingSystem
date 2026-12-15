# 品牌 SEO 与 Google Search Console 接入

甲方 v1.5 §6 要求按品牌配置 SEO，附 Search Console 接入步骤。员工在「品牌管理 → 编辑 → 网站绑定」展开「SEO 与公开入口」，或从「域名总览」对应行直接进入，查看页面规则、已核验的域名和登记状态。「核对生效策略」刷新后台保存的策略，不会向 Google 发起查询。管理员可以登记进度、已验证资源的域名及验证依据。数据库按品牌保留一条接入记录，在域名切换或另一个历史域名纳入验收时，可更新记录中的资源与验收编号。[甲方需求 §6](./外包开发需求与验收标准-最新版.md#6-seo-与公开入口规则) · [B25 设计](./ui-design/前端页面清单与交互设计.md#ui-b25)

| 品牌 | 计划用于一期接入的网域资源 |
| --- | --- |
| Charmast | `service.charmast.com` |
| VRURC | `service.vrurcpower.com` |
| Veger | `service.vegerpower.com` |
| Orfeika | `service.orfeika.com` |
| Coowisty | `service.coowisty.com` |
| Viyisi | `service.viyisilife.com` |

## 所有权验证

1. 在员工端「网站绑定」完成对应服务域名的 DNS、HTTPS 和品牌身份核验。用甲方持有的 Google 账号登录 Search Console，选择「添加资源 → 网域」，以表中的消费者子域名为资源名。输入主机名即可，去掉协议和路径。[添加网站资源](https://support.google.com/webmasters/answer/34592?hl=zh-Hans)
2. 按 Google 显示的记录类型、名称和值，把验证记录加到相应权威 DNS 区域。通常选择 TXT。若该主机已有业务 CNAME，选择 Google 提供的单独验证 CNAME 并使用其给出的记录名，保留现有业务解析。[所有权验证步骤](https://support.google.com/webmasters/answer/9008080?hl=zh-Hans)
3. 待 DNS 生效，在 Search Console 点击「验证」。将所有权结果、核验日期或验收记录编号登记在对应品牌页面。保留 DNS 验证记录以供 Google 复核，甲方可在 Search Console 中管理协作者权限。[用户和权限](https://support.google.com/webmasters/answer/7687615?hl=zh-Hans)
4. 在「网址检查」中输入属于该资源的完整已发布地址。新二维码带有效的 `qr` 参数。核对匿名响应、实时测试的收录规则、历史码实际目标，并记录核验日期。第一阶段 `/sitemap.xml` 返回 404，无站点地图提交。[网址检查工具](https://support.google.com/webmasters/answer/9012289?hl=zh-Hans)

## 一期验收

| 验收路径 | 预期 |
| --- | --- |
| 员工端的品牌 SEO | 员工可查看，管理员可登记。A 品牌的更新只反映到 A。并发更新要求核对最新版本 |
| 已发布的完整新二维码地址 | 匿名 GET/HEAD 返回 200 和 `X-Robots-Tag: noindex`。无效或缺少 `qr` 返回 404 |
| 已发旧版静态批次地址 | 按原 Host 和完整批次路径打开，带 `X-Robots-Tag: noindex`。登记表中的任意历史别名须用原码在源站逐条核实 |
| 语言切换与缺译回退 | 保留原域名、路径及 `qr`、`source=qr`、UTM 等访问上下文。缺译按有效发布版本回退。新生成的快照在语言菜单中保留访问参数 |
| 域名根路径、上级路径和 `/sitemap.xml` | HTTP 404，响应无型号或批次目录 |
| 员工后台、草稿、预览 | 保留员工认证及权限校验，响应发送 `noindex` |
| 测试示例、选配支持中心 | 测试示例禁止收录并排除于正式站点地图。支持中心收录策略由甲方确认后按页面类型启用 |

本机回归使用隔离 PostgreSQL、Nginx、合成批次与 `.test` 域名。真实资源验证由甲方的 Google 账号与 DNS 管理人员按上述步骤完成。公网交接逐品牌检查签发域名，逐码复核实际样件和历史入口。[批次二维码生成与验收标准](./批次二维码生成与验收标准.md)
