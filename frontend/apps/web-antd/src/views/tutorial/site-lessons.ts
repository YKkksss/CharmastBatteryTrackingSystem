import type { Lesson } from './lessons';

export const brandLesson: Lesson = {
  id: 'brand',
  title: '品牌管理与网站绑定',
  module: '品牌管理',
  path: '/manage/brands',
  permission: 'page.brands',
  summary: '维护品牌名称、官网、展示标识和后台资料，再检查网站绑定状态。',
  steps: [
    {
      frame: 'actual-sites-list',
      target: [14, 177, 195, 46],
      title: '进入品牌管理',
      detail:
        '从左侧「品牌管理」进入，在品牌卡片核对名称、代码和拟发布域名。官网链接与消费者扫码页域名是两项不同的设置。',
    },
    {
      frame: 'actual-sites-list',
      target: [695, 422, 66, 24],
      title: '编辑目标品牌',
      detail:
        '点击目标品牌卡片下方的「编辑」。右侧抽屉包含「基础信息」「品牌扫码页模板」和「网站绑定」。',
    },
    {
      frame: 'actual-sites-basic',
      target: [1526, 216, 536, 171],
      title: '填写公开名称与官网',
      detail:
        '在「基础信息」里确认拟公开名称和品牌官网。官网需要完整的 HTTPS 链接，例如 https://www.charmast.com，供消费者跳转。',
    },
    {
      frame: 'actual-sites-basic',
      target: [1526, 412, 536, 84],
      title: '核对拟发布子域名',
      detail:
        '「品牌子域名」用于扫码地址，例如 service.charmast.com。请使用运维确认的地址；填好这里并不代表域名核验已经通过。',
    },
    {
      frame: 'actual-sites-basic',
      target: [2086, 217, 429, 395],
      title: '设置品牌标识',
      detail:
        '在「品牌 Logo」下从文件库选择图片，或上传符合提示的图片。可另选网站图标，在左侧设置品牌主色、Logo 展示宽度及跳转地址。',
    },
    {
      frame: 'actual-sites-basic',
      target: [1506, 721, 1029, 342],
      title: '核对后台资料',
      detail:
        '「对内工作区资料」用于后台区分品牌。核对品牌代码、后台显示名称和内部说明，不要把内部备注写入公开名称。',
    },
    {
      frame: 'actual-sites-basic',
      target: [2320, 1209, 138, 32],
      title: '保存基础信息',
      detail:
        '修改后点击底部「保存基础信息」。新增网站绑定会读取已保存的品牌官网，如果提示缺少官网，请先在这里补齐并保存。',
    },
    {
      frame: 'actual-sites-basic',
      target: [1717, 80, 68, 39],
      title: '打开网站绑定',
      detail:
        '点击抽屉上方「网站绑定」。左边的「品牌扫码页模板」用于维护新二维码的默认资料，不是域名设置。',
    },
    {
      frame: 'actual-sites-ready',
      target: [1504, 137, 1030, 176],
      title: '核对绑定信息',
      detail:
        '从「发布域名」下拉框选择要查看的域名，核对所属品牌、官网、网站平台和状态。没有绑定时点击「新增绑定」。具体操作见「网站绑定与 SEO 公开入口」。',
    },
  ],
  questions: [
    ['品牌官网和发布域名有什么不同？', '品牌官网是跳转目的地，发布域名是消费者扫描二维码时访问的主机名。'],
    ['为什么不能新增绑定？', '确认品牌处于可用状态，并先在基础信息中保存品牌官网。没有操作权限时联系管理员。'],
    ['保存品牌资料会直接修改扫码页吗？', '保存基础信息不等于重新发布扫码页。已有二维码地址保持不变。'],
  ],
};

