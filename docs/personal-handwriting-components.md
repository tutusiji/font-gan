# V4 偏旁迁移与字体修订

## 偏旁迁移

V4 在 V3 字形上添加偏旁局部变形。根据汉字结构匹配同一个偏旁的左侧、右侧、顶部或底部写法。参考字与模板对齐后，估计局部中心位置和墨迹跨度的偏移，再应用于目标字。偏旁位置以字形结构和墨迹投影近似，存在笔画跨区域的情况。每次变形检查墨迹面积、连通区域和内部孔洞。匹配证据不足或变形未通过检查时，沿用 V3 字形。V4 实验复用 V3 的真实书写者权重。

使用官方 CASIA-HWDB1.1 的 1271–1282 号书写者做独立测试，8 位此前用过的书写者作为开发样本及闭集识别的真迹模板。每人有 128 个参考字和相同的 64 个目标字。64 个目标字从共享训练、个人参考以及此前 CASIA V2、V3 的留出目标中排除。固定相同参考字、几何参数和权重，对比 V3 和启用偏旁迁移的 V4。 [字典及许可证](https://github.com/skishore/makemeahanzi/blob/master/COPYING) · [CASIA 学术研究条件](https://nlpr.ia.ac.cn/databases/handwriting/Application_form.html)

| 方案 | 平均墨迹 IoU | 单字 PaddleOCR | 闭集首选匹配 | TTF 可渲染 |
| --- | ---: | ---: | ---: | ---: |
| V3 栅格 | 0.22965 | 722/768 | 393/768 | — |
| V4 栅格 | 0.23058 | 722/768 | 401/768 | — |
| V3 TTF 回渲染 | 0.23114 | 726/768 | 389/768 | 768/768 |
| V4 TTF 回渲染 | 0.23207 | 734/768 | 392/768 | 768/768 |

768 个目标中，672 个有可用的近似偏旁区域，505 个找到同位置参考，477 个实际应用了局部变形。整体 IoU 增加 0.00093，应用变形的字上平均增加 0.00150。固定全局几何和可比较的偏旁后，把局部参考换成另一位作者，正确参考的整体 IoU 仅高 0.00052，按作者重采样的 95% 区间为 −0.00014 至 +0.00118。仅检查偏旁区域时差距为 +0.00047，区间同样跨过零。V4 仍为研究对照，个人风格分等待更可靠的证据。

按同位置偏旁优先选样时，以 8 位开发书写者的同一个 128 字候选池为例，固定选 64 字。相比随机选 64 字，实际应用偏旁迁移的目标从 212/512 增至 316/512，与使用全部 128 字的 311/512 接近。本次选样提高了可迁移覆盖，实际相似度增益仍很小。 [独立测试摘要](../backend/storage/casia-personal-v4/results/summary.json) · [定向选样结果](../backend/storage/casia-personal-v4/development-targeted-64/summary.json)

## 修订字体

在结果页勾选要剔除的补字，点击「保存修订字体」。重新打包沿用初始版本的有效轮廓和字距，原稿字保留。取消勾选并保存可恢复已剔除的字。每次修改以当前版本为起点，服务端在新 TTF 及其逐字清单核对一致后发布新版本。旧的下载链接仍指向其原版本。报告把用户剔除、未生成和待核对分开计数。

## 复现

```powershell
$compareV4 = 'backend/storage/casia-personal-v4-repro'
.\venv\Scripts\python.exe -X utf8 backend/scripts/fetch_casia_hwdb_subset.py --subset v4
.\venv\Scripts\python.exe -X utf8 backend/scripts/component_resources.py
.\venv\Scripts\python.exe -X utf8 backend/scripts/prepare_hwdb_personal_style.py --existing-training-split backend/storage/casia-personal-v3/split.json --test-gnt-dir backend/storage/casia-hwdb11-v4/test --tuning-gnt-dir backend/storage/casia-hwdb11-extension/test --avoid-holdout-file backend/storage/casia-personal-v3/split.json --avoid-holdout-file backend/storage/casia-personal-v2-confirm/split.json --avoid-holdout-file backend/storage/casia-personal-v2-pilot/split.json --output $compareV4 --train-chars 512 --test-support-chars 128 --holdout-count 64
$testV4 = @()
$devV4 = @()
Get-ChildItem "$compareV4/test" -Filter '*.json' | Sort-Object Name | ForEach-Object { $testV4 += @('--writer-manifest', $_.FullName) }
Get-ChildItem "$compareV4/tuning" -Filter '*.json' | Sort-Object Name | ForEach-Object { $devV4 += @('--development-writer-manifest', $_.FullName) }
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_component_transfer.py @testV4 @devV4 --expected-writers 12 --reference-font C:/Windows/Fonts/simsun.ttc --shared-checkpoint backend/storage/casia-personal-v3/shared.pt --dictionary backend/storage/components/makemeahanzi/dictionary.txt --held-out-file "$compareV4/split.json" --support-count 128 --with-ocr --device cuda --output "$compareV4/results"
```
