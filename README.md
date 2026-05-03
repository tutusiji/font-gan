# 手写字体生成器 (Handwriting Font Generator)

上传手写中文照片，自动识别文字，生成专属手写字体包（TTF）。支持两阶段流程：先生成 300 字预览，满意后生成完整 6763 字。

## 功能特性

- **照片识别**：PaddleOCR 自动检测、分割、识别手写汉字
- **双模式分割**：自动识别田字格/米字格纸张 vs 自由书写白纸
- **双引擎生成**：HanziGen（默认，Apache 2.0）+ FontDiffuser（高质量，非商业许可）
- **两阶段流程**：先 300 字预览 → 满意后 6763 字完整字体包
- **手动修正**：支持对 OCR 识别结果逐字修正
- **参数调整**：笔画粗细、平滑度等可调
- **TTF 输出**：生成标准 TrueType 字体，可安装到 Windows/Mac 使用

## 技术架构

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│  Vue 3 前端  │────▶│  FastAPI 后端  │────▶│  GPU 推理    │
│  Element Plus│◀────│  REST API    │◀────│  PyTorch    │
└─────────────┘     └──────────────┘     └─────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  处理 Pipeline │
                    │              │
                    │  PaddleOCR   │  文字检测 + 识别
                    │  OpenCV      │  图像预处理 + 单字分割
                    │  HanziGen    │  字体生成（默认）
                    │  FontDiffuser│  字体生成（可选）
                    │  vtracer     │  PNG → SVG 矢量化
                    │  fonttools   │  SVG → TTF 打包
                    └──────────────┘
```

### 技术栈

| 模块 | 方案 | 说明 |
|------|------|------|
| OCR + 文字检测 | PaddleOCR PP-OCRv5 | 中文识别最强，Apache 2.0 |
| 单字分割 | OpenCV | 支持自由书写 + 田字格双模式 |
| 图像预处理 | OpenCV + NumPy | CLAHE 对比度、去噪、自适应二值化 |
| 字体生成（默认） | HanziGen | VQ-VAE + U-Net DDIM，4GB VRAM，Apache 2.0 |
| 字体生成（可选） | FontDiffuser | UNet + DPM-Solver++，AAA 2024 SOTA |
| 矢量化 | vtracer | Python 原生，O(n) 复杂度 |
| TTF 打包 | fonttools | 纯 Python，无需 FontForge |
| 后端框架 | FastAPI + uvicorn | 异步 API，自动文档 |
| 前端框架 | Vue 3 + Vite + Element Plus | TypeScript，中文生态 |
| 数据库 | SQLite (aiosqlite) | 轻量，无需额外服务 |

### 核心 Pipeline

```
用户上传照片
    ↓
[图像预处理] CLAHE 对比度增强 → 高斯去噪 → 自适应二值化
    ↓
[文字检测] PaddleOCR DB → 定位文字区域
    ↓
[单字分割]
  ├─ 田字格模式：Hough 直线检测 → 网格定位 → 单字裁剪
  └─ 自由书写模式：连通域分析 → 投影分析 → 边界框提取
    ↓
[文字识别] PaddleOCR CRNN → 标注每个字的 Unicode
    ↓
[风格提取] CNN 提取手写风格特征向量
    ↓
[字形生成]
  ├─ HanziGen: VQ-VAE 编码 → U-Net DDIM 去噪 → 解码
  └─ FontDiffuser: Style Encoder → DPM-Solver++ 扩散 → 解码
    ↓
[矢量化] vtracer 将 PNG 转为 SVG 路径
    ↓
[字体打包] fonttools 将 SVG 轮廓组装为 TTF
    ↓