export const sitesLesson: Lesson = {
  id: 'sites',
  title: '网站绑定与 SEO 公开入口',
  module: '品牌管理',
  path: '/manage/brands',
  permission: 'page.sites',
  summary: '绑定消费者扫码页的发布域名，核对访问与收录规则，并按需登记 Search Console 验证进度。',
  steps: [
    {
      frame: 'actual-sites-list',
      target: [1880, 121, 110, 32],
      title: '打开域名总览',
      detail:
        '在「品牌管理」右上角点击「域名总览」。这里可以跨品牌查询已经登记的扫码页子域名。只需要查看 SEO 规则时，可直接点目标行的「SEO 与公开入口」。',
    },
    {
      frame: 'actual-sites-overview',
      target: [715, 540, 1130, 32],
      title: '查找目标域名',
      detail:
        '按品牌、发布域名、网站平台或绑定状态筛选。核对行内的品牌及发布域名，再看 HTTPS 是否通过、最近一次核验是什么时间。',
    },
    {
      frame: 'actual-sites-overview',
      target: [1654, 662, 58, 24],
      title: '查看已有绑定',
      detail:
        '点击该行「查看绑定」，进入品牌的「网站绑定」页签。已有正确绑定时无需重复新增，可直接查看核验项目。',
    },
    {
      frame: 'actual-sites-basic',
      target: [1717, 80, 68, 39],
      title: '首次绑定的入口',
      detail:
        '首次配置可从品牌卡片点「编辑」，在「基础信息」先保存品牌官网，再切换到「网站绑定」。请先让域名管理人员确认子域名解析和 HTTPS 证书已就绪。',
    },
    {
      frame: 'actual-sites-ready',
      target: [2426, 138, 110, 32],
      title: '新增绑定',
      detail:
        '点击右上角「新增绑定」。有多条记录时先展开「发布域名」检查现有地址，避免重复登记。以下以管理员操作为例。',
    },
    {
      frame: 'actual-sites-add',
      target: [1020, 365, 520, 520],
      view: [1020, 365, 520, 520],
      title: '填写域名与网站平台',
      detail:
        '核对品牌，发布域名只填完整主机名，不带 https://、路径或二维码参数。官网链接来自已保存的基础信息，网站平台按官网实际技术选择。',
    },
    {
      frame: 'actual-sites-add',
      target: [1386, 833, 130, 32],
      view: [1020, 365, 520, 520],
      title: '保存待验证绑定',
      detail:
        '检查拼写后点击「保存待验证绑定」。保存会固定域名与所属品牌，不能在编辑时改成别的域名。维护专员如看到申请表，请填写原因并提交审核。',
    },
    {
      frame: 'actual-sites-ready',
      target: [1505, 138, 388, 32],
      title: '选择需要核验的域名',
      detail:
        '回到网站绑定，在顶部下拉框选择刚保存的发布域名。对照下方绑定信息确认品牌、官网和域名都正确。',
    },
    {
      frame: 'actual-sites-ready',
      target: [2426, 347, 110, 32],
      title: '重新核验',
      detail:
        '管理员点击「重新核验」，等待核验完成。若状态仍在核验中，可稍后点上方「刷新」，不用重复提交。',
    },
    {
      frame: 'actual-sites-ready',
      target: [1505, 394, 1031, 108],
      title: '核对三项结果',
      detail:
        '依次查看 DNS 解析、HTTPS 证书和公开品牌身份。若有失败，把具体提示和域名交给运维，修正解析、证书或站点配置后重新核验。',
    },
    {
      frame: 'actual-sites-ready',
      target: [1505, 517, 1031, 91],
      title: '查看核验记录',
      detail:
        '核对最近一条记录的时间和结果。图中为已验证示例，还要确认 HTTPS 证书在有效期内。',
    },
    {
      frame: 'actual-sites-ready',
      target: [2384, 190, 152, 32],
      title: '启用新发码域名',
      detail:
        '验证通过且证书有效后，点击「启用新发码域名」。若按钮显示「暂停新发码」，说明当前域名已在使用，无需再次启用。',
    },
    {
      frame: 'actual-sites-enable',
      target: [1072, 100, 416, 160],
      title: '确认新发码入口',
      detail:
        '核对提示后点「确认」。该域名将用于以后分配的地址；暂停或切换新发码入口都不会重写已有二维码的地址。',
    },
    {
      frame: 'actual-sites-ready',
      target: [2238, 190, 138, 32],
      title: '维护已有绑定资料',
      detail:
        '仅更新网站平台时，选好域名后点击「编辑绑定资料」。若要更换发布域名，请另外新增绑定并完成核验。',
    },
    {
      frame: 'actual-sites-edit',
      target: [1020, 391, 520, 468],
      view: [1020, 391, 520, 468],
      title: '检查并保存修改',
      detail:
        '品牌和发布域名不能修改。核对基础信息带入的官网，选择对应的网站平台，点「保存」。变更后回到绑定信息复核状态。',
    },
    {
      frame: 'actual-sites-ready',
      target: [1505, 645, 153, 24],
      title: '展开 SEO 与公开入口',
      detail:
        '向下找到「核验记录」下方的「SEO 与公开入口」，点击左侧三角形展开。这里显示访问和搜索引擎收录规则，不是扫码页内容预览。',
    },
    {
      frame: 'actual-sites-seo',
      target: [2150, 548, 138, 32],
      title: '核对生效策略',
      detail:
        '点击「核对生效策略」重新读取当前品牌的规则。下方「页面类型」可筛选查看不同入口。',
    },
    {
      frame: 'actual-sites-seo',
      target: [1506, 662, 1029, 330],
      title: '读懂访问和收录规则',
      detail:
        '已发布的消费者扫码页用完整地址访问，保留 qr 参数。禁止收录（noindex）不等于不能访问。单独打开域名首页或不完整路径返回 404 是预期行为。',
    },
    {
      frame: 'actual-sites-seo',
      target: [2296, 548, 240, 32],
      title: '查看 Search Console 接入说明',
      detail:
        '仅需核对公开访问规则时，到上一步即可。需要登记 Google 站点所有权时，点「查看 Search Console 接入说明」。',
    },
    {
      frame: 'actual-sites-guide',
      target: [1020, 496, 520, 258],
      title: '在外部完成所有权验证',
      detail:
        '由域名负责人在 Search Console 中添加对应子域名的网域资源，按提示配置 DNS 验证记录并完成验证。关闭说明后回到本系统登记结果。',
    },
    {
      frame: 'actual-sites-seo',
      target: [2381, 1030, 138, 32],
      title: '编辑接入记录',
      detail:
        '在规则表下方核对已验证域名。管理员点击「编辑接入记录」。这里只登记接入进度，并不会替你向 Google 发起验证。',
    },
    {
      frame: 'actual-sites-record',
      target: [1020, 400, 520, 450],
      view: [1020, 400, 520, 450],
      title: '核对登记信息',
      detail:
        '确认登记状态、资源域名和验证依据。如果没有可选域名，先回到「网站绑定」完成该域名的核验。',
    },
    {
      frame: 'actual-sites-states',
      target: [1044, 517, 472, 104],
      view: [1020, 400, 520, 450],
      title: '选择真实验证进度',
      detail:
        '还未开始选「未接入」；正在等待外部验证选「待验证」；仅在外部确认成功后选「已登记验证通过」。',
    },
    {
      frame: 'actual-sites-recorded',
      target: [1452, 798, 64, 32],
      view: [1020, 400, 520, 450],
      title: '填写验证依据并保存',
      detail:
        '登记通过时选择已核验的资源域名，写明核对日期、结果或内部记录号后点「保存」。不要粘贴密钥或账号密码。',
    },
    {
      frame: 'actual-sites-seo',
      target: [1522, 1074, 997, 90],
      title: '复核接入记录',
      detail:
        '回到接入记录核对登记状态、资源域名、时间和依据。图中是待验证示例。记录结果不会改变消费者扫码页的收录规则。',
    },
  ],
  questions: [
    ['为什么只打开域名会显示 404？', '域名首页不提供资料目录。请使用已发布二维码对应的完整链接，包括路径和 qr 参数。'],
    ['核验通过后为什么不能直接发码？', '核对证书是否有效，以及该域名是否标有「新发码入口」。仅保存待验证绑定还不能用于新发码。'],
    ['登记验证通过就能被搜索引擎收录吗？', '不会。登记的是域名所有权验证进度，页面能否收录仍由生效规则决定。'],
  ],
};
