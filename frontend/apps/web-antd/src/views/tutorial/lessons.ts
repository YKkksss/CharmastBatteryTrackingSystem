export interface Step {
  title: string;
  detail: string;
  frame: string;
  target: [number, number, number, number];
}

export interface Lesson {
  id: string;
  title: string;
  summary: string;
  path: string;
  permission: string;
  module: string;
  steps: Step[];
  questions: [string, string][];
}

export const lessons: Lesson[] = [
  {
    id: 'model',
    title: '新建型号',
    module: '型号管理',
    path: '/manage/models',
    permission: 'page.models',
    summary: '为 Charmast 建立一条型号档案，核对内部标识与对外展示的信息。',
    steps: [
      {
        frame: 'models-add',
        target: [1337, 92, 110, 32],
        title: '打开新建窗口',
        detail: '进入「型号管理」，先搜索品牌型号，确认没有重复档案，再点击右上角的「新建型号」。',
      },
      {
        frame: 'create-brand',
        target: [490, 445, 254, 32],
        title: '选择品牌',
        detail: '在「品牌」中选择 Charmast。品牌决定了新二维码默认使用哪一套扫码页模板。',
      },
      {
        frame: 'create-model',
        target: [486, 496, 548, 32],
        title: '填写品牌型号',
        detail:
          '填写对外使用的型号 CM-100。工厂型号仅供内部识别，可以留空；稳定型号标识由系统分配。',
      },
      {
        frame: 'create-save',
        target: [961, 683, 110, 32],
        title: '保存型号',
        detail: '核对品牌和型号后点击「保存型号」。若有颜色录入权限，可按需填写颜色，本例留空。',
      },
      {
        frame: 'models-created',
        target: [452, 281, 153, 56],
        title: '核对新档案',
        detail:
          '在型号列表中找到 Charmast 的 CM-100。建档和生成二维码是两个步骤，接下来进入这条型号的编辑页。',
      },
    ],
    questions: [
      [
        '工厂型号会出现在消费者扫码页吗？',
        '不会。工厂型号是内部选填字段。对外展示的型号请在扫码页预览中核对。',
      ],
      [
        '找不到目标品牌怎么办？',
        '先检查当前选中的品牌和品牌是否在用，再请管理员核对你的品牌范围与建档权限。',
      ],
      [
        '为什么没有稳定型号标识输入框？',
        '新建时由系统自动分配，无需手动填写，也不需要用工厂型号代替。',
      ],
    ],
  },
  {
    id: 'qr',
    title: '新建与复用二维码',
    module: '型号管理',
    path: '/manage/models',
    permission: 'page.models',
    summary: '为同一型号生成第二个二维码，复用第一批次的资料并保留独立草稿。',
    steps: [
      {
        frame: 'models-edit',
        target: [1201, 297, 52, 24],
        title: '编辑目标型号',
        detail: '在「型号管理」找到 CM-100，点击该行的「编辑」，进入右侧「型号详情」抽屉的「二维码管理」。',
      },
      {
        frame: 'codes-add',
        target: [1364, 237, 124, 32],
        title: '新建二维码',
        detail:
          '点击「新建二维码」。首个二维码只需填写标识，默认继承品牌已生效的模板。这里假设第一批次已有可用资料。',
      },
      {
        frame: 'copy-name',
        target: [526, 414, 428, 22],
        title: '填写二维码标识',
        detail: '输入「第二批次」。同一型号下标识不能重复，不同型号可以使用相同的标识。',
      },
      {
        frame: 'copy-source',
        target: [654, 457, 114, 22],
        title: '选择资料来源',
        detail:
          '选择「复用已有扫码页」。若要从品牌预填内容开始，保留「品牌默认模板」，直接生成即可。',
      },
      {
        frame: 'copy-version',
        target: [530, 586, 86, 22],
        title: '核对复用版本',
        detail:
          '选择「第一批次」。当生效版和已保存草稿都可用时，可指定版本。这里选「当前生效版」，避免把尚未发布的改动带过来。',
      },
      {
        frame: 'copy-generate',
        target: [904, 733, 102, 32],
        title: '生成二维码',
        detail:
          '确认来源和标识后点击「生成二维码」。新页面独立保存，不会改写来源二维码的地址、图片或页面。',
      },
      {
        frame: 'codes-draft',
        target: [1097, 362, 40, 22],
        title: '检查独立草稿',
        detail:
          '核对「第二批次」的状态为草稿。进入新扫码页修改实际差异，原来的「第一批次」仍然是已发布状态。',
      },
    ],
    questions: [
      [
        '为什么没有复用选项？',
        '只有同一型号下存在可用的扫码页资料时才可以复用。首次生成时使用品牌已生效的默认模板。',
      ],
      [
        '修改新页面会影响旧二维码吗？',
        '不会。复用的是创建时所选版本的资料副本，之后两个页面分别编辑、分别发布。',
      ],
      [
        '二维码标识重复怎么办？',
        '在同一型号下使用不同标识，例如「第一批次」「第二批次」。二维码标识不是固定访问地址。',
      ],
    ],
  },
  {
    id: 'publish',
    title: '编辑扫码页与发布',
    module: '链接与二维码',
    path: '/manage/links',
    permission: 'page.links',
    summary: '以维护专员提交、管理员审核为例，完成资料修改、多语言核对和上线验证。',
    steps: [
      {
        frame: 'codes-open',
        target: [841, 352, 94, 24],
        title: '打开扫码页',
        detail:
          '在「链接与二维码」按型号或二维码标识查找「第二批次」，点击二维码图片下方的「编辑扫码页」。',
      },
      {
        frame: 'edit-title',
        target: [42, 619, 175, 32],
        title: '补充扫码页资料',
        detail:
          '资料语言为英语时，选择「01 · Basic information」，在 Battery name 填写电池名称。核对摘要及其他栏目，在「11 相关合规文件」检查附件。',
      },
      {
        frame: 'edit-save',
        target: [1280, 900, 110, 32],
        title: '保存草稿',
        detail: '核对字段显隐和必填项后保存草稿。保存不等于发布，消费者还看不到这次修改。',
      },
      {
        frame: 'translate-language',
        target: [648, 709, 66, 24],
        title: '按需翻译',
        detail:
          '在翻译面板找到德语，点击「翻译」。已有译文时按钮显示「重新翻译」，会覆盖该语言的旧译文。无需完成全部 25 种语言。',
      },
      {
        frame: 'preview-preview',
        target: [1438, 71, 66, 24],
        title: '检查预览',
        detail: '回到「扫码页设置」，切换「手机」和「桌面」查看右侧预览。先核对英语原文，再从「资料语言」切换至已翻译的语言，逐项检查名称、警告和附件。',
      },
      {
        frame: 'edit-submit',
        target: [1398, 900, 110, 32],
        title: '提交申请',
        detail:
          '维护专员点击「提交申请」。管理员遇到需要审核的版本时点击「提交审核」；仅在允许直接发布时显示「确认发布」。',
      },
      {
        frame: 'review-view',
        target: [1352, 369, 60, 32],
        title: '查找待审核记录',
        detail: '审批管理员进入「审核中心」的「业务资料审核」，核对型号和二维码标识，在待审核记录右侧点击「查看」。',
      },
      {
        frame: 'review-approve',
        target: [1254, 869, 102, 32],
        title: '管理员审批',
        detail:
          '在「型号二维码审核详情」核对送审内容。无误后点击「批准并发布」，有问题则填写审核说明并点击「退回修改」。',
      },
      {
        frame: 'codes-live',
        target: [1091, 362, 52, 22],
        title: '验证发布结果',
        detail:
          '审批通过后还要等待发布完成。确认状态变为「已发布」，再用手机扫描第二批次二维码，核对页面语言、资料及附件。',
      },
    ],
    questions: [
      [
        '为什么显示修改待发布，审核中心却没有记录？',
        '保存草稿不会自动创建审核项。核对提交按钮和当前状态，按角色提交申请或提交审核，再到「我的申请」查看。',
      ],
      [
        '需要把 25 种语言全部翻译完吗？',
        '不需要。根据实际销售地区选择语言，检查已启用的译文是否与最新原文一致。',
      ],
      [
        '审批通过但发布失败怎么办？',
        '先查看失败提示与消息中心的任务信息。排除原因后由管理员重试发布，确认公开页已更新，不要重新生成二维码。',
      ],
    ],
  },
  {
    id: 'export',
    title: '下载与批量导出二维码',
    module: '链接与二维码',
    path: '/manage/links',
    permission: 'page.links',
    summary: '下载 CM-100 的单张二维码，或将两个批次打包成 ZIP 文件。',
    steps: [
      {
        frame: 'export-open',
        target: [856, 285, 63, 63],
        title: '打开二维码预览',
        detail: '在「链接与二维码」找到 CM-100 的「第二批次」，点击二维码图片。',
      },
      {
        frame: 'export-single',
        target: [680, 368, 182, 30],
        title: '下载单张二维码',
        detail: '核对固定地址，点击「下载 PNG」或「下载 SVG」。只需单张时，到这里就完成了。',
      },
      {
        frame: 'export-check',
        target: [305, 322, 16, 133],
        title: '勾选多个二维码',
        detail: '关闭预览，勾选「第一批次」和「第二批次」左侧的复选框。',
      },
      {
        frame: 'export-bulk',
        target: [1164, 92, 152, 32],
        title: '批量导出',
        detail: '点击右上角「批量导出二维码」。任务完成后，浏览器会自动下载 ZIP 码包。',
      },
      {
        frame: 'export-view',
        target: [1216, 97, 84, 22],
        title: '查看导出结果',
        detail: '点击「查看导出结果」，在新标签页核对任务状态和导出数量。',
      },
      {
        frame: 'export-zip',
        target: [343, 244, 135, 32],
        title: '补下载 ZIP 码包',
        detail: '若浏览器没有自动下载，在有效期内点击「下载 ZIP 码包」，无需重新生成二维码。',
      },
    ],
    questions: [
      [
        '为什么没有批量导出按钮？',
        '先勾选至少一行。如果没有复选框，请联系管理员核对批量导出权限，单张下载和批量导出是两项不同的权限。',
      ],
      [
        '一次可以导出多少张二维码？',
        '每次最多导出 1000 张。超过上限时，分成多次导出并分别核对码包。',
      ],
      [
        '导出会改变印刷好的二维码地址吗？',
        '不会。导出只下载已生成的二维码，不改变固定地址，也不会发布尚未生效的扫码页修改。',
      ],
    ],
  },
];

export function searchLessons(query: string) {
  const term = query.trim().toLowerCase();
  if (!term) return [];
  return lessons.flatMap((lesson) =>
    [
      { title: lesson.title, text: lesson.summary, step: 0 },
      ...lesson.steps.map(({ title, detail }, step) => ({ title, text: detail, step })),
      ...lesson.questions.map(([title, text], question) => ({ title, text, question })),
    ]
      .filter(({ title, text }) =>
        [title, text].some((value) => value.toLowerCase().includes(term)),
      )
      .map((result) => ({ lesson, ...result })),
  );
}