用户下载 .ttf 字体文件
```

## 项目结构

```
font-gen/
├── README.md                       # 本文件
├── TECHNICAL.md                    # 详细技术方案文档
├── INSTALL.md                      # 安装部署指南
├── PROGRESS.md                     # 开发进度记录
├── backend/
│   ├── main.py                     # FastAPI 入口 + CORS + 静态文件
│   ├── requirements.txt            # Python 依赖
│   ├── config.py                   # 全局配置（路径、模型参数、服务器）
│   ├── api/
│   │   ├── __init__.py
│   │   ├── routes.py               # REST API 路由（9 个端点）
│   │   └── schemas.py              # Pydantic 请求/响应模型
│   ├── core/
│   │   ├── __init__.py
│   │   ├── pipeline.py             # 主 pipeline 编排 + 项目管理
│   │   ├── ocr.py                  # PaddleOCR 封装（检测 + 识别）
│   │   ├── segmentation.py         # 双模式单字分割
│   │   ├── preprocessor.py         # 图像预处理
│   │   ├── vectorizer.py           # vtracer PNG → SVG
│   │   ├── font_builder.py         # fonttools TTF 打包
│   │   └── engines/
│   │       ├── __init__.py
│   │       ├── base.py             # 生成引擎抽象基类
│   │       ├── hanzigen.py         # HanziGen 引擎封装
│   │       └── fontdiffuser.py     # FontDiffuser 引擎封装
│   ├── data/
│   │   ├── __init__.py
│   │   ├── charsets.py             # 字集定义（高频 300 / GB2312 6763）
│   │   └── templates/              # 标准参考字形
│   └── storage/                    # 运行时文件（自动生成）
│       ├── uploads/                # 上传的原始照片
│       ├── glyphs/                 # 分割后的单字图片
│       ├── generated/              # 生成的中间结果
│       └── fonts/                  # 最终 TTF 文件
└── frontend/
    ├── package.json
    ├── vite.config.ts
    ├── tsconfig.json
    ├── index.html
    └── src/
        ├── main.ts
        ├── vite-env.d.ts
        ├── router.ts               # Vue Router 路由配置
        ├── App.vue                 # 根组件
        ├── api/
        │   └── index.ts            # axios API 封装
        └── views/
            ├── Home.vue            # 首页：创建项目
            ├── Upload.vue          # 上传手写照片
            ├── Characters.vue      # 查看/修正识别结果
            ├── Preview.vue         # 预览生成字体 + 引擎切换
            └── Download.vue        # 下载 TTF + 安装说明
```

## 快速开始

> **注意**：需要 Python 3.11 或 3.12（PaddlePaddle 不支持 3.13）。当前系统为 Python 3.13.1，需额外安装 3.12。
> 详细步骤见 [INSTALL.md](INSTALL.md)

```powershell
# 1. 安装 Python 3.12（下载 https://www.python.org/downloads/release/python-3129/）

# 2. 创建虚拟环境
cd D:\CodeLab\font-gen\backend
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1

# 3. 安装 PyTorch（根据你的 CUDA 版本）
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121

# 4. 安装 PaddlePaddle
pip install paddlepaddle-gpu -i https://mirror.baidu.com/pypi/simple

# 5. 安装其他依赖
pip install -r requirements.txt

# 6. 克隆字体生成引擎
cd D:\CodeLab\font-gen
git clone https://github.com/wangwenho/HanziGen.git

# 7. 启动后端
cd backend
python main.py

# 8. 另开终端，启动前端
cd D:\CodeLab\font-gen\frontend
npm install
npm run dev
```

浏览器打开 http://localhost:5173

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/projects` | 创建字体项目 |
| GET | `/api/projects/{id}` | 获取项目状态 |
| POST | `/api/projects/{id}/upload` | 上传手写照片（支持多张） |
| POST | `/api/projects/{id}/generate` | 触发字体生成 |
| GET | `/api/projects/{id}/characters` | 获取已识别字符列表 |
| PUT | `/api/projects/{id}/characters` | 修正识别结果 |
| GET | `/api/projects/{id}/preview` | 获取字体预览 HTML |
| GET | `/api/projects/{id}/download` | 下载 TTF 文件 |
| DELETE | `/api/projects/{id}` | 删除项目 |

## 使用流程

1. **创建项目** — 输入项目名称
2. **上传照片** — 拖拽或选择手写文字照片（支持多张）
3. **检查识别** — 查看 OCR 识别结果，手动修正错误
4. **生成预览** — 选择引擎，生成 300 字预览字体
5. **调整参数** — 不满意可调整参数重新生成，或切换引擎对比
6. **下载字体** — 满意后生成完整 6763 字 TTF，安装使用

## 许可证

- 本项目代码：MIT License
- HanziGen 引擎：Apache 2.0
- FontDiffuser 引擎：非商业研究许可（商用需联系 SCUT）
