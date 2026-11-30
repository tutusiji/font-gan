# 个人笔迹推理内核

## 拟合与推理

网页上经确认的原稿字用于拟合个人笔迹。内核将整体字面比例、倾斜、笔画粗细、学习模型的参考特征和可选的偏旁位置调整保存在版本化的 `style.json`。同一项目追加目标字时可复用这份配置。这里的拟合是提取参考信息与几何参数，不是训练个人模型权重；当前不执行个人 adapter 适配。改动原稿标签或笔迹后，项目会重新拟合。

当前 V3 是以参考字体为内容约束的**有界模板形变**：局部位移范数最多 2.5 像素，轮廓修正限于现有墨迹附近。V4 叠加同偏旁、同位置的近似区域几何迁移和结构保护。参考不足时沿用学习式形变或全局几何补偿，不能据此声称合成了本人未曾提供的笔画写法。找不到模板、候选没有可用墨迹、偏旁变形未通过结构检查，以及栅格无法转为轮廓，都会在逐字报告中区分。即使生成了可打包的轮廓，补字仍需核对。

`InferenceEngine` 协议统一 `supports`、`fit_style`、`load_style` 与 `infer`，`InferenceProfile` 负责可保存的个人配置。推理按请求中的不同目标字返回 `GlyphInference`，失败项也保留；`GlyphProvenance` 描述来源而不是猜测风格分。这使未来模型能够替换当前形变后端，不表示未来生成器已经实现。

报告的证据数表示为该偏旁和位置提供可用参考的不同字种数，并可查看这些原稿字。补写建议覆盖当前目标缺少的偏旁写法，按结构推导。证据数和可迁移覆盖用于解释生成过程，个人笔迹相似度需另行验证。

[推理协议](../backend/core/engines/inference.py) · [当前形变模型](../backend/core/engines/personal_model.py) · [目标生成架构及证据](personal-handwriting-architecture.md)

## 个人配置、资源清单与复现

`PersonalInferenceProfile` 的格式为 `fontgen.personal-inference`，当前配置版本为 1；它与共享权重的模型版本不是同一个版本号。配置保存：

- `base_style`：几何、参考特征、有效样本实例数/不同字种数，以及参考字体与共享 checkpoint 的指纹。
- `reference_characters`、偏旁调整及其来源字，字典/布局指纹、几何模式和实际形变强度。
- `sample_fingerprint`：对拟合输入的字符标签、栅格类型、形状及像素计算 SHA-256，并排序聚合。同一批输入改变标签或图像会改变指纹；重复样本计入指纹，重排不改变它。指纹只能核对输入身份，不能证明标注准确或样本优质。
- `quality_assessment`：可选的按字留出诊断及其状态。旧配置缺少该字段时保留「未评估」，不能填零或假设已经通过；旧配置没有样本指纹时也不能视为已验证来源。

版本化推理摘要同时给出 `profile_version` 和 `model_manifest`。当前清单包含 `format`、`base_mode`、`reference_font_sha256`、`shared_checkpoint_sha256`、`component_dictionary_sha256`、`sample_sha256`、`config_sha256`、`sample_count`、`unique_samples` 与 `maximum_style_references`；布局指纹、几何与强度另保存在个人配置及推理摘要中。共享模型架构版本由 checkpoint 自身声明，不能把个人配置版本当作模型架构版本。

`config_fingerprint` 是集中配置清单的哈希，持久化并在加载时比对；它与资源内容指纹含义不同。当前配置身份包括资源路径、设备和参考库上限，因此只改路径或设备也可能要求重新拟合；路径相同则不能证明文件内容相同。加载还须核对参考字体、共享权重、字典/布局、几何模式及强度，条件不兼容时不能静默套用旧特征。旧配置缺少配置指纹时不补造该证据。清单和指纹都不是训练完成或质量达标的凭证。

## 配置

默认启用推理内核，使用经配置的共享形变模型或几何拟合。`PersonalInferenceConfig` 集中声明参考字体、共享 checkpoint、设备、本地偏旁字典、偏旁/学习式形变强度、参考库上限与几何模式，由引擎工厂构建后端；网页任务和独立推理命令应使用一致的有效配置，不能各自暗设不同默认值。

