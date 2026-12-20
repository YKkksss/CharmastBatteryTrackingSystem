import type { Step } from './lessons';

export const modelSteps: Step[] = [
  {
    frame: 'actual-model-import-actions',
    target: [1848, 92, 146, 32],
    view: [1550, 82, 574, 190],
    title: '从 Excel 导入型号和资料',
    detail:
      '如果已经整理好扫码页资料，在「型号管理」右上角点击「导入/导出Excel」。只想按行批量登记品牌型号时，也可以直接看后面的「快速建档」。',
  },
  {
    frame: 'actual-model-excel',
    target: [1494, 452, 197, 32],
    view: [820, 344, 920, 561],
    title: '下载 Excel 导入示例模板',
    detail:
      '点击「下载Excel导入示例模板」。每张工作表填写一个型号，在 C 列填入品牌和品牌型号。浅绿色单元格已有预填值，需要调整时再修改。',
  },
  {
    frame: 'actual-model-excel',
    target: [844, 628, 329, 166],
    view: [820, 522, 920, 382],
    title: '判断是否需要默认品牌',
    detail:
      '新版模板直接在工作表内填品牌，这里留空即可。只有使用没填品牌的旧版工作表时，才需要从「默认品牌」中选择对应品牌。',
  },
  {
    frame: 'actual-model-excel',
    target: [844, 843, 130, 22],
    view: [820, 603, 920, 302],
    title: '选择是否同时生成二维码',
    detail:
      '要把资料带入扫码页，请保留「同时生成二维码」勾选。每张工作表会生成一个二维码和一份独立草稿。没有生成权限时，此项不可勾选。',
  },
  {
    frame: 'actual-model-excel-only',
    target: [844, 843, 270, 42],
    view: [820, 603, 920, 302],
    title: '只建型号时取消勾选',
    detail:
      '取消勾选后，窗口下方会提示只建档型号，忽略 Excel 中的扫码页资料。这里以同时导入资料为例，重新勾选后继续。',
  },
  {
    frame: 'actual-model-excel',
    target: [1193, 628, 523, 166],
    view: [820, 521, 920, 384],
    title: '选择或拖入 Excel 文件',
    detail:
      '点击虚线区域选择文件，或把已填好的 .xlsx 拖进来。每次最多 20 个文件，单个不超过 10 MiB，合计不超过 40 MiB。系统会自动检查。',
  },
  {
    frame: 'actual-model-excel-error',
    target: [980, 514, 600, 222],
    title: '处理导入检查错误',
    detail:
      '检查未通过时，先在弹窗查看文件名和原因，再点击「知道了」。例如图中的 .xls 需要在 Excel 中另存为 .xlsx。没有报错可直接核对工作表。',
  },
  {
    frame: 'actual-model-excel-remove',
    target: [1680, 760, 24, 24],
    view: [829, 563, 903, 356],
    title: '移除有问题的文件',
    detail:
      '点击错误文件右侧的垃圾桶图标，从本次导入列表移除旧文件，再将修正后的文件拖入上传区。这个操作不会删除电脑上的原文件。',
  },
  {
    frame: 'actual-model-excel-review',
    target: [861, 851, 838, 81],
    view: [830, 684, 900, 376],
    title: '核对工作表与关键字段',
    detail:
      '逐张查看工作表名称、品牌、品牌型号和处理结果，对照「关键字段核对 · Excel 原文」确认数据。看到「复用已有型号」时，请确认选对了档案。',
  },
  {
    frame: 'actual-model-excel-review',
    target: [1605, 769, 94, 24],
    view: [830, 684, 900, 376],
    title: '展开扫码页资料',
    detail:
      '勾选了「同时生成二维码」时，点击该型号右侧的「查看资料」，展开这张工作表将带入扫码页的字段。',
  },
  {
    frame: 'actual-model-excel-fields',
    target: [870, 936, 820, 52],
    view: [827, 699, 906, 424],
    title: '检查导入的字段值',
    detail:
      '向下滚动查看栏目内容。示例中 PB120 的电池名称为「移动电源 PB120」，额定电压为 3.7 V。发现差异时先修正原表，再重新上传。',
  },
  {
    frame: 'actual-model-excel-fields',
    target: [1603, 1068, 113, 32],
    view: [827, 699, 906, 424],
    title: '确认导入 Excel',
    detail:
      '确认文件和二维码选项无误后，点击右下角「导入Excel」。如果只建型号，完成后直接在型号列表中查找，不会出现二维码结果窗口。',
  },
  {
    frame: 'actual-model-excel-saved',
    target: [1471, 588, 108, 24],
    view: [940, 523, 680, 204],
    title: '打开导入结果预览',
    detail:
      '在「已生成的二维码」中核对品牌型号、文件名、工作表和地址，点击对应行右侧的「扫码页预览」。',
  },
  {
    frame: 'actual-model-excel-dismiss',
    target: [1532, 675, 64, 32],
    view: [940, 523, 680, 204],
    title: '关闭前面的二维码结果窗口',
    detail:
      '如果已经看见背景里的二维码，但前面仍显示「已生成的二维码」，点击前方窗口右下角的「关闭」。扫码页预览会保留在屏幕上。',
  },
  {
    frame: 'actual-model-excel-preview',
    target: [834, 473, 892, 649],
    view: [810, 410, 940, 776],
    title: '检查生成的扫码页草稿',
    detail:
      '在预览窗口内滚动查看实际排版，核对型号和参数。生成二维码不等于公开发布。检查完点击右下角「关闭」。',
  },
  {
    frame: 'actual-model-quick-actions',
    target: [1752, 92, 88, 32],
    view: [1550, 82, 574, 190],
    title: '打开快速建档',
    detail:
      '如果手头只有一批品牌和型号，点击右上角「快速建档」。这是另一种建档方式，不需要先做上一种 Excel 导入。',
  },
  {
    frame: 'actual-model-quick',
    target: [1455, 522, 194, 32],
    view: [870, 441, 820, 367],
    title: '下载型号快速建档模板',
    detail:
      '点击「下载型号快速建档模板」。保留表头，从第 2 行开始，每行填写品牌、品牌型号和是否生成二维码。这个模板与按工作表填扫码资料的模板不同。',
  },
  {
    frame: 'actual-model-quick',
    target: [894, 587, 772, 142],
    view: [870, 441, 820, 367],
    title: '上传快速建档表格',
    detail:
      '点击或拖入填写好的 .xlsx 文件。系统自动读取各行，每行是否生成二维码以表内选择为准。出现错误时按提示修改，移除旧文件后重新上传。',
  },
  {
    frame: 'actual-model-quick-review',
    target: [894, 705, 772, 152],
    view: [870, 533, 820, 403],
    title: '核对新建、复用与跳过项',
    detail:
      '对照来源行号和标签检查结果。示例中 PB130 将新建并生成二维码，PB100 复用已有型号，不生成新码。标为「重复，将跳过」的行不会重复建档。',
  },
  {
    frame: 'actual-model-quick-review',
    target: [1556, 881, 110, 32],
    view: [870, 536, 820, 400],
    title: '确认建档',
    detail:
      '核对预计生成的二维码数和跳过的重复行数，确认正确后点击「确认建档」。如果按钮不可用，先检查是否有错误或没有有效数据。',
  },
  {
    frame: 'actual-model-quick-saved',
    target: [1545, 622, 108, 24],
    view: [870, 435, 820, 380],
    title: '查看快速建档结果',
    detail:
      '核对顶部汇总和每行处理结果。生成二维码的行会显示固定地址和「扫码页预览」，点击即可查看；未生成二维码的行没有这个入口。',
  },
  {
    frame: 'actual-model-quick-dismiss',
    target: [1602, 763, 64, 32],
    view: [870, 435, 820, 380],
    title: '关闭前面的建档结果窗口',
    detail:
      '如果预览已打开，但仍被「快速建档」结果窗口挡住，点击前方窗口右下角的「关闭」，查看后面的二维码和扫码页。',
  },
  {
    frame: 'actual-model-quick-preview',
    target: [1160, 143, 240, 240],
    view: [810, 63, 940, 465],
    title: '核对新二维码和地址',
    detail:
      '检查上方的固定地址和二维码，有下载权限时可下载 PNG 或 SVG。下方可以查看草稿。关闭预览后，回到型号的「二维码管理」继续编辑。',
  },
  {
    frame: 'actual-model-import-complete',
    target: [673, 281, 1438, 228],
    title: '回到型号列表核对',
    detail:
      '在型号管理列表检查品牌与品牌型号。本例新增了 PB120 和 PB130，PB100 仍为原有档案。需继续完善扫码页时，点击目标型号右侧的「编辑」。',
  },
  {
    frame: 'actual-model-export-entry',
    target: [1578, 92, 166, 32],
    view: [1550, 82, 574, 190],
    title: '找到型号资料导出入口',
    detail:
      '要导出现有型号，请点击右上方的「批量资料导入导出」。「导入/导出Excel」窗口只能下载导入示例模板和导入型号，不能导出现有资料。',
  },
  {
    frame: 'actual-model-export-tab',
    target: [926, 434, 56, 22],
    view: [810, 370, 940, 510],
    title: '切换到导出资料',
    detail:
      '在弹窗顶部点击「导出资料」。如果打开时已经选中这个页签，直接选择要导出的资料范围，不需要上传文件。',
  },
  {
    frame: 'actual-model-export-range',
    target: [842, 638, 428, 32],
    view: [810, 403, 940, 444],
    title: '指定导出的资料范围',
    detail:
      '展开「资料范围」选择「型号资料」。也可以按实际需要选择批次资料、完整资料或固定链接。不同范围可用的筛选条件不同。',
  },
  {
    frame: 'actual-model-export-format',
    target: [1290, 670, 428, 32],
    view: [810, 403, 940, 444],
    title: '选择导出格式',
    detail:
      '打开「文件格式」下拉框，使用 Excel 查看时可选 XLSX。如需文本格式，可改选 CSV。',
  },
  {
    frame: 'actual-model-export-create',
    target: [838, 669, 884, 102],
    view: [810, 403, 940, 444],
    title: '按品牌、型号或状态筛选',
    detail:
      '先选品牌，再按需要选择型号和状态。图中只选 Charmast，未指定型号和状态，表示在该品牌内不限制这两项。',
  },
  {
    frame: 'actual-model-export-create',
    target: [1610, 795, 116, 32],
    view: [810, 403, 940, 444],
    title: '创建导出任务',
    detail:
      '核对范围和格式，点击右下角「创建导出任务」。系统会打开任务详情，不会立即弹出文件下载窗口。',
  },
  {
    frame: 'actual-model-export-pending',
    target: [855, 661, 850, 22],
    view: [810, 470, 940, 310],
    title: '查看导出进度',
    detail:
      '任务执行时，查看状态、已处理数量和进度条。可以在这里等任务完成，也可以关闭窗口，稍后从「任务记录」找回。',
  },
  {
    frame: 'actual-model-export-download',
    target: [855, 660, 110, 32],
    view: [810, 469, 940, 312],
    title: '下载导出文件',
    detail:
      '状态变为「已完成」后，点击「下载资料」，在浏览器下载列表中找到文件。注意旁边的有效期，过期后需要重新导出。',
  },
  {
    frame: 'actual-model-export-download',
    target: [838, 529, 138, 32],
    view: [810, 469, 940, 312],
    title: '返回任务记录',
    detail:
      '在任务详情左上角点击「返回任务记录」。如果已经关掉弹窗，重新打开「批量资料导入导出」，点击顶部的「任务记录」。',
  },
  {
    frame: 'actual-model-export-list',
    target: [1610, 639, 88, 32],
    view: [810, 433, 940, 384],
    title: '找回历史导出任务',
    detail:
      '按任务类型和发起时间找到「导出 · 型号资料」，点击右侧「查看详情」。已完成且仍在有效期内的任务，可再次下载资料。',
  },
];
