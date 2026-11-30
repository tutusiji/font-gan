# 第三版个人笔迹模型

## 模型改动

每个训练任务用同一标准字形、同一全局几何，分别配对正确书写者与另一位书写者的参考特征。模型直接比较两张生成字的真实笔画像素、墨迹轮廓与边缘位置，鼓励正确参考得到更相似的结果。个人模型仍能单独保存，并加载到同一份共享权重生成其他汉字。

变形使用平滑的局部位移场和有限的轮廓修正。位移幅度上限为 2.5 像素，训练增加了笔画内部、远处留白和笔画分布约束。评测设置保留变形强度参数，用于对照共享修正的作用。研究配置支持把最多 128 个参考字存入个人特征库。

## 数据拆分

用 CASIA-HWDB 1.1 官方训练档案的 48 位书写者、24,505 个字形训练。8 位开发与 16 位测试书写者按官方编号及文件哈希隔离。每位测评者有 128 个候选参考字和相同的 48 个目标字。48 个目标字都从共享训练和该人的个人参考中排除。模型可从宋体获取目标字的标准结构。

72 个 GNT 文件全部核验官方 ZIP 成员 CRC 和 SHA-256。所有转换的 28,729 个裁字均与原始档案逐像素复核。扫描单字的结果应与照片样本分开看。 [CASIA 使用条件](https://nlpr.ia.ac.cn/databases/handwriting/Application_form.html) · [V2 评测](personal-handwriting-real-training.md)

## 结果怎么读

在相同全局几何下运行几何拟合、V2 与 V3，考察形状重合度、TTF 覆盖及字形可读性。书写者检验固定该人的全局几何，把局部参考特征换成其他书写者的，再按人聚合墨迹重合度差值。独立的 HOG 识字检查仅在 48 个候选字中评分，用 8 位开发作者的真迹建立模板，与 PaddleOCR 相互补充。可复跑的盲评分别测无提示转写与同字笔迹偏好。

独立样本使用 PaddleOCR 的 80 像素宽度设置处理正向单字，所有对照使用同一套设置。稿纸照片案例仍沿用此前的 320 像素宽度设置。

## 笔迹归属和样本量

48 位书写者训练 45 轮，在 RTX 2080 上用时 353 秒。测试以同一 16 位书写者的 768 个目标字为基准。

| 方案 | 平均墨迹 IoU | PaddleOCR 完全匹配 | 补字 TTF 可渲染 |
| --- | ---: | ---: | ---: |
| 标准宋体 | 0.1444 | 736/768 | — |
| 几何拟合 | 0.2043 | 706/768 | — |
| V2 补字栅格 | 0.2239 | 559/768 | — |
| V2 补字 TTF 回渲染 | 0.2249 | 554/768 | 768/768 |
| V3 补字栅格 | 0.2124 | 706/768 | — |
| V3 补字 TTF 回渲染 | 0.2138 | 726/768 | 768/768 |

在同一组测试里，真迹的 PaddleOCR 完全匹配为 378/768。识别器适合做对照，实际字是否易读由独立盲读判定。V2 和 V3 对比的是各自的已训练权重，训练作者规模和模型结构均有变化。

独立的 48 字闭集检查中，几何拟合、V2、V3 栅格的首选匹配分别是 455、314、479 / 768，真迹是 544 / 768，刻意替换成错误目标字的对照是 1 / 768。这项检查用另一批书写者的真迹提取 HOG 特征，只能验证给定候选范围内的相对表现。96 组笔迹盲评和 192 个无提示盲读题已在本地准备，尚未收集答卷。

按 PaddleOCR 选择补字或回退可以留下 713/768 个目标，但同一规则只接受 378/768 个已知正确的真实手写字。在独立 HOG 检查中，按全部目标计算，筛选后的正确数为 446/768，低于直接用 V3 的 479/768。筛选策略保留为离线对照，未接入默认的产品输出流程。

| 每位书写者的参考字 | 16 | 32 | 64 | 128 |
| --- | ---: | ---: | ---: | ---: |
| 几何拟合平均墨迹 IoU | 0.2023 | 0.2035 | 0.2043 | 0.2044 |
| V3 平均墨迹 IoU | 0.2100 | 0.2115 | 0.2124 | 0.2125 |

固定全局几何和 64 个参考字后，匹配作者与交换作者的平均 IoU 分别为 0.212423 和 0.212200，差值 0.000223。以书写者为单位的 95% 重采样区间为 −0.000266 至 +0.000781。这个差异尚不足以确认可靠的个性化。增加原稿字量带来的轮廓变化很小，本次结果无法设定原稿数量门槛。

原有 SCUT-HCCDoc 照片案例的个人参考为 49 个字，另有 16 个从个人参考中留出。V3 栅格 IoU 为 0.3046，几何拟合为 0.2919。V3 TTF 的 16 个字均可渲染并由 PaddleOCR 完全识别，平均 IoU 为 0.3052。照片案例只有一位书写者。目视对照里，补字仍保留明显的参考字体笔画结构。

## 复现

从仓库根目录执行。预先准备 RTX 2080 或其它支持 CUDA 的环境，使用与共享权重一致的参考字体。代码与本地非商业研究数据分开保存。

```powershell
$rootV3 = 'backend/storage/casia-personal-v3-repro'
$referenceV3 = 'C:/Windows/Fonts/simsun.ttc'
foreach ($batch in @('pilot', 'extension', 'v3')) {
  .\venv\Scripts\python.exe -X utf8 backend/scripts/fetch_casia_hwdb_subset.py --subset $batch
}
.\venv\Scripts\python.exe -X utf8 backend/scripts/prepare_hwdb_personal_style.py --train-gnt-dir backend/storage/casia-hwdb11-sparse/train --additional-train-gnt-dir backend/storage/casia-hwdb11-extension/train --additional-train-gnt-dir backend/storage/casia-hwdb11-v3/train --test-gnt-dir backend/storage/casia-hwdb11-v3/test --tuning-gnt-dir backend/storage/casia-hwdb11-extension/test --output $rootV3 --train-chars 512 --test-support-chars 128 --holdout-count 48
$v3Train = @()
Get-ChildItem "$rootV3/train" -Filter '*.json' | Sort-Object Name | ForEach-Object { $v3Train += @('--writer-manifest', $_.FullName) }
.\venv\Scripts\python.exe -X utf8 backend/scripts/train_personal_style.py @v3Train --reference-font $referenceV3 --output "$rootV3/shared.pt" --epochs 45 --support-size 12 --query-size 8 --writers-per-batch 6 --episodes-per-writer 4 --device cuda --exclude-held-out-file "$rootV3/split.json"
$v3Test = @()
Get-ChildItem "$rootV3/test" -Filter '*.json' | Sort-Object Name | ForEach-Object { $v3Test += @('--writer-manifest', $_.FullName) }
$v3Audit = @()
$v3ContentDev = @()
Get-ChildItem "$rootV3/tuning" -Filter '*.json' | Sort-Object Name | ForEach-Object {
  $v3Audit += @('--tuning-writer-manifest', $_.FullName)
  $v3ContentDev += @('--development-writer-manifest', $_.FullName)
}
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_personal_style.py @v3Test @v3Audit --reference-font $referenceV3 --shared-checkpoint "$rootV3/shared.pt" --held-out-file "$rootV3/split.json" --require-checkpoint-provenance --strict-pretraining-targets --learned-geometry calibrated --max-style-references 128 --support-count 64 --with-ocr --ocr-upright-single-char --skip-historical-affine --device cuda --output "$rootV3/results"
.\venv\Scripts\python.exe -X utf8 backend/scripts/measure_writer_conditioning.py @v3Test --reference-font $referenceV3 --shared-checkpoint "$rootV3/shared.pt" --split "$rootV3/split.json" --device cuda --learned-geometry calibrated --deformation-strength 1 --max-style-references 128 --support-count 64 --output "$rootV3/writer-conditioning.json"
.\venv\Scripts\python.exe -X utf8 backend/scripts/score_closed_set_content.py @v3ContentDev --held-out-file "$rootV3/split.json" --results "$rootV3/results" --support-count 64 --expected-writers 16 --output "$rootV3/content-hog.json"
```
