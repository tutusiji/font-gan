# 真实书写者共享模型实验

第三版实验将书写者约束移到生成字形上，并以新书写者复测。第二版的数字保留在本文作为工程基线。

## 数据与分组

使用中科院 CASIA-HWDB 1.1 的官方离线单字档案。首批选 12 位官方训练书写者及 6 位官方测试书写者。第二批新增 12 位官方训练书写者及 8 位从未参与前一轮开发测试的书写者。首轮用来判断局部模型应采用哪种几何初始化，独立轮只对第二批的 8 位测试者评分。原始 GNT、权重和字形样张留在本地研究目录。

每份 GNT 取某一字种的首个有墨迹的记录。独立轮的每位测试者有 64 个参考字和共同的 32 个留出字。32 个留出字同时从共享训练的目标和参考中排除。程序使用官方书写者 ID、照片哈希和权重哈希检查划分。目标字的标准宋体结构在推理时可用。

CASIA 允许非商业学术研究，并要求研究使用注明数据来源。数据集引用为 Cheng-Lin Liu、Fei Yin、Da-Han Wang、Qiu-Feng Wang，*CASIA Online and Offline Chinese Handwriting Databases*，ICDAR 2011，第 37–41 页。 [官方数据](https://nlpr.ia.ac.cn/databases/handwriting/Offline_database.html) · [使用条件](https://nlpr.ia.ac.cn/databases/handwriting/Application_form.html)

## 模型

用 PyTorch 训练参考字空间特征。目标字的局部结构通过交叉注意力查询参考字的相似局部，再预测有限的笔画位移与轮廓修正。同一书写者的训练参考字与查询字按字种分开，并训练跨字种的书写者特征匹配。个人参数文件保存来自该人原稿的多字空间特征，可用同一份共享权重继续生成其他字。

将相同留出真迹用于三项检查。墨迹 IoU 比较字形形状，OCR 检查可读性，FontTools 和 FreeType 检查 TTF 内容与渲染。固定全局几何后换成其他测试者的局部特征，测输出对具体书写者的依赖。此项是自动诊断，人工笔迹归属由独立的同字 A/B 盲评衡量。

## 实测

首轮在 RTX 2080 上用 12 位书写者的 4,595 个字形训练 42 轮。6 位留出书写者的 192 个目标字平均 IoU 为 0.194，几何拟合为 0.210。固定为同一套几何参数再测，局部模型提高约 0.016。第二轮使用 24 位书写者的 9,187 个字形训练 72 轮，耗时约 227 秒。以下是独立的 8 位书写者、每人 64 个参考字和 32 个留出字的测试；两种方案先做相同的几何拟合。

| 方案 | 平均墨迹 IoU | OCR 完全匹配 | TTF 渲染 |
| --- | ---: | ---: | ---: |
| 标准宋体 | 0.158 | 248/256 | — |
| 几何拟合 | 0.227 | 231/256 | — |
| 几何拟合加共享模型 | 0.249 | 159/256 | — |
| 共享模型生成字的 TTF 回渲染 | 0.250 | 168/256 | 256/256 |

按书写者抽样的 95% 区间为 IoU 增量 0.0199–0.0239、OCR 正确率下降 23.8–31.6 个百分点。真迹自身的 OCR 为 141/256，所以 OCR 是可读性线索，仍需人工盲读。固定几何后互换其他测试者的局部风格，正确书写者的平均 IoU 是 0.249005，错配的平均值是 0.248812。该差异很小，当前结果仅表明模型学到了一些通用手写修正。

| 提供的不同参考字 | 16 | 32 | 64 |
| --- | ---: | ---: | ---: |
| 几何拟合的平均 IoU | 0.229 | 0.231 | 0.227 |
| 加共享模型的平均 IoU | 0.251 | 0.253 | 0.249 |

固定留出字后增加样本没有带来稳定增益，暂无法据此定样本阈值。当前局部模型最多检索 32 个不同参考字，较大样本档还会影响整体几何拟合和选入检索库的参考字。作为照片域对照，把首轮模型用于原有 SCUT-HCCDoc 稿纸。其 16 个补字都进入 TTF，回渲染 OCR 为 16/16，学习版栅格 IoU 为 0.241，低于几何拟合的 0.292。

当前学习权重用于本地研究对比。要提高个人笔迹辨识度，应将训练约束直接作用到生成结果，并优先评测偏旁重用和结构错误；是否用于正式补字，以独立作者的盲读与笔迹盲评决定。已生成盲评题，尚无评审答卷。

## 复现

先按评测说明抓取官方数据的指定成员。使用从仓库根目录启动的 PowerShell 和已安装 CUDA PyTorch 的环境。 [下载与盲评说明](../backend/scripts/PERSONAL_STYLE_EVALUATION.md)

```powershell
$research = 'backend/storage/casia-personal-repro'
$reference = 'C:/Windows/Fonts/simsun.ttc'
.\venv\Scripts\python.exe -X utf8 backend/scripts/prepare_hwdb_personal_style.py --train-gnt-dir backend/storage/casia-hwdb11-sparse/train --additional-train-gnt-dir backend/storage/casia-hwdb11-extension/train --test-gnt-dir backend/storage/casia-hwdb11-extension/test --train-chars 384 --test-support-chars 64 --holdout-count 32 --output $research
$trainArguments = @()
Get-ChildItem -LiteralPath "$research/train" -Filter '*.json' | Sort-Object Name | ForEach-Object { $trainArguments += @('--writer-manifest', $_.FullName) }
.\venv\Scripts\python.exe -X utf8 backend/scripts/train_personal_style.py @trainArguments --reference-font $reference --output "$research/shared.pt" --epochs 72 --support-size 8 --query-size 8 --writers-per-batch 4 --episodes-per-writer 4 --device cuda --exclude-held-out-file "$research/split.json"
$testArguments = @()
Get-ChildItem -LiteralPath "$research/test" -Filter '*.json' | Sort-Object Name | ForEach-Object { $testArguments += @('--writer-manifest', $_.FullName) }
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_personal_style.py @testArguments --reference-font $reference --shared-checkpoint "$research/shared.pt" --held-out-file "$research/split.json" --require-checkpoint-provenance --strict-pretraining-targets --learned-geometry calibrated --with-ocr --device cuda --output "$research/results"
.\venv\Scripts\python.exe -X utf8 backend/scripts/measure_writer_conditioning.py @testArguments --reference-font $reference --shared-checkpoint "$research/shared.pt" --split "$research/split.json" --device cuda --learned-geometry calibrated --output "$research/writer-conditioning.json"
.\venv\Scripts\python.exe -X utf8 backend/scripts/blind_style_review.py prepare "$research/results" "$research/blind-review" --support-count 64 --per-writer 8
```
