import type { CaseDetail } from './cases'
import data from './freehand-ocr.json'

export default {
  sources: [
    {
      title: '华南理工大学 SCUT-HCCDoc 数据发布',
      url: 'https://github.com/HCIILAB/SCUT-HCCDoc_Dataset_Release',
      description: '公开展示集中的一张中文手写照片。',
    },
    {
      title: '公开样图 weixin_17693.jpg',
      url: 'https://github.com/HCIILAB/SCUT-HCCDoc_Dataset_Release/blob/master/Dataset_part/whole_image/weixin_17693.jpg',
      description: '照片分辨率为 1265 × 945 像素。正文由人工框选和转录。',
    },
  ],
  notes: [
    '正文六行共 104 个汉字、65 个不同字，排除标题、署名、引文、水印和标点。',
    '定位使用一对一框匹配，交并比 IoU 至少为 0.50。框和字均正确还要求匹配后的 OCR 字与人工记录相同。',
    'CTC 逐字定位与笔画边界收紧是本页上的实验原型。逐行识别 3 个汉字编辑错误（2.88%），与逐字定位指标分别计算。',
  ],
  sections: [
    {
      id: 'methods',
      title: '逐字方法对比',
      description: '各自动方法对全图输出框，人工核对范围为正文。原型共预测 121 框，其中 17 框位于正文之外。',
      columns: [
        { key: 'method', label: '处理方式' },
        { key: 'detected', label: '全图候选框', kind: 'number' },
        { key: 'matched', label: '定位正确' },
        { key: 'correct', label: '框与字均正确' },
        { key: 'meanIou', label: '匹配框平均 IoU', kind: 'number' },
      ],
      rows: data.methods,
    },
    {
      id: 'characters',
      title: '104 个字的定位与识别',
      description: '同一个字在不同位置分别计数。未达到 IoU 阈值的框不记录匹配值。',
      columns: [
        { key: 'row', label: '行', kind: 'number' }, { key: 'position', label: '行内字序', kind: 'number' },
        { key: 'expected', label: '人工字', kind: 'glyph' }, { key: 'bbox', label: '人工框 x, y, w, h' },
        { key: 'equal', label: '等宽切字', kind: 'glyph' }, { key: 'equalIou', label: '等宽 IoU', kind: 'number' },
        { key: 'ctc', label: 'CTC 逐字位置', kind: 'glyph' }, { key: 'ctcIou', label: 'CTC IoU', kind: 'number' },
        { key: 'tight', label: '收紧框后 OCR', kind: 'glyph' }, { key: 'tightIou', label: '收紧框 IoU', kind: 'number' },
        { key: 'manual', label: '人工框 OCR', kind: 'glyph' }, { key: 'status', label: '收紧框结果', kind: 'status' },
      ],
      rows: data.characters,
    },
    {
      id: 'lines',
      title: '六行整行 OCR',
      description: '这里比较转录序列，只计汉字的插入、删除、替换。识别框在图上的位置另外核验。',
      columns: [
        { key: 'row', label: '行', kind: 'number' }, { key: 'reference', label: '人工汉字数', kind: 'number' },
        { key: 'observed', label: '识别汉字数', kind: 'number' }, { key: 'edits', label: '编辑错误', kind: 'number' },
      ],
      rows: data.lines,
    },
    {
      id: 'sensitivity',
      title: '轮廓画框灵敏度',
      description: '测试 1 到 10 的全部灵敏度。位置匹配阈值保持为 IoU ≥ 0.50。',
      columns: [
        { key: 'sensitivity', label: '灵敏度', kind: 'number' }, { key: 'detected', label: '全图候选框', kind: 'number' },
        { key: 'matched', label: '正文匹配框', kind: 'number' }, { key: 'meanIou', label: '匹配框平均 IoU', kind: 'number' },
      ],
      rows: data.sensitivity,
    },
  ],
} satisfies Pick<CaseDetail, 'sources' | 'notes' | 'sections'>
