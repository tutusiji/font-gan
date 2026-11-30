# 个性字形留出评测

从仓库根目录运行以下命令。默认输入是本地试验目录下的 `ground-truth.json` 和同目录照片 `weixin_17693.jpg`。输出目录需要是新目录。也可以用 `--reference-font` 指定本机可用的中文 TTF 或 TTC 文件。换参考字体时请单独记录结果。

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_personal_style.py --with-ocr --output backend/storage/personal-style-evaluation
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_personal_style.py --with-ocr --all-training-occurrences --output backend/storage/personal-style-evaluation-all
```

随机种子 2026 从排序后的 65 个不同汉字抽取 16 个留出字，余下 49 个作为参考。首个实验按历史试验只保留每个参考字的首次出现。第二个实验使用参考字的每次标注，模拟产品对重复书写样本的使用。两种方案都以汉字身份隔离留出集。同一个留出字出现多次时，其全部裁图都排除在拟合之外。

输出包括：

- `report.json` 包含参考集、留出集、源数据和参考字体的哈希、字形逐项结果及 OCR 指标。平均墨迹 IoU 按 16 个目标字计算，缺失或空白记零。OCR 同时记录首个汉字与目标是否匹配，以及整段识别文本是否与目标完全相同。
- `comparison.png` 对照真实裁字、未调整的参考字体、历史仿射基线、当前引擎输出和 TTF 回渲染。
- `style.json` 是这一书写者的风格参数。默认实验没有加载共享权重，`analytical` 表示使用参考字形与低维几何参数。
- `unseen.ttf` 只包含留出字生成结果和空格。`personal-style.ttf` 同时含参考字的原始已标注轮廓和留出字生成结果。程序用 FontTools 检查码位与轮廓，再让 FreeType 实际渲染每个映射。报告按字符记录三项结果，未映射的字符不交给 FreeType 代画。
- `--with-ocr` 使用本机已有的 PaddleOCR 缓存。没有缓存时会报错，去掉此选项仍可构建字体并评测几何。

## 本地实测

单张 SCUT-HCCDoc 照片，70 个训练裁字、49 个不同训练字，另留出 16 个不同字。引擎在 CPU 上拟合约 2.39 秒，生成约 0.02 秒，未加载共享权重。

| 方法 | 平均墨迹 IoU | 单字 OCR 完全匹配 |
| --- | ---: | ---: |
| 原始宋体 | 0.159 | 15/16 |
| 历史仿射基线 | 0.289 | 16/16 |
| 当前引擎的解析模式 | 0.292 | 16/16 |
| 当前引擎生成字的 TTF 回渲染 | 0.297 | 16/16 |

仅生成字的 TTF 有 16/16 个目标字码位、轮廓及渲染结果，混合 TTF 有 65/65 个。只用训练字首次出现时，当前引擎也得到 0.292 和 16/16。真实照片的 OCR 首个汉字匹配为 15/16，完整文本匹配为 14/16。表中分数只反映当前书写者和留出字，照片中的纸面引导点也可能影响墨迹 IoU。

同一书写者的 16、32、49 字三档均得到 0.292 的墨迹 IoU。此样本无法用于定个人模型的最低原稿数量。另通过生成接口测试 GB2312，6,763 个汉字全部进入最终 TTF，FontTools 检出有效轮廓，FreeType 逐字渲染均有墨迹。65 个来自原稿，6,698 个为待核对的几何补字，打包耗时包含约 37.3 秒的建模、生成与字体导出。这个扩展测试验证字库工程覆盖，未逐字评估正确率或笔迹相似度。

## 评估更多书写者

### 复现 CASIA 官方子集

固定书写者编号取自 CASIA-HWDB1.1 的官方训练集和测试集。下载器只请求 ZIP 索引与选中的完整 GNT 成员。首次下载以前请阅读 CASIA 学术使用条款。下载样本仅用于非商业学术研究，版权由中科院自动化所保留。[CASIA 学术使用条款](https://nlpr.ia.ac.cn/databases/handwriting/Application_form.html)

| 子集 | 训练书写者 | 测试书写者 | 压缩成员 |
| --- | --- | --- | ---: |
| `pilot` | 1001–1008、1121–1124（12 位） | 1241–1246（6 位） | 约 133 MB |
| `extension` | 1009–1014、1125–1130（12 位） | 1247–1254（8 位） | 约 156 MB |
| `v3` | 1015–1026、1131–1142（24 位） | 1255–1270（16 位） | 约 305 MB |
| `v4` | — | 1271–1282（12 位） | 约 111 MB |

```powershell
.\venv\Scripts\python.exe backend/scripts/fetch_casia_hwdb_subset.py --subset pilot
.\venv\Scripts\python.exe backend/scripts/fetch_casia_hwdb_subset.py --subset extension
.\venv\Scripts\python.exe backend/scripts/fetch_casia_hwdb_subset.py --subset v3
.\venv\Scripts\python.exe backend/scripts/fetch_casia_hwdb_subset.py --subset v4
```

前 3 组默认分别写入 `backend/storage/casia-hwdb11-sparse/`、`backend/storage/casia-hwdb11-extension/` 和 `backend/storage/casia-hwdb11-v3/`，解压后约占 1.73 GB。v4 默认写入 `backend/storage/casia-hwdb11-v4/test/`，解压后约占 327 MB，其 12 位书写者与此前三组互斥。每批的 `sources.json` 记录官方 ZIP、成员 CRC 和原始文件 SHA-256。可加 `--output` 指定目录，加 `--verify-only` 只联网查询官方索引并检查本地文件。已有文件如果与官方 CRC 不符，脚本会退出并保留该文件。

```powershell
.\venv\Scripts\python.exe backend/scripts/prepare_hwdb_personal_style.py --train-gnt-dir backend/storage/casia-hwdb11-sparse/train --test-gnt-dir backend/storage/casia-hwdb11-sparse/test --output backend/storage/casia-hwdb11-pilot-manifests
```

### 复现部件字典与覆盖率

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/component_resources.py
.\venv\Scripts\python.exe -X utf8 backend/scripts/component_resources.py --split backend/storage/casia-personal-v3/split.json --support-count 64
```

