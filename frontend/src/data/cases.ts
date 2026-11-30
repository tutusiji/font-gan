export interface CaseMetric {
  label: string
  value: string
  detail?: string
}

export interface CaseSummary {
  id: string
  title: string
  description: string
  category: string
  metrics: CaseMetric[]
}

export interface CaseSource {
  title: string
  url: string
  description?: string
}

export interface CaseColumn {
  key: string
  label: string
  kind?: 'number' | 'status' | 'glyph'
}

export interface CaseSection {
  id: string
  title: string
  description?: string
  columns: CaseColumn[]
  rows: Record<string, string | number | null>[]
}

export interface CaseDetail extends CaseSummary {
  sources: CaseSource[]
  notes: string[]
  sections: CaseSection[]
}

export const cases: CaseSummary[] = [
  {
    id: 'composition-grid',
    title: '高中作文格纸识别',
    description: '用会东中学公开作文的一段正文，检查格纸定位、跨格切分和逐格识字。',
    category: '方格手写',
    metrics: [
      { label: '核对格数', value: '100 格', detail: '5 行 × 20 列' },
      { label: '产品整图识字', value: '86/86', detail: '只计人工标注的汉字格' },
      { label: '识别后保存', value: '64 个字', detail: '按汉字去重' },
    ],
  },
  {
    id: 'freehand-ocr',
    title: '自由手写逐字定位',
    description: '用一张自由书写照片对比轮廓画框、等宽切字、OCR 逐字定位与人工框识别。',
    category: '自由手写',
    metrics: [
      { label: '人工核对', value: '104 字', detail: '正文 6 行，65 个不同字' },
      { label: '原型定位正确', value: '102/104', detail: '笔画边界收紧后，逐字框 IoU ≥ 0.50' },
      { label: '原型框与字均正确', value: '99/104' },
    ],
  },
  {
    id: 'unseen-glyphs',
    title: '留出字生成与字体导出',
    description: '留出同一张原稿里的 16 个不同汉字，对比新流程、简单字形变换和旧 HanziGen，并用生成后的 TTF 排版。',
    category: '字形生成',
    metrics: [
      { label: '未见字', value: '16 字', detail: '另有 49 个不同字用于训练或拟合' },
      { label: '补字 TTF 的 OCR', value: '16/16', detail: '几何拟合 · 一位书写者实测' },
      { label: '已写字 TTF', value: '65/65', detail: '轮廓有效且可渲染' },
    ],
  },
]

// Keep the full records on the detail route so the home page only loads summaries.
const detailLoaders = {
  'composition-grid': () => import('./case-composition-grid'),
  'freehand-ocr': () => import('./case-freehand-ocr'),
  'unseen-glyphs': () => import('./case-unseen-glyphs'),
}

export async function loadCaseDetail(id: string): Promise<CaseDetail | undefined> {
  const summary = cases.find(item => item.id === id)
  if (!summary) return undefined

  const detail = await detailLoaders[summary.id as keyof typeof detailLoaders]()
  return { ...summary, ...detail.default }
}
