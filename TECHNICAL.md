# 技术方案文档

## 1. 系统概述

手写字体生成器是一个 Web 应用，允许用户上传手写中文照片，通过 OCR 识别、风格迁移、矢量化等技术，自动生成可安装使用的 TrueType 字体文件。

### 1.1 核心需求

- 输入：用户手写中文照片（自由书写或田字格，几百字级别）
- 输出：标准 TTF 字体文件（300 字预览版 / 6763 字完整版）
- 硬件：RTX 2080 (8GB VRAM)
- 流程：两阶段生成，支持迭代调整

### 1.2 设计原则

- **渐进式**：先预览后完整，降低试错成本
- **可替换**：生成引擎抽象化，可随时切换/新增
- **用户友好**：自动识别 + 手动修正，降低使用门槛
- **离线可用**：纯本地部署，不依赖云服务

---

## 2. 技术架构

### 2.1 整体架构

```
┌────────────────────────────────────────────────────┐
│                    用户浏览器                        │
│  Vue 3 + Element Plus + Vue Router                 │
└───────────────────────┬────────────────────────────┘
                        │ HTTP / WebSocket
                        ▼
┌────────────────────────────────────────────────────┐
│                 FastAPI 后端                         │
│  REST API (9 endpoints) + WebSocket 进度推送         │
├────────────────────────────────────────────────────┤
│                 Pipeline 编排层                      │
│  FontPipeline: 项目管理 + 任务调度 + 进度跟踪         │
├────────────────────────────────────────────────────┤
│                  核心处理层                          │
│  ┌──────────┐ ┌───────────┐ ┌───────────────┐     │
│  │ 图像处理  │ │ 字体生成   │ │   字体输出     │     │
│  │          │ │           │ │              │     │
│  │ PaddleOCR│ │ HanziGen  │ │ vtracer      │     │
│  │ OpenCV   │ │ FontDiff. │ │ fonttools    │     │
│  └──────────┘ └───────────┘ └───────────────┘     │
└────────────────────────────────────────────────────┘
                        │
                        ▼
┌────────────────────────────────────────────────────┐
│                    GPU 推理层                        │
│  PyTorch + CUDA (RTX 2080, 8GB VRAM)               │
└────────────────────────────────────────────────────┘
```

### 2.2 数据流

```
照片文件 → NumPy 数组 → 预处理 → 文字检测 → 单字分割 → 识别标注
                                                      ↓
                              TTF 文件 ← SVG 路径 ← 生成图片 ← 风格迁移
```

### 2.3 存储结构

```
storage/
├── {project_id}/
│   ├── uploads/       # 原始上传照片
│   ├── glyphs/        # 分割后的单字 PNG (U+XXXX.png)
│   ├── generated/     # 生成的字形 PNG
│   └── fonts/         # 输出的 TTF 文件
```

---

## 3. 核心模块详解

### 3.1 图像预处理 (`core/preprocessor.py`)

针对手写照片的预处理 pipeline：

1. **透视校正**：自动检测纸张边缘（最大四边形轮廓），通过透视变换校正手机拍照倾斜（采纳自 B 方案）
2. **灰度转换**：BGR → Gray
3. **CLAHE 对比度增强**：自适应直方图均衡化，解决光照不均
4. **去噪**：`fastNlMeansDenoising`，去除拍照噪点
5. **二值化**：三种模式可选
   - `adaptive`：自适应阈值，适合光照不均
   - `otsu`：自动阈值，适合均匀光照
   - `fixed`：固定阈值，适合高质量扫描件

参数：
```python
IMAGE_SIZE = 96          # 输出字符图片尺寸
CLAHE_CLIP_LIMIT = 2.0  # CLAHE 裁剪极限
CLAHE_TILE_GRID = (8, 8) # CLAHE 网格大小
```

### 3.2 文字检测与识别 (`core/ocr.py`)

基于 PaddleOCR PP-OCRv5：

- **文字检测**：DB (Differentiable Binarization) 算法
- **文字识别**：CRNN + CTC 解码
- **方向分类**：自动纠正文字方向

处理流程：
1. 检测文字区域（行级别）
2. 识别每行文字内容
3. 按字符数等分定位单字
4. 输出 `CharacterInfo` 列表（字符、Unicode、图片、置信度、位置）

去重策略：同一字符保留置信度最高的样本。

### 3.3 单字分割 (`core/segmentation.py`)

**自动模式检测**：
- 通过 Hough 直线检测判断是否为田字格
- 水平线 ≥ 3 且垂直线 ≥ 3 → 网格模式
- 否则 → 自由书写模式

**田字格模式**：
1. Canny 边缘检测
2. Hough 直线检测
3. 聚类合并相近直线
4. 按网格裁剪单元格
5. 检查单元格是否有内容（前景像素比 > 2%）

**自由书写模式**：
1. 二值化
2. 连通域分析 (`connectedComponentsWithStats`)
3. 按面积过滤（去除噪声和过大区域）
4. 按宽高比过滤（去除横线等非字符区域）
5. 合并重叠边界框
6. 按行排序（上→下，左→右）

