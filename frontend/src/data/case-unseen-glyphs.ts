import type { CaseDetail } from './cases'
import data from './unseen-glyphs.json'

export default {
  sources: [
    {
      title: 'SCUT-HCCDoc 公开样图 weixin_17693.jpg',
      url: 'https://github.com/HCIILAB/SCUT-HCCDoc_Dataset_Release/blob/master/Dataset_part/whole_image/weixin_17693.jpg',
      description: '从同一书写者同一张照片取得人工标注来源。',
    },
    {
      title: '中科院 CASIA-HWDB 离线手写数据',
      url: 'https://nlpr.ia.ac.cn/databases/handwriting/Offline_database.html',
      description: '学习版共享模型从独立书写者的单字数据训练，再用这张稿纸提取个人风格。',
    },
    {
      title: 'HanziGen 项目',
      url: 'https://github.com/wangwenho/HanziGen',
      description: '使用项目内的 VQ-VAE 和 LDM 模型，分别用两组轮次训练并比较。',
    },
  ],
  notes: [
    '同页 70 个书写实例、49 个不同参考字参与个人拟合。学习版与几何拟合分别评测，个人笔迹相似度等待盲评。',
    '按 65 个不同汉字拆分为 49 个训练字和 16 个留出字，随机种子为 2026。留出字的全部出现均排除在训练和参数拟合之外。',
    '在 128 像素画布上居中、等比例缩放墨迹后计算 IoU；照片仍可能有少量纸面引导点，IoU 只反映形状重合。',
    '两次 HanziGen 都能打包出含 16 个码位的 TTF，但单字 OCR 都为 0/16。字体可打开与字形可读性是分别检查的结果。',
    '同一个 OCR 在 16 个真实手写留出字上也只认对 15 个。样本来自一名书写者，结果不能代表其他笔迹。',
  ],
  sections: [
    {
      id: 'personal-style',
      title: '新流程实测',
      description: '同一人、同一批 16 个未见字。OCR 按整段识别文本与目标字完全一致计算。IoU 衡量墨迹重合。',
      columns: [
        { key: 'method', label: '方案' }, { key: 'iou', label: '平均墨迹 IoU', kind: 'number' },
        { key: 'ocr', label: 'OCR 认对' }, { key: 'render', label: 'TTF 渲染' },
      ],
      rows: [
        { method: '原始宋体', iou: 0.159, ocr: '15/16', render: null },
        { method: '历史笔形变换基线', iou: 0.289, ocr: '16/16', render: null },
        { method: '新流程几何拟合', iou: 0.292, ocr: '16/16', render: null },
        { method: '新流程补字 TTF 回渲染', iou: 0.297, ocr: '16/16', render: '16/16' },
        { method: 'V2 共享学习模型', iou: 0.241, ocr: '15/16', render: null },
        { method: 'V2 共享学习模型 TTF 回渲染', iou: 0.240, ocr: '16/16', render: '16/16' },
        { method: 'V3 共享学习模型', iou: 0.305, ocr: '15/16', render: null },
        { method: 'V3 共享学习模型 TTF 回渲染', iou: 0.305, ocr: '16/16', render: '16/16' },
      ],
    },
    {
      id: 'methods',
      title: '留出字方案对比',
      description: '笔形变换仅用训练字将宋体横向缩放为 0.75 倍、不给倾斜、膨胀笔画 2 像素；两次 HanziGen 使用 RTX 2080、128 像素、批大小 4、30 个 DDIM 步。',
      columns: [
        { key: 'method', label: '方案' }, { key: 'meanIou', label: '平均墨迹 IoU', kind: 'number' },
        { key: 'ocr', label: 'OCR 认对' }, { key: 'blank', label: '未识别', kind: 'number' },
        { key: 'elapsed', label: '训练至打包（秒）', kind: 'number' }, { key: 'ttf', label: 'TTF 渲染' },
      ],
      rows: data.methods,
    },
    {
      id: 'held-out',
      title: '16 个留出字逐方案结果',
      description: '每个留出字有六条记录。墨迹 IoU 与 OCR 解码均来自对应的字形栅格。',
      columns: [
        { key: 'expected', label: '目标字', kind: 'glyph' }, { key: 'method', label: '方案' },
        { key: 'observed', label: 'OCR 字', kind: 'glyph' }, { key: 'confidence', label: 'OCR 置信度', kind: 'number' },
        { key: 'iou', label: '墨迹 IoU', kind: 'number' }, { key: 'status', label: '识别结果', kind: 'status' },
      ],
      rows: data.heldOut,
    },
    {
      id: 'export',
      title: '65 个已写字的 TTF 校验',
      description: '65 个已标注字均有映射、有效轮廓，可由 FreeType 渲染。与归一化输入的平均墨迹 IoU 为 0.811。输入图 OCR 正确 56/65，TTF 渲染 OCR 正确 55/65。',
      columns: [
        { key: 'expected', label: '目标字', kind: 'glyph' },
        { key: 'split', label: '留出实验角色' },
        { key: 'contours', label: '轮廓数', kind: 'number' },
        { key: 'rendition', label: 'TTF 状态', kind: 'status' },
        { key: 'inputIou', label: '归一化样本 IoU', kind: 'number' },
        { key: 'photoIou', label: '照片裁字 IoU', kind: 'number' },
        { key: 'inputOcr', label: '归一化样本 OCR', kind: 'glyph' },
        { key: 'ttfOcr', label: 'TTF 渲染 OCR', kind: 'glyph' },
      ],
      rows: data.export,
    },
  ],
} satisfies Pick<CaseDetail, 'sources' | 'notes' | 'sections'>