脚本按固定提交下载 Make Me a Hanzi 的 `dictionary.txt` 及 LGPLv3-or-later 许可文件，校验 SHA-256，并在 `backend/storage/components/makemeahanzi/source.json` 记录来源。覆盖率按汉字描述序列中的左右、上下和三分结构估计参考字墨迹内的矩形区域。统计只计可推导的已知部件，跳过包围、重叠和未知分支。矩形采用等比分区，实际笔画可能跨越边界。[上游数据许可](https://github.com/skishore/makemeahanzi/blob/bddc96d41bef78427ed0e034e9f7e31d71fd1b92/COPYING)

v3 的 48 个目标字均有字典条目，41 个目标字可推导出合计 83 个部件区域。按评测种子选取 64 个支持字后，有 22 个目标字至少包含一个部件和位置均相同的区域，共匹配 22 个区域。使用全部 128 个支持字时，匹配增至 29 个目标字和 32 个区域。

### 自备标注

为每位书写者准备一个本地 JSON 清单，使用不含姓名的稳定 `writer` 标识。每张图片放在清单同级或子目录下，按该图片的像素坐标记录已核对的汉字框。格式示例：

```json
{
  "writer": "writer-001",
  "sources": [
    {"filename": "page-01.png", "width": 1200, "height": 900}
  ],
  "glyphs": [
    {"file": "page-01.png", "char": "字", "x": 12, "y": 15, "w": 42, "h": 52}
  ]
}
```

每份清单需要至少 `--holdout-count` 加 1 个不同字。图片记录还可提供 `url`、`sha256` 和 `license`。历史试验采用单个 `source` 字段及 `text` 字段，程序也可读取。

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_personal_style.py --writer-manifest D:/samples/writer-a.json --writer-manifest D:/samples/writer-b.json --reference-font D:/fonts/Reference.ttf --all-training-occurrences --output backend/storage/personal-style-multiwriter
```

学习版的对照同时用同一组参考字和留出字运行学习版与当前解析版。`report.json` 记录逐字差值，`paired-summary.json` 按参考字数量汇总书写者级平均值。至少有两位书写者时，同时报告按书写者重采样的描述性 95% 区间。两种方法缺失或空白的输出仍计入分母。此前的 SCUT-HCCDoc 单照片试验仅使用解析版，样本适用数据集的非商业研究约定。[来源与使用说明](https://github.com/HCIILAB/SCUT-HCCDoc_Dataset_Release)

### 严格隔离共享训练数据

固定留出字文件可以是 UTF-8 文本，也可以是 `{"held_out_chars":["日","月"]}` 这种 JSON。以下命令用训练作者的清单拟合共享模型，并在两个不同作者上测相同留出字。每个评测作者都要有全部留出字和足够的非留出参考字。

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/train_personal_style.py --writer-manifest D:/samples/train-a/manifest.json --writer-manifest D:/samples/train-b/manifest.json --reference-font D:/fonts/Reference.ttf --exclude-held-out-file D:/samples/split.json --output backend/storage/shared.pt
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_personal_style.py --writer-manifest D:/samples/test-a/manifest.json --writer-manifest D:/samples/test-b/manifest.json --reference-font D:/fonts/Reference.ttf --shared-checkpoint backend/storage/shared.pt --require-checkpoint-provenance --held-out-file D:/samples/split.json --strict-pretraining-targets --with-ocr --output backend/storage/strict-evaluation
```

训练会写出与权重、参考字体哈希关联的 `shared.pt.split.json`。评测拒绝训练与评测间重复的书写者或相同原始文件，并在严格模式校验共享训练字表没有留出字。`--tuning-writer-manifest` 可加入一组独立的开发作者供交集核验。训练和评测清单应采用同一套书写者编号，照片经过重新编码或裁切时需另外记录同源关系。旧权重可直接评测，缺少清单时报告会标为来源无法核验。

### 独立盲评

下列命令为每个评测作者随机抽取最多八个同字对照，随机化左右位置并生成一个可离线打开的 HTML。含书写者代号和方法映射的 `answer-key.json` 由组织者单独保留，只分发 `reviewer/review.html`。有多个样本量档位时，用 `--support-count` 指定一个档位。

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/blind_style_review.py prepare backend/storage/strict-evaluation backend/storage/style-review --per-writer 8
.\venv\Scripts\python.exe -X utf8 backend/scripts/blind_style_review.py score backend/storage/style-review/answer-key.json D:/reviews/rater-a.json D:/reviews/rater-b.json --output backend/storage/style-review/scores.json
```

评阅者比较 A、B 哪个更接近真实手写，也可选择难分高下或两者均不可接受。报告包含每位书写者和总体票数，同分与两者均不可接受的票计入分母。盲评统计笔迹偏好，文字正确率单独评估。

### 补字选择与逐字盲读

`evaluate_content_router.py` 读取两组已有的配对评测结果。在开发组拟合 PaddleOCR 一致性阈值和独立的轮廓阈值，再固定规则评估另一组书写者。两组书写者编号和源文件哈希不得重复。`--require-matched-protocol` 进一步要求共享权重、生成模式、支持字数量、固定留出字和 OCR 配置一致。

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/evaluate_content_router.py --develop backend/storage/casia-personal-v3/development-fast --test backend/storage/casia-personal-v3/results-fast --support-count 64 --expected-development-writers 8 --expected-test-writers 16 --require-matched-protocol --output backend/storage/casia-personal-v3/content-routing.json
.\venv\Scripts\python.exe -X utf8 backend/scripts/blind_content_review.py prepare backend/storage/casia-personal-v3/results-fast backend/storage/casia-personal-v3/content-review --support-count 64 --per-writer 4
.\venv\Scripts\python.exe -X utf8 backend/scripts/blind_content_review.py score backend/storage/casia-personal-v3/content-review/answer-key.json D:/reviews/reader-a.json --routing backend/storage/casia-personal-v3/content-routing.json --output backend/storage/casia-personal-v3/content-review/scores.json
```

选择报告同时记录保留比例、退回解析补字的比例、与真实留出字的墨迹重合及距离。误收测试用同一书写者的其他字故意替代目标字，按形状最近挑选，结果衡量规则对这组错字对照的敏感度。PaddleOCR 筛选后与 PaddleOCR 高度一致是规则本身的结果，文字可读性另以逐字盲读评估。

可用 `--independent-content-report backend/storage/casia-personal-v3/results-fast/closed-set-content.json` 加入 `score_closed_set_content.py` 的固定字表识别结果。选择报告逐个核对书写者、原评测报告哈希和留出字，再按实际选取的字形统计前一名、前三名命中率。所有目标字口径将弃选计为未命中，已输出口径仅统计实际生成的字形。

在逐字盲读 HTML 中，每个题目只显示字形和随机题号。真实手写、学习版和解析版混排，目标字、书写者和生成方法只存在于私有答题键。组织者只提供 `reviewer/review.html`。不可辨识和未生成的字都计入正确率的分母。
提供 `--routing` 时，盲读结果也按每项固定选择策略实际选取的字形汇总。

#### CASIA v3 选择试验

同一权重、生成配置和 OCR 设置用于 8 位开发书写者和 16 位独立测试书写者。每人使用 64 个参考字，评估相同的 48 个留出字。下表的墨迹 IoU 和固定字表首选命中率均按 768 个目标计，弃选计零。

| 选择策略 | 输出数 | 平均墨迹 IoU | 固定字表首选命中 |
| --- | ---: | ---: | ---: |
| 全部学习版 | 768 | 0.21242 | 479/768 |
| 全部解析版 | 768 | 0.20433 | 455/768 |
| PaddleOCR 完全匹配后输出 | 713 | 0.19764 | 446/768 |
| PaddleOCR 完全匹配，余字采用解析候选 | 768 | 0.21194 | 472/768 |
| 形状和连通性筛选 | 277 | 0.07611 | 162/768 |

PaddleOCR 筛选通过了 378/768 个真实手写对照和 0/768 个形状最近的错字对照。按已输出字计，固定字表首选命中为 446/713（62.55%），全部学习版为 479/768（62.37%）。形状规则未通过任何真实手写对照。这组结果用于离线比较。已准备 192 题的逐字盲读包，尚无人工答卷。

重复传入 `--support-count` 可测不同样本量。小样本档包含在大样本档中，所有档位使用同一批留出字，按书写者和样本量汇总到 `summary.json`。正式校准可以使用 `--holdout-count 100 --support-count 32 --support-count 64 --support-count 128 --support-count 256 --support-count 512`，每位评测者需有足够的真迹。当次单人测试可使用 16、32、49 档。OCR 与墨迹 IoU 用于诊断，个人笔迹评分需另用独立书写者和同字盲评校准。