**归一化**：
- 裁剪到字符边界框
- 等比缩放到目标尺寸内（留 padding）
- 居中放置到画布

### 3.4 生成引擎抽象 (`core/engines/`)

**抽象基类 `BaseFontEngine`**：

```python
class BaseFontEngine(ABC):
    name: str                    # 引擎名称
    description: str             # 描述
    load_model()                 # 加载模型权重
    extract_style(images) → style    # 提取风格特征
    generate_batch(style, chars) → glyphs  # 批量生成
    generate(images, chars) → glyphs       # 完整流程
    unload()                     # 释放 GPU 显存
```

**HanziGen 引擎**：
- 模型：VQ-VAE + U-Net + DDIM 去噪
- 显存：4GB
- 许可：Apache 2.0
- 特点：完整的 10 步 pipeline，内置矢量化

**FontDiffuser 引擎**：
- 模型：UNet + DPM-Solver++ 扩散
- 显存：约 8GB（需优化）
- 许可：非商业研究
- 特点：One-shot 能力强，质量最优（AAAI 2024）

### 3.5 矢量化 (`core/vectorizer.py`)

使用 vtracer 将 PNG 转为 SVG：

- 输入：96×96 二值化字符图片
- 输出：SVG 路径字符串
- 模式：`polygon`（多边形拟合）
- 后处理：解析 SVG path 提取轮廓点

关键参数：
```python
filter_speckle = 4       # 去除小噪点
corner_threshold = 60    # 拐角阈值
path_precision = 3       # 路径精度
```

### 3.6 TTF 打包 (`core/font_builder.py`)

使用 fonttools 构建标准 TrueType 字体：

1. 创建 `FontBuilder` 实例
2. 设置 `glyphOrder`（字形顺序）
3. 设置 `cmap`（字符到字形映射）
4. 设置 `glyf`（字形轮廓数据）
5. 设置水平度量 (`hmtx`)
6. 设置名称表 (`name`)：字体名、家族名
7. 设置 OS/2 表：排版度量
8. 设置 head/hhea/post 表
9. 保存为 .ttf

字体度量：
```python
EM_SIZE = 1000     # 每 em 单位数
ASCENT = 880       # 上升高度
DESCENT = -120     # 下降深度
```

---

## 4. 生成引擎对比

| 特性 | HanziGen | FontDiffuser |
|------|----------|-------------|
| 论文 | - | AAAI 2024 |
| 模型 | VQ-VAE + U-Net DDIM | UNet + DPM-Solver++ |
| 许可 | Apache 2.0 | 非商业研究 |
| VRAM | 4GB | ~8GB |
| One-shot | 否（需多样本） | 是（单样本即可） |
| 推理速度 | 较快 | 中等 |
| 生成质量 | 良好 | 最优 |
| 完整性 | 有完整 pipeline | 需适配集成 |

**选择建议**：
- 日常使用、快速预览 → HanziGen
- 追求最高质量、研究用途 → FontDiffuser
- 商业用途 → 只能用 HanziGen

---

## 5. 前端架构

### 5.1 页面流程

```
Home (创建项目)
  ↓
Upload (上传照片) ←── 可返回补充上传
  ↓
Characters (查看/修正识别结果)
  ↓
Preview (选择引擎 → 生成预览 → 调整参数)
  ↓
Download (下载 TTF + 安装说明)
```

### 5.2 状态管理

项目状态由后端管理，前端通过轮询获取：
- `pending`：等待处理
- `processing`：处理中（附带进度百分比）
- `completed`：完成
- `failed`：失败（附带错误信息）

### 5.3 API 通信

- HTTP REST：所有 CRUD 操作
- 轮询：生成进度（每秒查询一次）
- 可选升级：WebSocket 实时推送

### 5.4 识别结果展示与编辑

**已实现 — 方案 A：单字切割网格**

OCR 识别后，每个字符从原图中按 bbox 裁切为独立小图，以网格形式展示：

```
┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐
│ 图  │ │ 图  │ │ 图  │ │ 图  │  ← 裁切的字符图片
│     │ │     │ │     │ │     │
├─────┤ ├─────┤ ├─────┤ ├─────┤
│ 天  │ │ 地  │ │ 玄  │ │ 黄  │  ← 识别结果
│U+5929│ │U+5730│ │U+7384│ │U+9EC4│  ← Unicode
│ 98% │ │ 95% │ │ 72% │ │ 99% │  ← 置信度
└─────┘ └─────┘ └─────┘ └─────┘
```

- 低置信度字符（< 60%）以橙色边框高亮
- 点击卡片弹窗编辑修正
- 编辑弹窗同时显示裁切图片和识别文字

API：
```
GET /api/projects/{id}/characters           # 返回字符列表（含 bbox）
GET /api/projects/{id}/characters/{char}/image  # 返回裁切的字符图片 PNG
PUT /api/projects/{id}/characters           # 修正识别结果
```

**待实现 — 方案 B：原图叠加标注（规划中）**

