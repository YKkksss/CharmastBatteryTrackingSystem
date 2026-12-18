export interface Step {
  title: string;
  detail: string;
  focus: string;
  scene: 'models' | 'create' | 'codes' | 'copy' | 'edit' | 'translate' | 'preview' | 'review';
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
        scene: 'models',
        focus: 'add',
        title: '打开新建窗口',
        detail: '进入「型号管理」，先搜索品牌型号，确认没有重复档案，再点击右上角的「新建型号」。',
      },
      {
        scene: 'create',
        focus: 'brand',
        title: '选择品牌',
        detail: '在「品牌」中选择 Charmast。品牌决定了新二维码默认使用哪一套扫码页模板。',
      },
      {
        scene: 'create',
        focus: 'model',
        title: '填写品牌型号',
        detail:
          '填写对外使用的型号 CM-100。工厂型号仅供内部识别，可以留空；稳定型号标识由系统分配。',
      },
      {
        scene: 'create',
        focus: 'save',
        title: '保存型号',
        detail: '核对品牌和型号后点击「保存型号」。若有颜色录入权限，可按需填写颜色，本例留空。',
      },
      {
        scene: 'models',
        focus: 'created',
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
        scene: 'models',
        focus: 'edit',
        title: '编辑目标型号',
        detail: '在「型号管理」找到 CM-100，点击该行的「编辑」，进入右侧抽屉的「二维码管理」。',
      },
      {
        scene: 'codes',
        focus: 'add',
        title: '新建二维码',
        detail:
          '点击「新建二维码」。首个二维码只需填写标识，默认继承品牌已生效的模板。这里假设第一批次已有可用资料。',
      },
      {
        scene: 'copy',
        focus: 'name',
        title: '填写二维码标识',
        detail: '输入「第二批次」。同一型号下标识不能重复，不同型号可以使用相同的标识。',
      },
      {
        scene: 'copy',
        focus: 'source',
        title: '选择资料来源',
        detail:
          '选择「复用已有扫码页」。若要从品牌预填内容开始，保留「品牌默认模板」，直接生成即可。',
      },
      {
        scene: 'copy',
        focus: 'version',
        title: '核对复用版本',
        detail:
          '选择「第一批次」。当生效版和已保存草稿都可用时，可指定版本。这里选「当前生效版」，避免把尚未发布的改动带过来。',
      },
      {
        scene: 'copy',
        focus: 'generate',
        title: '生成二维码',
        detail:
          '确认来源和标识后点击「生成二维码」。新页面独立保存，不会改写来源二维码的地址、图片或页面。',
      },
      {
        scene: 'codes',
        focus: 'draft',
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
        scene: 'codes',
        focus: 'open',
        title: '打开扫码页',
        detail:
          '在「链接与二维码」按型号或二维码标识查找「第二批次」，点击该行扫码页操作中的「编辑」。',
      },
      {
        scene: 'edit',
        focus: 'title',
        title: '补充扫码页资料',
        detail:
          '核对资料语言、摘要和 01 至 11 栏目。本例修改基础信息中的电池名称，并在「11 相关合规文件」核对附件。',
      },
      {
        scene: 'edit',
        focus: 'save',
        title: '保存草稿',
        detail: '核对字段显隐和必填项后保存草稿。保存不等于发布，消费者还看不到这次修改。',
      },
      {
        scene: 'translate',
        focus: 'language',
        title: '按需翻译',
        detail:
          '在翻译面板找到德语，点击「翻译」。已有译文时按钮显示「重新翻译」，会覆盖该语言的旧译文。无需完成全部 25 种语言。',
      },
      {
        scene: 'preview',
        focus: 'preview',
        title: '检查预览',
        detail: '切换到已翻译的德语，检查名称、警告和附件。原文更新后，逐一核对需要公开的语言。',
      },
      {
        scene: 'edit',
        focus: 'submit',
        title: '提交申请',
        detail:
          '维护专员点击「提交申请」。管理员遇到需要审核的版本时点击「提交审核」；仅在允许直接发布时显示「确认发布」。',
      },
      {
        scene: 'review',
        focus: 'approve',
        title: '管理员审批',
        detail:
          '由具备审批权限的管理员在审核中心打开该记录，核对送审内容。无误后点击「审批通过」，有问题则填写原因并退回修改。',
      },
      {
        scene: 'codes',
        focus: 'live',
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