| 配置 | 默认值或约束 |
|---|---|
| `reference_font` | 必须有可用的中文参考字体；环境入口为 `FONTGEN_REFERENCE_FONT`。 |
| `shared_checkpoint` / `device` | 未指定共享权重时为显式几何基线；设备默认为 `cpu`。 |
| `dictionary_path` / `component_strength` | 偏旁强度默认为 0；启用时必须有可读取的本地字典。 |
| `deformation_strength` | 默认为 1；两种强度均须在 0 到 1 之间。 |
| `max_style_references` | 默认 32，上限 128；非默认值需 V3 共享权重。这是特征库的参考字上限，不是用户原稿数门槛。 |
| `geometry_mode` | 可为 `robust`、`calibrated`，或按后端/偏旁设置推导。 |

偏旁迁移需显式设置本地字典与强度。生成过程只读取本地文件。可从仓库根目录通过 `backend/scripts/component_resources.py` 单独获取字典及其许可证。

启用偏旁迁移时默认用原稿校准整体几何，与 V4 评测相同。共享模型在关闭偏旁迁移时沿用原先的稳健估计。可用 `FONTGEN_GEOMETRY_MODE` 明确选择 `calibrated` 或 `robust`，若另行设置，独立推理命令需使用相同的 `--geometry-mode`。下面的 128 字参考库配置以 V3 checkpoint 为前提，不是所有后端通用的默认配置。

```powershell
$env:FONTGEN_REFERENCE_FONT = 'C:/Windows/Fonts/simsun.ttc'
$env:FONTGEN_SHARED_CHECKPOINT = (Resolve-Path backend/storage/casia-personal-v3/shared.pt).Path
$env:FONTGEN_MODEL_DEVICE = 'cuda'
$env:FONTGEN_MAX_STYLE_REFERENCES = '128'
$env:FONTGEN_COMPONENT_DICTIONARY = (Resolve-Path backend/storage/components/makemeahanzi/dictionary.txt).Path
$env:FONTGEN_COMPONENT_STRENGTH = '1'
$env:FONTGEN_DEFORMATION_STRENGTH = '1'
```

共享模型和字典受其来源许可约束。CASIA 权重与本地样张用于研究，偏旁迁移的真实留出测试见 [V4 偏旁迁移评测](personal-handwriting-components.md)。

## 按字留出诊断与证据等级

`quality_assessment` 的度量名为 `writer_held_out_shape_iou`，实际口径是**同一书写者内部、按不同字符严格留出**的栅格形状诊断，不是把该书写者从共享训练中排除的独立评测，也不是风格还原分。

1. 按模板支持情况取得不同字符，至少 5 个可用不同字才启动诊断；5 仅是当前诊断的计算条件。
2. 用固定随机种子选取约 20% 的不同字符作为留出集，至少留出 1 字并保留至少 2 个支持字。先确定码位集合，再从拟合输入排除这些字符的**全部实例**，几何、参考特征与偏旁证据均不得看到目标真迹。不能只随机拆裁字图片。
3. 仅用剩余支持样本重新拟合临时配置，对留出字推理。按字符取代表真迹与预测栅格计算墨迹 IoU；不能生成的目标计 0，不能从均值分母中丢弃。正式续生成仍使用完整支持集拟合的个人配置，诊断不能反向引入留出目标。
4. 报告 `shape_iou_mean`、按留出字符重采样的 `shape_iou_ci95`、`support_characters`、`holdout_characters` 与 `assessment_status`。当前区间不是按独立书写者计算，也不反映换一批参考样本的不确定性；极小留出集的区间不能当作充分验证。

未满足计算条件时 `assessment_status=insufficient_data`，均值与区间为空；算出结果时为 `estimated`。`style_fidelity_score` 仍为空，`style_fidelity_status=not_calibrated`，`model_weight_adaptation=not_performed`。旧配置缺少诊断时为未评估。**不能把 IoU 乘以 100 当作个人风格分**，也不能把参考字数量、偏旁覆盖、OCR 通过或 TTF 可渲染率合成为没有校准依据的「还原度」。

过程来源、个人按字形状诊断、独立书写者对照、人工盲评与校准是不同证据层级，不能互相替代。只有未来完成多人隔离评测及同字笔迹盲评后，才有依据讨论风格分和样本充分阈值；本诊断也不自动证明目标码位已从共享预训练中排除。

