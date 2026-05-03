# 开发进度记录

## 项目状态：环境已配置，服务可启动，待集成引擎推理

## 开发环境（已配置完成）

| 项目 | 值 |
|------|------|
| 操作系统 | Windows 11 Pro |
| Python | 3.12.9（venv，项目专用） |
| GPU | RTX 2080 (8GB) |
| CUDA 驱动 | 591.86 (CUDA 13.1) |
| PyTorch | 2.6.0+cu124 ✅ |
| PaddlePaddle | 3.3.1 CPU ✅（GPU 版与 PyTorch 有 CUDA 冲突） |
| OpenCV | 4.10.0 ✅ |
| PaddleOCR | 3.5.0 ✅ |
| fonttools | 4.62.1 ✅ |
| vtracer | 0.6.15 ✅ |
| FastAPI | 0.136.1 ✅ |
| 虚拟环境路径 | `backend/venv/` |
| 后端启动 | `cd backend && venv\Scripts\python main.py` → http://localhost:8000 |
| 前端启动 | `cd frontend && npm run dev` → http://localhost:5173 |

---

## 已完成

### Phase 1: 项目结构与配置 ✅
- [x] 创建完整项目目录结构
- [x] 编写 `requirements.txt` — Python 依赖清单
- [x] 编写 `config.py` — 全局配置（路径、模型参数、服务器设置）
- [x] 初始化 Vue 3 + Vite 前端项目

### Phase 2: 图像处理 Pipeline ✅
- [x] `preprocessor.py` — 图像预处理
  - CLAHE 对比度增强
  - 高斯去噪
  - 三种二值化模式（adaptive / otsu / fixed）
  - 字符归一化（裁剪 + 缩放 + 居中）
- [x] `ocr.py` — PaddleOCR 封装
  - 文字区域检测（DB 算法）
  - 文字内容识别（CRNN + CTC）
  - 自动去重（保留最高置信度样本）
  - `CharacterInfo` 数据结构
- [x] `segmentation.py` — 双模式单字分割
  - 自动模式检测（Hough 直线判断田字格 vs 自由书写）
  - 田字格模式：Hough 直线 → 网格定位 → 单字裁剪
  - 自由书写模式：连通域分析 → 边界框合并 → 行排序
  - 按面积/宽高比过滤噪声
- [x] `charsets.py` — 字集定义
  - 高频 500 字
  - GB2312 一级字（部分）
  - 可扩展的字集加载接口

### Phase 3: 字体生成引擎 ✅
- [x] `engines/base.py` — 抽象基类
  - `load_model()` / `extract_style()` / `generate_batch()` / `unload()`
  - `GenerationParams` / `GeneratedGlyph` 数据结构
- [x] `engines/hanzigen.py` — HanziGen 引擎封装
  - 模型加载、风格提取、批量生成接口
  - 占位推理实现（待适配真实 HanziGen API）
- [x] `engines/fontdiffuser.py` — FontDiffuser 引擎封装
  - 模型加载、风格提取、批量生成接口
  - 占位推理实现（待适配真实 FontDiffuser API）
- [x] `vectorizer.py` — vtracer 矢量化
  - PNG → SVG 转换
  - 批量处理
  - SVG 路径解析（提取轮廓点）
- [x] `font_builder.py` — fonttools TTF 打包
  - TTF 文件构建（cmap / glyf / hmtx / name / head / hhea / OS/2）
  - 图片直接到 TTF 的完整流程
  - HTML 预览生成（@font-face）

### Phase 4: API 层 ✅
- [x] `schemas.py` — Pydantic 请求/响应模型
- [x] `routes.py` — 9 个 REST API 端点
  - 项目 CRUD
  - 图片上传 + OCR 处理
  - 字体生成触发
  - 字符查看/修正
  - TTF 下载 / HTML 预览
- [x] `pipeline.py` — 主 pipeline 编排
  - 项目管理（创建/查询/删除）
  - 异步任务调度
  - 进度跟踪
- [x] `main.py` — FastAPI 入口
  - CORS 配置
  - 静态文件服务
  - 生命周期管理