在原图上直接绘制所有识别字符的边界框和标注，提供全局空间上下文视图：

```
┌──────────────────────────────────┐
│  ┌───┐ ┌───┐ ┌───┐ ┌───┐       │
│  │天①│ │地②│ │玄③│ │黄④│       │  ← 半透明蒙版 + 编号
│  └───┘ └───┘ └───┘ └───┘       │
│  ┌───┐ ┌───┐ ┌───┐ ┌───┐       │
│  │宇⑤│ │宙⑥│ │洪⑦│ │荒⑧│       │
│  └───┘ └───┘ └───┘ └───┘       │
└──────────────────────────────────┘
 右侧面板：选中的字符大图 + 编辑框
```

实现方案：
- 后端：新增 `GET /api/projects/{id}/source-images` 返回原图列表
- 前端：Canvas 绘制原图 + bbox 矩形叠加
  - 半透明蓝色蒙版覆盖识别区域
  - hover 高亮对应字符，显示 tooltip（字符 + 置信度）
  - 点击选中，右侧面板显示裁切大图 + 编辑框
  - 支持缩放/平移（大图场景）
- 交互增强：
  - 框选模式：用户手动框选未识别区域，输入字符补充
  - 拖拽调整：拖动边界框边缘修正分割位置
  - 批量操作：按置信度筛选，批量修正低置信度字符

技术要点：
- 使用 HTML5 Canvas 而非 CSS 定位（性能更好，支持缩放）
- bbox 坐标需按图片显示比例缩放
- 大图分块加载或使用 `createImageBitmap` 优化渲染

优先级：P2（方案 A 已满足基本需求，方案 B 作为增强功能后续迭代）

---

## 6. 性能与优化

### 6.1 RTX 2080 显存优化

- **Mixed Precision**：FP16 推理，减少约 40% 显存
- **Batch Size 动态调整**：根据显存使用自动调整
- **按需加载**：引擎模型用时加载，不用时释放
- **单引擎驻留**：同时只加载一个生成引擎

### 6.2 处理速度预估

| 步骤 | 300 字预览 | 6763 字完整 |
|------|-----------|------------|
| OCR 识别 | ~5 秒 | ~5 秒 |
| 风格提取 | ~2 秒 | ~2 秒 |
| 字形生成 | ~30 秒 | ~10 分钟 |
| 矢量化 | ~10 秒 | ~3 分钟 |
| TTF 打包 | ~5 秒 | ~30 秒 |
| **总计** | **~1 分钟** | **~15 分钟** |

### 6.3 批量生成策略

```python
# 6763 字分批生成，每批 32 字
for i in range(0, 6763, 32):
    batch = target_chars[i:i+32]
    glyphs = engine.generate_batch(style, batch)
    # 更新进度
    progress_callback(i + len(batch), 6763)
```

---

## 7. 数据库设计

使用 SQLite，无需建表 — 项目数据通过 Pipeline 内存管理。

如需持久化，可扩展：

```sql
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    progress REAL DEFAULT 0,
    engine TEXT DEFAULT 'hanzigen',
    created_at TEXT,
    font_path TEXT
);

CREATE TABLE characters (
    id INTEGER PRIMARY KEY,
    project_id TEXT REFERENCES projects(id),
    char TEXT NOT NULL,
    confidence REAL,
    source_image TEXT
);
```

---

## 8. 安全考虑

- 文件上传：限制图片格式（jpg/png），限制文件大小
- 路径安全：项目 ID 使用 UUID，防止路径遍历
- CORS：仅允许前端域名访问
- 资源限制：同时只处理一个生成任务

---

## 附录：技术方案对比（A vs B）

曾评估过一套替代方案（B 方案），以下为对比结论：

| 环节 | A 方案（当前） | B 方案 | 结论 |
|------|---------------|--------|------|
| 文字检测 | PaddleOCR（检测+识别一体，77k stars） | CRAFT（仅检测，3.3k stars） | A 更好 |
| 风格提取 | 内嵌在生成引擎（FontDiffuser SCR） | 独立 ViT-B/16 → 512 维向量 | A 更实用，ViT 无成熟字体实现 |
| 字形生成 | HanziGen / FontDiffuser（扩散模型） | DG-Font（停更）/ HiGAN+（无开源） | A 更好 |
| 矢量化 | vtracer（现代，O(n)，Python 原生） | potrace（经典，C 实现） | A 更好 |
| 预处理 | CLAHE + 去噪 + 二值化 | 透视校正 + 去噪 + 二值化 | 已合并 |

**B 方案唯一可取之处**：透视校正（手机拍照倾斜校正），已采纳并加入 `preprocessor.py` 的 `auto_perspective_correction()` 函数。

**不采纳 B 方案的原因**：
- DG-Font 2024 年后停更新，GAN 架构质量不如扩散模型
- HiGAN+ 无公开代码
- CRAFT 只检测不识别，比 PaddleOCR 多一步
- ViT 风格编码无成熟字体专用实现，FontDiffuser 的 SCR 已是更优方案