当前支持曲线档位是 **16/32/64/128**，最大参考库为 **128**。V3 在固定 16 位书写者、每人 48 个目标字上，IoU 从 0.2100、0.2115、0.2124 到 0.2125，64 到 128 的增益接近平坦。V4 使用不同的 12 位测试书写者、64 个目标字及偏旁设置，128 字参考时 V3/V4 的 IoU 为 0.22965/0.23058；其开发集定向 64 字提高了偏旁迁移覆盖，不是证明 64 字足够的学习曲线。两版正确/交换作者对照的区间均跨零，尚无可靠样本门槛。`initial_trial_point=64` 与 `trial_point_status` 仅标明试验档位；**64 不是准入门槛或质量保证**。256/512 需要更大的不同字数据集、特征内存与实现上限调整以及内存/显存测试，当前不能直接配置。

[诊断实现](../backend/core/engines/inference_evidence.py) · [V3 曲线及作者对照](personal-handwriting-v3.md) · [V4 不同组件实验](personal-handwriting-components.md)

## 逐字来源与补偿

每个不同目标字保留成功或失败记录。`source` 区分 `original`、`inferred`、`missing`；导出的补字状态为 `needs_review`。`inference.method` 只说明实际栅格方法：`analytical` 是全局几何基线，`learned` 是当前共享有界形变，`component` 是确实应用了局部偏旁调整。方法名称不能充当质量分或审核结论。

`matched_components` 列出偏旁、位置、不同来源字数及 `reference_chars`。`layout_components`、`eligible_components` 和 `applied_components` 分别表示布局、可用区域与实际应用情况；匹配到参考不代表局部变形一定通过结构检查。缺少参考、结构保护拒绝、部分匹配和未产生有效调整，分别通过 `no_reference`、`shape_guard`、`partial_reference`、`no_effect` 等原因追溯；模板缺失、空候选与轮廓不可导出分别为 `unsupported_template`、`empty_candidate`、`unexportable_outline`。

补偿来源随逐字结果记录：确实应用局部偏旁调整时标 `local_reference`，未应用局部调整而使用共享先验或全局几何时标 `prior_compensation`，无候选时为 `unavailable`，缺少足够来源信息时为 `unverified`。这些 `evidence_status` 描述证据性质，不是由低到高的风格分级。混合局部参考与补偿的字仍须保留匹配列表、实际应用数和回退原因，不能只凭 `local_reference` 推断全字均有本人证据。共享先验与生成候选不能计作新增个人原稿。

报告级 `compensation` 汇总策略 `reference_conditioned_shared_prior`、是否低于初始试验点及少样本先验补偿说明。它描述整体补偿机制，逐字实际路径仍以 `inference` 为准；未配置共享 checkpoint 时，补偿来自几何基线，不能把策略名称解释成加载了学习权重。

## 仅用已保存的个人配置续生成

在预览与下载页面保存「个人笔迹参数」。在同一参考字体、共享权重、偏旁字典和推理强度下，可直接生成另一批汉字。

```powershell
.\venv\Scripts\python.exe -X utf8 backend/scripts/infer_personal_font.py --profile D:/handwriting/style.json --reference-font C:/Windows/Fonts/simsun.ttc --shared-checkpoint backend/storage/casia-personal-v3/shared.pt --component-dictionary backend/storage/components/makemeahanzi/dictionary.txt --component-strength 1 --device cuda --target-text '湖海江河' --output backend/storage/profile-reuse-example
```

输出目录包含 `personal-inferred.ttf` 和 `generation-report.json`。命令从参数推得的字形标记为补字；报告同时保留配置/模型来源、可用的质量诊断及逐字方法和补偿原因。实际覆盖以打包后的 TTF 检查为准，补字默认待核对，`style_score` 保持空值。网页项目仍会使用原稿轮廓导出已写字。现有基础配置仅在兼容的原有推理模式下加载；启用偏旁迁移时，项目会用原稿重新提取需要的部件信息。续生成复用已提取的特征，不是新一轮个人权重训练。

## 后续生成式后端（未实现）

未来拟通过同一推理协议接入共享内容/风格生成主干：目标结构编码器、个人多参考编码器、Transformer 支持集聚合与交叉注意力，以及能重建个人笔画的残差生成器。扩散是可选的细化或候选分支；个人 adapter 仅在优于冻结共享主干的独立验证后考虑。**这些生成式模块、个人 adapter 训练及其权重导出目前均未实现**。当前保存的 `style.json` 是有界形变的参考配置，不能描述为未来生成主干或 adapter 的已训练权重。
