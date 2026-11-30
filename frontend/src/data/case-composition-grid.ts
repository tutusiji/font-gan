import type { CaseDetail } from './cases'
import cells from './composition-grid.json'

export default {
  sources: [
    {
      title: '会东中学供稿《我爱你，中国》',
      url: 'https://www.sohu.com/a/200842426_178440',
      description: '使用公开作文中一段正文的匿名裁图核验格线和 OCR。',
    },
    {
      title: '台湾大考中心 114 学年度高中学测国写佳作',
      url: 'https://www.ceec.edu.tw/xmdoc/cont?xsmsid=0J071624926253508127&sid=0P086598180181412833',
      description: '原卷 2-1 为繁体竖排，用于参考验证网格行列数。',
    },
  ],
  notes: [
    '会东中学样本为红线横排稿纸，行间有空隙。纸面阈值在这张图上调整过，结果只反映本页。',
    '整图和四角选区使用同一 OCR 接口，但选区会改变原图到格子的映射，因此结果可能不同。',
    '本页保留检测和识别记录。两个公开作文来源未提供明确的训练许可，实验用于本地定位与识别验证。',
  ],
  sections: [
    {
      id: 'product',
      title: '产品接口复测',
      description: '候选包含识别出字的格与待核对格。正确数只计 86 个已标注汉字格。',
      columns: [
        { key: 'method', label: '处理方式' },
        { key: 'candidates', label: '候选格', kind: 'number' },
        { key: 'correct', label: '正确汉字' },
        { key: 'unique', label: '保存后不同汉字', kind: 'number' },
        { key: 'notes', label: '识别记录' },
      ],
      rows: [
        { method: '整张正文裁图', candidates: 95, correct: '86/86', unique: 64, notes: '86 个汉字全部正确' },
        { method: '按人工四角裁剪', candidates: 96, correct: '84/86', unique: null, notes: '险 → 脸，亲 → 柔' },
      ],
    },
    {
      id: 'methods',
      title: '同页方法对比',
      description: '原型参数固定后用同一页对比。行识别编辑错误在下方单独统计。',
      columns: [
        { key: 'method', label: '方法' },
        { key: 'correct', label: '正确汉字' },
        { key: 'missed', label: '未读汉字', kind: 'number' },
        { key: 'different', label: '正确的不同汉字', kind: 'number' },
        { key: 'notes', label: '结果说明' },
      ],
      rows: [
        { method: '默认轮廓画框', correct: '0/86', missed: 86, different: null, notes: '只输出 7 框，IoU ≥ 0.50 时无一匹配汉字格' },
        { method: '原始格子单字 OCR', correct: '64/86', missed: 17, different: 49, notes: '保留格线' },
        { method: '去格线单字 OCR', correct: '71/86', missed: 12, different: 52, notes: '去格线后逐格识别' },
        { method: '原始行的 CTC 位置对齐', correct: '84/86', missed: 0, different: null, notes: '原型版' },
        { method: '去格线行的 CTC 位置对齐', correct: '85/86', missed: 0, different: null, notes: '原型版，仅「亲」误识为「柔」' },
      ],
    },
    {
      id: 'cells',
      title: '100 格逐格记录',
      description: '列序按从左到右。标点格和空白格用于定位核验，不计入汉字准确率。坐标基于 701 × 305 像素的正文裁图。',
      columns: [
        { key: 'row', label: '行', kind: 'number' }, { key: 'column', label: '列', kind: 'number' },
        { key: 'kind', label: '格类型', kind: 'status' }, { key: 'expected', label: '人工字', kind: 'glyph' },
        { key: 'ink', label: '检出墨迹' }, { key: 'bbox', label: '原型格框 x, y, w, h' },
        { key: 'singleRaw', label: '原始单字', kind: 'glyph' }, { key: 'singleClean', label: '去格线单字', kind: 'glyph' },
        { key: 'ctcRaw', label: '原始行对齐', kind: 'glyph' }, { key: 'ctcClean', label: '去格线行对齐', kind: 'glyph' },
        { key: 'status', label: '去格线对齐结果', kind: 'status' },
      ],
      rows: cells.cells,
    },
    {
      id: 'lines',
      title: '逐行汉字错误数',
      description: '对比整行识别和人工转录的汉字序列，采用编辑距离。这个指标不会检查字符是否对齐到正确格子。',
      columns: [
        { key: 'row', label: '行', kind: 'number' },
        { key: 'total', label: '人工汉字数', kind: 'number' },
        { key: 'raw', label: '原始行编辑错误', kind: 'number' },
        { key: 'clean', label: '去格线行编辑错误', kind: 'number' },
      ],
      rows: cells.lines,
    },
    {
      id: 'layouts',
      title: '不同格纸的定位核验',
      columns: [
        { key: 'sample', label: '样本' },
        { key: 'rows', label: '行数', kind: 'number' },
        { key: 'columns', label: '列数', kind: 'number' },
        { key: 'cells', label: '定位格数', kind: 'number' },
        { key: 'scope', label: '核验范围' },
      ],
      rows: [
        { sample: '会东中学正文裁图', rows: 5, columns: 20, cells: 100, scope: '5 行中有 96 格墨迹、4 格空白，均与人工核对一致' },
        { sample: '台湾高中学测原卷 2-1', rows: 22, columns: 38, cells: 836, scope: '指定四角后核验繁体竖排绿色格网，未做简体 OCR 评分' },
      ],
    },
  ],
} satisfies Pick<CaseDetail, 'sources' | 'notes' | 'sections'>
