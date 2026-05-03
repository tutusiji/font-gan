# 安装部署指南

## 当前环境（已配置）

| 项目 | 状态 |
|------|------|
| 操作系统 | Windows 11 Pro |
| 现有 Python | 3.13.1（默认）+ 3.12.9（项目用） |
| GPU | RTX 2080 |
| CUDA 驱动 | 591.86 (CUDA 13.1) |
| PyTorch | 2.6.0+cu124 |
| PaddlePaddle | 3.3.1 (CPU) |
| Conda | 未安装，使用 venv |
| 虚拟环境 | `backend/venv/` (Python 3.12.9) |

> **注意**：PaddlePaddle 使用 CPU 版本，因为 GPU 版本与 PyTorch 存在 CUDA 冲突。OCR 用 CPU 足够快。

## 环境要求

| 项目 | 要求 | 说明 |
|------|------|------|
| Python | **3.11 或 3.12** | PaddlePaddle 不支持 3.13，需额外安装 |
| Node.js | 18+ | 前端构建 |
| CUDA | 11.8 或 12.x | 需与 PyTorch 版本匹配 |
| 显存 | 8GB (RTX 2080) | 够用 |
| 磁盘 | 5GB+ | 含模型权重 |

---

## 一、安装 Python 3.12（必需）

PaddlePaddle 目前不支持 Python 3.13，需要安装 3.12 并行使用。

### 1.1 下载安装 Python 3.12

1. 访问 https://www.python.org/downloads/release/python-3129/
2. 下载 **Windows installer (64-bit)**
3. 运行安装程序，**重要**：
   - 勾选 "Add python.exe to PATH"
   - 选择 "Customize installation"
   - 安装路径建议改为 `C:\Python312`（方便区分）

### 1.2 验证安装

安装完成后，打开**新的** PowerShell 窗口：

```powershell
# 查看所有 Python 版本
py --list

# 应该能看到：
# -V:3.13 *       (当前默认)
# -V:3.12 ...

# 使用 Python 3.12
py -3.12 --version
# Python 3.12.x
```

### 1.3 如果 `py` 命令不可用

直接用完整路径：

```powershell
C:\Python312\python.exe --version
```

---

## 二、创建虚拟环境

```powershell
cd D:\CodeLab\font-gen\backend

# 使用 Python 3.12 创建虚拟环境
py -3.12 -m venv venv

# 激活虚拟环境
.\venv\Scripts\Activate.ps1

# 如果 PowerShell 报权限错误，先执行：
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# 验证：确认是 3.12
python --version
# Python 3.12.x
```

激活后终端会显示 `(venv)` 前缀，之后所有命令都在此环境下执行。

---

## 三、安装 PyTorch（CUDA）

先确认你的 CUDA 版本：

```powershell
nvidia-smi
# 查看右上角 CUDA Version，例如 12.x 或 11.8
```

然后安装对应版本的 PyTorch：

```powershell
# CUDA 11.8
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu118

# CUDA 12.1 / 12.4 / 12.6
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121

# 验证
python -c "import torch; print(f'PyTorch {torch.__version__}'); print(f'CUDA: {torch.cuda.is_available()}'); print(f'GPU: {torch.cuda.get_device_name(0)}')"
# 期望输出：
# PyTorch 2.x.x+cu118 (或 cu121)
# CUDA: True
# GPU: NVIDIA GeForce RTX 2080
```

---

## 四、安装 PaddlePaddle GPU

```powershell
# CUDA 11.8
pip install paddlepaddle-gpu==2.6.1 -i https://mirror.baidu.com/pypi/simple

# CUDA 12.x
pip install paddlepaddle-gpu==3.0.0 -i https://mirror.baidu.com/pypi/simple

# 验证
python -c "import paddle; print(f'PaddlePaddle {paddle.__version__}'); print(paddle.device.get_device())"
```

如果 PaddlePaddle GPU 安装失败，可以用 CPU 版本先跑通流程：

```powershell
pip install paddlepaddle -i https://mirror.baidu.com/pypi/simple
```

---

## 五、安装其他依赖

