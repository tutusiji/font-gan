# 手写字体生成器 (Handwriting Font Generator)

上传中文手写照片，确认单字标注，再生成可下载的 TTF。原稿里的字保留其轮廓。目标字表中未写过的字使用参考字形和个人笔迹参数生成，导出报告会逐字标出原笔迹、待核对补字和缺字。

## 功能特性

- **照片识别**：PaddleOCR 自动检测、分割、识别手写汉字
- **双模式分割**：自动识别田字格/米字格纸张 vs 自由书写白纸
- **个人笔迹**：从多张原稿及重复书写实例提取可复用的风格配置。
- **生成范围**：常用字预览、自选汉字或 GB2312 目标字表。结果按 TTF 实际覆盖统计。
- **逐图标注**：支持画框、识别框内文字、手动修正与保存，刷新后恢复当前照片的标注
- **方格作文标注**：定位横排作文格，按整行识别并将结果对齐到有字的格子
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
                    │  个人笔迹模型 │  原稿提取与条件补字
                    │  vtracer     │  PNG → SVG 矢量化
                    │  fonttools   │  SVG → TTF 打包
                    └──────────────┘
```

### 技术栈

| 模块 | 方案 | 说明 |
|------|------|------|
| OCR + 文字检测 | PaddleOCR 2.10 / PP-OCRv4 | CPU 中文识别，Apache 2.0 |
| 单字分割 | OpenCV | 支持自由书写 + 田字格双模式 |
| 图像预处理 | OpenCV + NumPy | CLAHE 对比度、去噪、自适应二值化 |
| 字体生成 | OpenCV + PyTorch | 默认在 CPU 上拟合字形比例、倾斜与笔画粗细。配置共享权重后叠加学得的局部形变。 |
| 矢量化 | vtracer | Python 原生，O(n) 复杂度 |
| TTF 打包 | fonttools | 纯 Python，无需 FontForge |
| 后端框架 | FastAPI + uvicorn | 异步 API，自动文档 |
| 前端框架 | Vue 3 + Vite + Element Plus | TypeScript，中文生态 |
| 存储 | 本地文件 | 字形、TTF、笔迹配置和报告写入磁盘，当前的项目状态由服务进程维护。 |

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
[风格提取] 多张原稿 → 模板对齐 → 可复用的个人笔迹参数
    ↓
[字形生成]
  ├─ 已写字保留原笔迹
  └─ 未写字由参考骨架和个人风格生成，保留待核对标记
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
│   │       ├── personal.py        # 个人风格拟合与共享变形模型
│   │       ├── hanzigen.py         # HanziGen 历史实验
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

# 4. 安装后端依赖（含 CPU 版 PaddlePaddle）
pip install -r requirements.txt

# 5. 启动后端
python main.py

# 6. 另开终端，启动前端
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
| GET | `/api/projects/{id}/annotations?source_image=文件名` | 读取单张照片的完整标注 |
| PUT | `/api/projects/{id}/annotations` | 保存单张照片的完整标注，`boxes: []` 可清空该图 |
| POST | `/api/projects/{id}/recognize-batch` | 识别已画框的文字并保存结果 |
| POST | `/api/projects/{id}/recognize-grid` | 检测横排方格并返回待复核的标注候选 |
| POST | `/api/projects/{id}/generate` | 触发字体生成 |
| GET | `/api/projects/{id}/characters` | 获取项目中按字符去重的训练样本 |
| PUT | `/api/projects/{id}/characters` | 修正识别结果 |
| GET | `/api/projects/{id}/preview` | 获取字体预览 HTML |
| GET | `/api/projects/{id}/download` | 下载 TTF 文件 |
| POST | `/api/projects/{id}/review-export` | 按核对结果剔除或恢复补字，发布新的 TTF 版本 |
| GET | `/api/projects/{id}/style-model` | 下载个人笔迹配置 |
| GET | `/api/projects/{id}/generation-report` | 下载实际覆盖和逐字来源 |

## 使用流程

1. **创建项目** — 输入项目名称
2. **上传照片** — 拖拽或选择手写文字照片（支持多张）
3. **标注文字** — 自由书写可画框后手动输入或识别文字。横排作文可选择「方格作文」，指定格线颜色、行间空白以及作文区四角，再检查识别候选。点击「保存标注」保存当前照片，切换照片时也会保存修改。
4. **生成预览** — 保存至少两个不同的有效汉字，选择常用字、自选汉字或扩展字集。增加高质量且结构各异的原稿，可为拟合提供更多证据。
5. **核对结果** — 用实际 TTF 试写文案，逐字剔除或恢复补字，再保存修订版本。
6. **下载产物** — 保存 TTF、可复用的个人笔迹配置及逐字报告。

## 共享模型训练

默认使用几何拟合。共享 PyTorch 模型的训练入口已接通，真实多书写者效果与笔迹相似分需要独立数据验证。使用经授权且逐字核对的原稿训练，并按书写者隔离评估，清单格式见 [评测说明](backend/scripts/PERSONAL_STYLE_EVALUATION.md)。

第三版已有真实多书写者研究权重和独立留出评测。实验设置与复现命令见 [V3 评测记录](docs/personal-handwriting-v3.md)。

第四版比较同位置偏旁迁移和定向选样，研究案例可加载对照 TTF。 [V4 评测记录](docs/personal-handwriting-components.md)

生成流程使用统一的个人笔迹推理内核。每个导出版本提供补字出处、偏旁参考证据和可复用的个人配置。 [推理内核与配置复用](docs/personal-inference-kernel.md)

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/train_personal_style.py --writer-manifest D:/samples/writer-a.json --writer-manifest D:/samples/writer-b.json --reference-font D:/fonts/Reference.ttf --output backend/storage/shared-style.pt --epochs 30
$env:FONTGEN_REFERENCE_FONT = 'D:/fonts/Reference.ttf'
$env:FONTGEN_SHARED_CHECKPOINT = (Resolve-Path backend/storage/shared-style.pt).Path
```

启动后端时继承这两个环境变量加载共享权重。可通过 `FONTGEN_MODEL_DEVICE` 选择 `cpu` 或 `cuda`。共享权重、个人配置和评估须使用同一参考字体文件。

## 案例字体预览

首页显示 65 字的原笔迹描摹样张。留出字案例还会加载只含 16 个目标字的生成 TTF，提供逐字真迹对照及完整报告。本机演示样本来自 SCUT-HCCDoc，使用 Vite 开发服务或 `npm run preview` 读取，构建包中不含样本文件。 [复现说明](backend/scripts/PERSONAL_STYLE_EVALUATION.md) · [样本发布说明](https://github.com/HCIILAB/SCUT-HCCDoc_Dataset_Release)

## 许可证

- 本项目代码：MIT License
- HanziGen 引擎：Apache 2.0
- FontDiffuser 引擎：非商业研究许可（商用需联系 SCUT）