### Phase 5: 前端界面 ✅
- [x] `Home.vue` — 创建项目页面
- [x] `Upload.vue` — 上传手写照片（拖拽 + 多文件）
- [x] `Characters.vue` — 查看/修正识别结果（网格展示 + 弹窗编辑）
- [x] `Preview.vue` — 生成预览（引擎选择 + 参数调整 + 进度显示）
- [x] `Download.vue` — 下载 TTF + 安装说明
- [x] `api/index.ts` — axios API 封装（全部接口）
- [x] `router.ts` — Vue Router 路由配置

---

## 待完成

### Phase 6: 引擎推理集成 🔲
- [ ] 克隆 HanziGen 仓库，下载预训练模型
- [ ] 阅读 HanziGen 源码，理解推理接口
- [ ] 适配 `engines/hanzigen.py` 中的三个核心方法：
  - `load_model()` — 加载 VQ-VAE + U-Net 权重
  - `extract_style()` — 调用 VQ-VAE 编码器提取风格
  - `_generate_single_batch()` — 调用 DDIM 采样生成字形
- [ ] 克隆 FontDiffuser 仓库，下载预训练模型
- [ ] 适配 `engines/fontdiffuser.py` 中的三个核心方法：
  - `load_model()` — 加载 UNet + Style Encoder
  - `extract_style()` — 调用 Style Encoder + SCR
  - `_generate_single_batch()` — 调用 DPM-Solver++ 采样
- [ ] RTX 2080 显存测试：确认 batch size 和混合精度设置

### Phase 7: 完整 GB2312 字集 🔲
- [ ] 收集完整的 GB2312 一级字集（3755 字）
- [ ] 收集完整的 GB2312 二级字集（3008 字）
- [ ] 生成标准参考字形（宋体/黑体）用于 HanziGen 输入
- [ ] 更新 `charsets.py` 加载完整字集

### Phase 8: 质量优化 🔲
- [ ] 测试真实手写照片，调整预处理参数
- [ ] 优化 OCR 识别准确率（手写体增强）
- [ ] 优化分割效果（合并策略、过滤阈值）
- [ ] 对比两个引擎的生成质量
- [ ] 调整矢量化参数（平滑度、精度）

### Phase 9: 生产就绪 🔲
- [ ] 添加错误处理和日志
- [ ] 添加文件大小/格式校验
- [ ] 添加并发控制（同时只处理一个生成任务）
- [ ] 前端 loading 状态和错误提示完善
- [ ] WebSocket 实时进度推送（替代轮询）
- [ ] 打包部署脚本

---

## 开发日志

### 2026-05-03
- 完成项目整体架构设计
- 完成全部后端代码（12 个模块）
- 完成全部前端代码（5 个页面 + API 封装）
- 生成引擎推理部分为占位实现，待集成真实模型
- 文档：README.md / TECHNICAL.md / INSTALL.md / PROGRESS.md
- 对比 B 方案（CRAFT + ViT + DG-Font + potrace），结论：A 方案全面优于 B
- 采纳 B 方案唯一可取之处：透视校正（auto_perspective_correction），已加入 preprocessor.py
- **环境配置完成**：
  - Python 3.12.9 venv 创建成功
  - PyTorch 2.6.0+cu124 安装，CUDA 验证通过
  - PaddlePaddle GPU 与 PyTorch 有 CUDA 冲突，改用 CPU 版 3.3.1
  - PaddleOCR 3.5.0、fonttools、vtracer、FastAPI 等全部安装
  - 后端服务启动测试通过（http://localhost:8000）
  - 前端 npm install + dev server 测试通过（http://localhost:5173）
  - API 端到端测试通过（创建项目成功）

---

## 技术决策记录

| 决策 | 选择 | 原因 |
|------|------|------|
| 生成引擎 | HanziGen + FontDiffuser 双引擎 | HanziGen 开源可用，FontDiffuser 质量最优 |
| 前端框架 | Vue 3 + Vite | 中文生态好，上手快 |
| OCR 方案 | PaddleOCR | 中文识别最强，Apache 2.0 |
| 矢量化 | vtracer | Python 原生，比 Potrace 更现代 |
| TTF 打包 | fonttools | 纯 Python，无需安装 FontForge |
| 数据库 | SQLite | 轻量，当前阶段够用 |
| 分割方案 | 双模式自动检测 | 用户体验好，无需手动选择纸张类型 |