```powershell
# 确保虚拟环境已激活 (venv)
cd D:\CodeLab\font-gen\backend
pip install -r requirements.txt
```

如果 `vtracer` 安装失败（需要 Rust 编译器）：

```powershell
# 方案 A：安装 Rust（推荐）
# 下载 https://win.rustup.rs/x86_64 运行安装
# 安装后重新打开 PowerShell
pip install vtracer

# 方案 B：跳过 vtracer，后续用 Python 替代方案
# 先注释掉 requirements.txt 中的 vtracer
```

---

## 六、验证全部依赖

```powershell
python -c "
import torch; print(f'torch {torch.__version__}, CUDA={torch.cuda.is_available()}')
import paddle; print(f'paddle {paddle.__version__}')
import cv2; print(f'opencv {cv2.__version__}')
import fontTools; print('fonttools OK')
import fastapi; print(f'fastapi {fastapi.__version__}')
import uvicorn; print('uvicorn OK')
try:
    import vtracer; print('vtracer OK')
except: print('vtracer NOT INSTALLED (可选)')
print('--- ALL CORE DEPS OK ---')
"
```

---

## 七、克隆字体生成引擎

```powershell
cd D:\CodeLab\font-gen

# HanziGen（必需）
git clone https://github.com/wangwenho/HanziGen.git

# FontDiffuser（可选，非商业许可）
git clone https://github.com/yeungchenwa/FontDiffuser.git
```

下载预训练模型权重（按各仓库 README 指引）：

```
hanzigen/
└── checkpoints/      # 放置 VQ-VAE、U-Net 权重文件

fontdiffuser/
└── checkpoints/      # 放置 UNet、Style Encoder 权重文件
```

---

## 八、安装前端

```powershell
cd D:\CodeLab\font-gen\frontend

# 确认 Node.js 已安装
node --version
npm --version

# 如果没有 Node.js，下载安装：https://nodejs.org/

# 安装前端依赖
npm install

# 如果报错
npm install --legacy-peer-deps
```

---

## 九、启动服务

开两个终端窗口：

**终端 1 — 后端：**

```powershell
cd D:\CodeLab\font-gen\backend
.\venv\Scripts\Activate.ps1
python main.py
# 看到 "Pipeline ready" 表示启动成功
# API 文档：http://localhost:8000/docs
```

**终端 2 — 前端：**

```powershell
cd D:\CodeLab\font-gen\frontend
npm run dev
# 看到 Local: http://localhost:5173 表示启动成功
```

然后浏览器打开 http://localhost:5173

---

## 常见问题

### Q: Python 3.13 能直接用吗？

A: 不行。PaddlePaddle 没有 3.13 的预编译包，`pip install paddlepaddle-gpu` 会报错 `No matching distribution`。必须用 3.11 或 3.12。两个版本可以共存，互不影响。

### Q: `py -3.12` 命令找不到？

A: 如果安装 Python 3.12 时没有勾选 "Add to PATH"，用完整路径：
```powershell
C:\Python312\python.exe -m venv venv
```

### Q: PowerShell 执行 `Activate.ps1` 报错？

A: 执行策略限制，运行一次即可：
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### Q: CUDA out of memory？

A: RTX 2080 有 8GB 显存，HanziGen 够用。如果仍不够：
- 减小 `config.py` 中 `BATCH_SIZE`（32 → 16 → 8）
- 确认 `USE_MIXED_PRECISION = True`
- 关闭其他 GPU 应用（浏览器硬件加速等）

### Q: `nvidia-smi` 显示的 CUDA 版本和实际安装的不一致？

A: `nvidia-smi` 显示的是**驱动支持的最高 CUDA 版本**，实际安装的 CUDA 可以更低。PyTorch 的 CUDA 版本要 ≤ 驱动支持的版本。例如驱动显示 12.4，可以装 cu118 或 cu121 都行。

### Q: vtracer 安装失败？

A: vtracer 需要 Rust 编译工具链。安装步骤：
1. 下载 https://win.rustup.rs/x86_64 运行
2. 按提示安装（默认选项即可）
3. **重新打开 PowerShell**
4. `pip install vtracer`
