<template>
  <div class="stage-container download-page">
    <header class="stage-heading download-heading">
      <div>
        <h1>预览与下载</h1>
        <p>试写一段文字，核对原笔迹、补字和缺字，再下载字体。</p>
      </div>
      <RouterLink v-if="project" :to="trainingRoute" class="button button-secondary download-back">
        <el-icon><ArrowLeft /></el-icon>
        返回生成
      </RouterLink>
    </header>

    <section v-if="loading" class="surface download-state" role="status">正在读取字体项目…</section>
    <section v-else-if="loadError" class="surface download-state" role="alert">
      <h2>无法读取项目</h2>
      <p>{{ loadError }}</p>
      <button class="button button-primary" type="button" @click="loadProject">重新加载</button>
    </section>
    <section v-else-if="project && !project.font_ready" class="surface download-state">
      <el-icon class="state-icon"><Document /></el-icon>
      <h2>{{ project.status === 'processing' ? '正在生成字体' : '还没有字体可下载' }}</h2>
      <p>{{ project.status === 'processing' ? '生成完成后，这里会显示字体预览和下载链接。' : '保存手写字的标注并生成后，可在这里预览和下载 TTF 文件。' }}</p>
      <RouterLink :to="trainingRoute" class="button button-primary">
        {{ project.status === 'processing' ? '查看生成进度' : '前往生成页面' }}
        <el-icon><ArrowRight /></el-icon>
      </RouterLink>
    </section>

    <div v-else-if="project" class="download-layout">
      <p v-if="project.status === 'processing'" class="surface previous-output" role="status">
        正在重新生成。这里显示上次完成的字体。 <RouterLink :to="trainingRoute">查看生成进度</RouterLink>
      </p>
      <section class="surface preview-surface" aria-labelledby="font-preview-heading">
        <div class="preview-heading">
          <h2 id="font-preview-heading">字体预览</h2>
          <div class="preview-sizes" role="group" aria-label="预览字号">
            <button v-for="size in previewSizes" :key="size" type="button"
              :aria-pressed="previewSize === size" @click="previewSize = size">
              {{ size }} px
            </button>
          </div>
        </div>

        <div class="preview-specimen" :style="{ '--preview-size': previewSize + 'px' }">
          <div v-if="fontState === 'loading'" class="specimen-state" role="status">
            <el-icon class="download-spinner"><Loading /></el-icon>
            正在加载字体…
          </div>
          <div v-else-if="fontState === 'failed'" class="specimen-state" role="alert">
            <p>无法加载字体预览。</p>
            <button class="button button-secondary" type="button" @click="loadPreviewFont">重新加载字体</button>
          </div>
          <p v-else-if="fontState === 'ready' && previewText.trim()" class="specimen-text" :style="fontStyle">
            <template v-for="(run, index) in textRuns" :key="index"><span :class="run.kind">{{ run.text }}</span></template>
          </p>
          <p v-else class="specimen-state">输入文字后即可预览。</p>
        </div>

        <label class="preview-label" for="preview-text">预览文字</label>
        <textarea
          id="preview-text"
          v-model="previewText"
          rows="2"
          maxlength="140"
          placeholder="输入想要预览的文字"
        ></textarea>
        <div class="preview-controls">
          <div class="preview-presets">
            <button type="button" @click="previewText = defaultText">示例句</button>
            <button v-if="sampleText" type="button" @click="previewText = sampleText">原笔迹字</button>
            <button v-if="inferredSampleText" type="button" @click="previewText = inferredSampleText">查看补字</button>
            <button v-if="previewText" type="button" @click="previewText = ''">清空</button>
          </div>
          <span>{{ Array.from(previewText).length }} / 140</span>
        </div>
        <div v-if="report" class="preview-legend" aria-label="字形预览说明">
          <span class="legend-key"><i class="legend-original" aria-hidden="true"></i>原笔迹</span>
          <span class="legend-key"><i class="legend-inferred" aria-hidden="true"></i>补字待核对</span>
          <span class="legend-key"><i class="legend-missing" aria-hidden="true"></i>系统字体回退</span>
        </div>
        <p v-if="report && previewTotal && fontState === 'ready'" class="preview-note" role="status">
          此段文字 {{ previewCovered }} / {{ previewTotal }} 个字符来自 TTF。空白不计入。
        </p>
        <p v-if="report" class="preview-note">点线字符仅在网页预览时用系统字体显示。</p>
        <p v-else class="preview-note">此字体没有逐字覆盖报告。预览可能使用系统字体回退。</p>
      </section>

      <aside class="surface export-surface" aria-labelledby="font-file-heading">
        <h2 id="font-file-heading">字体文件</h2>
        <div class="file-summary">
          <div class="file-symbol"><el-icon><Document /></el-icon></div>
          <div class="file-name">
            <strong>{{ project.name }}</strong>
            <span>TrueType 字体 · .ttf</span>
          </div>
        </div>
        <dl v-if="report" class="file-metrics">
          <div><dt>TTF 实际收录</dt><dd>{{ report.coverage_count }} 个</dd></div>
          <div><dt>原笔迹</dt><dd>{{ report.traced_count }} 个</dd></div>
          <div><dt>补字待核对</dt><dd>{{ report.review_count }} 个</dd></div>
          <div v-if="report.excluded_count"><dt>已剔除补字</dt><dd>{{ report.excluded_count }} 个</dd></div>
          <div><dt>{{ targetLabel }} · 未生成</dt><dd>{{ report.missing_count }} / {{ report.target_count }} 个</dd></div>
          <div v-if="includedMethods.length">
            <dt>本版补字方式</dt>
            <dd class="method-counts">
              <span v-for="{ method, count } in includedMethods" :key="method">{{ methodLabels[method] }} {{ count }} 个</span>
            </dd>
          </div>
          <div v-else><dt>补字方式</dt><dd>{{ methodLabels[report.method] }}</dd></div>
          <div><dt>笔迹保真度</dt><dd>待校准</dd></div>
        </dl>
        <dl v-else class="file-metrics">
          <div><dt>已生成字形</dt><dd>{{ project.generated_chars }} 个</dd></div>
          <div><dt>标注样本</dt><dd>{{ project.recognized_chars }} 个</dd></div>
        </dl>
        <p v-if="report?.review_count" class="review-note">下载的 TTF 包含待核对的补字。请先检查这些字是否可读、是否符合你的笔迹。</p>
        <a class="button button-primary download-file" :href="downloadUrl">
          <el-icon><Download /></el-icon>
          {{ reviewChanges.size ? '下载当前 TTF 字体' : '下载 TTF 字体' }}
        </a>
        <div v-if="report" class="artifact-links">
          <a :href="generationReportUrl" download>生成报告 <span aria-hidden="true">↓</span></a>
          <a :href="styleModelUrl" download>个人笔迹参数 <span aria-hidden="true">↓</span></a>
        </div>
        <div class="install-help">
          <h3>如何安装</h3>
          <dl>
            <div><dt>Windows</dt><dd>右键点击下载的文件，选择“安装”。</dd></div>
            <div><dt>macOS</dt><dd>双击字体文件，在字体册中选择“安装”。</dd></div>
          </dl>
        </div>
      </aside>

      <section v-if="report" class="surface model-evidence" aria-labelledby="model-evidence-heading">
        <h2 id="model-evidence-heading">模型与证据</h2>
        <p class="evidence-note">原笔迹来自已确认样本的描摹；推断补字仍待逐字核对，局部原稿依据或共享先验补偿均不代表笔迹保真度已验证。</p>
        <dl class="evidence-metrics">
          <div><dt>不同样本字</dt><dd>{{ modelManifest?.unique_samples ?? report.unique_samples }} 个</dd></div>
          <div><dt>原笔迹描摹</dt><dd>{{ report.traced_count }} 个</dd></div>
          <div><dt>推断补字 · 待核对</dt><dd>{{ report.review_count }} 个</dd></div>
          <div>
            <dt>留出字形 IoU</dt>
            <dd>{{ shapeIouLabel }}<span v-if="shapeIouInterval" class="evidence-interval">95% 置信区间 {{ shapeIouInterval }}</span></dd>
          </div>
          <div><dt>笔迹保真度</dt><dd>待校准</dd></div>
          <div v-if="trialPointLabel"><dt>64 字首轮试验点</dt><dd>{{ trialPointLabel }}</dd></div>
        </dl>
        <p class="evidence-note">留出字形 IoU 仅衡量未参与拟合的样本字与推断字形的形状重叠，不是笔迹保真度评分。64 字仅为首轮试验点，不是已验证的质量门槛。</p>
        <p v-if="qualityAssessment?.evidence_characters !== undefined" class="evidence-note">
          评估样本 {{ qualityAssessment.evidence_characters }} 字<span v-if="qualityAssessment.support_characters !== undefined"> · 支持样本 {{ qualityAssessment.support_characters }} 字</span><span v-if="qualityAssessment.holdout_characters !== undefined"> · 留出样本 {{ qualityAssessment.holdout_characters }} 字</span>
        </p>
        <p v-if="qualityAssessment?.model_weight_adaptation === 'not_performed'" class="evidence-note">本次未进行模型权重适配。</p>
        <p v-if="compensation?.strategy === 'reference_conditioned_shared_prior'" class="evidence-note">补偿方式：参考样本条件下的共享先验。<template v-if="compensation.low_sample_count_uses_prior">低样本时使用共享先验补偿。</template></p>
        <p v-if="qualityAssessment?.note" class="evidence-note">{{ qualityAssessment.note }}</p>
        <p v-if="compensation?.note" class="evidence-note">{{ compensation.note }}</p>
        <div v-if="evidenceFingerprints.length" class="evidence-fingerprints" aria-label="证据文件 SHA-256 短指纹">
          <span v-for="fingerprint in evidenceFingerprints" :key="fingerprint.label">{{ fingerprint.label }} <code :title="fingerprint.sha256">{{ fingerprint.sha256.slice(0, 12) }}…</code></span>
        </div>
      </section>

      <section v-if="report" class="surface glyph-inventory" aria-labelledby="glyph-heading">
        <header class="inventory-heading">
          <div><h2 id="glyph-heading" tabindex="-1">逐字核对</h2><p>查看各字的收录情况和生成依据。</p></div>
          <label class="inventory-search"><span>查找汉字</span><input v-model="glyphQuery" type="search" placeholder="输入汉字" aria-label="查找汉字"></label>
        </header>

        <div v-if="hasReviewableGlyphs" class="review-actions">
          <div class="review-action-copy">
            <p>勾选要剔除的补字，取消勾选可恢复。</p>
            <p v-if="reviewChanges.size" role="status">{{ reviewChangeLabel }}</p>
          </div>
          <button v-if="reviewChanges.size" class="button button-secondary" type="button" :disabled="reviewSaving" @click="resetReview">撤销选择</button>
          <button class="button button-primary" type="button" :disabled="!canSaveReview" @click="saveReview">
            <el-icon v-if="reviewSaving" class="download-spinner"><Loading /></el-icon>
            {{ reviewSaving ? '正在保存…' : '保存修订字体' }}
          </button>
        </div>
        <p v-if="reviewMessage" class="review-result" role="status">{{ reviewMessage }}</p>
        <div v-if="reviewError" class="review-result review-error">
          <p role="alert">{{ reviewError }}</p>
          <button v-if="reviewConflict" class="button button-secondary" type="button" @click="loadProject">重新加载项目</button>
        </div>
        <details v-if="sampleSuggestions.length" class="sample-suggestions">
          <summary>可补写的样本（{{ sampleSuggestions.length }} 个）</summary>
          <p>这些字包含目前缺少可用原稿的部件与位置。</p>
          <ul>
            <li v-for="suggestion in sampleSuggestions" :key="suggestion.char">
              <strong>{{ suggestion.char }}</strong>
              <span>{{ suggestion.components.map(componentLabel).join('、') }}</span>
            </li>
          </ul>
          <RouterLink :to="uploadRoute" class="button button-secondary">上传补写样本</RouterLink>
        </details>
        <div class="inventory-filters" role="group" aria-label="筛选字形来源">
          <button v-for="filter in visibleGlyphFilters" :key="filter.id" type="button" :aria-pressed="glyphFilter === filter.id" @click="glyphFilter = filter.id">{{ filter.label }}</button>
        </div>
        <section v-if="selectedGlyph" ref="glyphDetail" class="glyph-detail" tabindex="-1" aria-labelledby="glyph-detail-heading">
          <header>
            <span class="glyph-detail-mark" :class="{ covered: selectedGlyph.included && fontState === 'ready' }" :style="fontStyle" aria-hidden="true">{{ selectedGlyph.char }}</span>
            <div class="glyph-detail-title">
              <h3 id="glyph-detail-heading">「{{ selectedGlyph.char }}」字形</h3>
              <p>{{ glyphLabel(selectedGlyph) }}</p>
            </div>
            <div class="glyph-detail-actions">
              <button v-if="selectedGlyph.included && fontState === 'ready'" class="button button-secondary" type="button" @click="previewGlyph(selectedGlyph.char)">在字体中预览</button>
              <button class="button button-secondary" type="button" @click="closeGlyphDetail">关闭详情</button>
            </div>
          </header>
          <dl v-if="selectedGlyph.inference?.method || selectedGlyph.inference?.matched_components.length || selectedFallback || selectedEvidenceLabel" class="glyph-evidence">
            <div v-if="selectedEvidenceLabel"><dt>证据状态</dt><dd>{{ selectedEvidenceLabel }}</dd></div>
            <div v-if="selectedGlyph.inference?.method"><dt>生成方式</dt><dd>{{ methodLabels[selectedGlyph.inference.method] }}</dd></div>
            <div v-if="selectedGlyph.inference?.matched_components.length">
              <dt>匹配的部件原稿</dt>
              <dd>
                <ul>
                  <li v-for="(item, index) in selectedGlyph.inference.matched_components" :key="index">
                    {{ componentLabel(item) }} · {{ item.evidence }} 个样本字
                    <span v-if="item.reference_chars?.length" class="glyph-reference-chars">
                      · 原稿 {{ item.reference_chars.slice(0, 8).join('、') }}<template v-if="item.reference_chars.length > 8"> 等 {{ item.reference_chars.length }} 字</template>
                    </span>
                  </li>
                </ul>
              </dd>
            </div>
            <div v-if="selectedAppliedSummary">
              <dt>实际调整的部件</dt><dd>{{ selectedAppliedSummary }}</dd>
            </div>
            <div v-if="selectedFallback"><dt>生成记录</dt><dd>{{ selectedFallback }}</dd></div>
          </dl>
        </section>
        <div v-if="visibleGlyphs.length" class="glyph-grid">
          <div v-for="glyph in visibleGlyphs" :key="glyph.char" class="glyph-card" :class="[glyph.source, { 'has-review-change': reviewChanges.has(glyph.char), 'is-selected': selectedGlyph?.char === glyph.char }]">
            <button type="button" class="glyph-tile" :aria-pressed="selectedGlyph?.char === glyph.char"
              :style="fontStyle" :aria-label="`查看${glyph.char}（${glyphLabel(glyph)}）`" @click="selectGlyph(glyph.char, $event)">
              <strong :class="{ covered: glyph.included && fontState === 'ready' }">{{ glyph.char }}</strong>
              <span>{{ glyphLabel(glyph) }}</span>
            </button>
            <label v-if="hasReviewableGlyphs && isReviewableGlyph(glyph)" class="glyph-review">
              <input type="checkbox" :checked="willExcludeGlyph(glyph)" :disabled="reviewSaving || project.status === 'processing' || reviewConflict"
                :aria-label="`剔除${glyph.char}`" @change="toggleGlyphReview(glyph)">
              剔除
            </label>
          </div>
        </div>
        <p v-else class="inventory-empty">没有符合筛选的字形。</p>
        <div class="inventory-pagination">
          <p role="status">共 {{ filteredGlyphs.length }} 个</p>
          <nav v-if="pageCount > 1" aria-label="逐字核对分页">
            <button class="button button-secondary" type="button" :disabled="glyphPage <= 1" @click="glyphPage--">上一页</button>
            <span>{{ glyphPage }} / {{ pageCount }}</span>
            <button class="button button-secondary" type="button" :disabled="glyphPage >= pageCount" @click="glyphPage++">下一页</button>
          </nav>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, useId, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { isAxiosError } from 'axios'
import { ArrowLeft, ArrowRight, Document, Download, Loading } from '@element-plus/icons-vue'
import {
  getCharacters, getDownloadUrl, getGenerationReportUrl, getProject, getStyleModelUrl, saveReviewedFont,
  type ComponentPosition, type GenerationGlyph, type GenerationReport, type GlyphInference, type Project,
} from '../api'

const route = useRoute()
const projectId = computed(() => String(route.params.id))
const trainingRoute = computed(() => ({ name: 'Preview', params: { id: projectId.value } }))
const uploadRoute = computed(() => ({ name: 'Upload', params: { id: projectId.value } }))
const defaultText = '我在这里有好多事想说'
const previewSizes = [32, 48, 64]
const previewSize = ref(48)
const previewText = ref(defaultText)
const sampleText = ref('')
const inferredSampleText = ref('')
const project = ref<Project | null>(null)
const loading = ref(true)
const loadError = ref('')
const fontState = ref<'idle' | 'loading' | 'ready' | 'failed'>('idle')
const fontFamily = `ProjectHandwriting-${useId().replace(/[^a-zA-Z0-9_-]/g, '-')}`
const fontStyle = { '--output-family': `"${fontFamily}"` }
const report = computed(() => project.value?.generation)
const revision = computed(() => report.value?.revision)
const downloadUrl = computed(() => getDownloadUrl(projectId.value, revision.value))
const generationReportUrl = computed(() => getGenerationReportUrl(projectId.value, revision.value))
const styleModelUrl = computed(() => getStyleModelUrl(projectId.value, revision.value))
const modelManifest = computed(() => report.value?.inference?.model_manifest)
const qualityAssessment = computed(() => report.value?.inference?.quality_assessment)
const compensation = computed(() => report.value?.inference?.compensation)
const hasShapeIouEstimate = computed(() => {
  const assessment = qualityAssessment.value
  const score = assessment?.shape_iou_mean
  return assessment?.assessment_status === 'estimated' && assessment.metric === 'writer_held_out_shape_iou'
    && typeof score === 'number' && Number.isFinite(score) && score >= 0 && score <= 1
})
const shapeIouLabel = computed(() => {
  if (hasShapeIouEstimate.value) return `${qualityAssessment.value!.shape_iou_mean!.toFixed(3)}（估计）`
  return qualityAssessment.value?.assessment_status === 'insufficient_data' ? '数据不足' : '尚未评估'
})
const shapeIouInterval = computed(() => {
  const interval = qualityAssessment.value?.shape_iou_ci95
  if (!hasShapeIouEstimate.value || !interval || interval.length !== 2
    || !interval.every(value => Number.isFinite(value) && value >= 0 && value <= 1)
    || interval[0]! > interval[1]!) return ''
  return interval.map(value => value.toFixed(3)).join('–')
})
const trialPointLabel = computed(() => {
  const status = qualityAssessment.value?.trial_point_status
  if (status) return status === 'below' ? '低于试验点' : '达到或超过试验点'
  const below = compensation.value?.below_initial_trial_point
  return below === undefined ? '' : below ? '低于试验点' : '达到或超过试验点'
})
const evidenceFingerprints = computed(() => [
  { label: '样本 SHA-256', sha256: modelManifest.value?.sample_sha256 },
  { label: '共享检查点 SHA-256', sha256: modelManifest.value?.shared_checkpoint_sha256 },
].filter((item): item is { label: string; sha256: string } => Boolean(item.sha256)))
const targetLabels = { preview: '常用字预览', gb2312: '扩展字集', custom: '指定汉字' } as const
const targetLabel = computed(() => report.value ? targetLabels[report.value.target] : '目标字集')
const fontGlyphs = computed(() => new Map((report.value?.glyphs ?? []).filter(glyph => glyph.included).map(glyph => [glyph.char, glyph])))
const methodLabels = { analytical: '笔画与结构拟合', learned: '学习式迁移', component: '部件几何调整' } as const
const componentRoles: Record<string, string> = { left: '左侧', right: '右侧', top: '上部', bottom: '下部', middle: '中部' }
const fallbackLabels: Record<GlyphInference['fallback'], string> = {
  none: '',
  partial_reference: '部分部件缺少同位置原稿。',
  no_reference: '缺少同位置的部件原稿。',
  shape_guard: '字形检查后保留基础补字。',
  no_effect: '匹配到部件原稿后，沿用了基础补字的字形。',
  unsupported_template: '参考字形缺少可用的部件划分。',
  unexportable_outline: '候选字形的轮廓未能写入 TTF。',
  empty_candidate: '生成的候选字形没有可用笔画。',
}
const includedMethods = computed(() => {
  const inference = report.value?.inference
  if (!inference?.methods) return []
  const counts = inference.methods
  return (['analytical', 'learned', 'component'] as const)
    .map(method => ({ method, count: counts[method] ?? 0 }))
    .filter(({ method, count }) => count > 0 || (method === 'component' && inference.component_enabled))
})
const sampleSuggestions = computed(() => report.value?.inference?.sample_suggestions ?? [])
type PreviewRun = 'original' | 'inferred' | 'fallback' | 'whitespace' | 'legacy'
const textRuns = computed(() => {
  const runs: { kind: PreviewRun; text: string }[] = []
  for (const char of previewText.value) {
    const glyph = fontGlyphs.value.get(char)
    const kind = char.trim() === '' ? 'whitespace' : !report.value ? 'legacy' : glyph?.source === 'original' ? 'original' : glyph?.source === 'inferred' ? 'inferred' : 'fallback'
    const last = runs[runs.length - 1]
    if (last?.kind === kind) last.text += char
    else runs.push({ kind, text: char })
  }
  return runs
})
const visibleCharacters = computed(() => Array.from(previewText.value).filter(character => character.trim()))
const previewTotal = computed(() => visibleCharacters.value.length)
const previewCovered = computed(() => visibleCharacters.value.filter(character => fontGlyphs.value.has(character)).length)
const glyphFilters = [
  { id: 'all', label: '全部' }, { id: 'original', label: '原笔迹' },
  { id: 'inferred', label: '补字待核对' }, { id: 'missing', label: '未生成' },
  { id: 'excluded', label: '已剔除' }, { id: 'changes', label: '待保存' },
] as const
type GlyphFilter = typeof glyphFilters[number]['id']
const glyphFilter = ref<GlyphFilter>('all')
const glyphQuery = ref('')
const glyphPage = ref(1)
const selectedChar = ref('')
const glyphDetail = ref<HTMLElement | null>(null)
const selectedGlyph = computed(() => report.value?.glyphs.find(glyph => glyph.char === selectedChar.value))
const selectedFallback = computed(() => {
  const inference = selectedGlyph.value?.inference
  if (inference?.fallback === 'unsupported_template' && !inference.method) return '参考字体没有可用的字形。'
  return inference ? fallbackLabels[inference.fallback] : ''
})
const selectedEvidenceLabels = {
  unverified: '未验证', local_reference: '有本地部件原稿依据',
  prior_compensation: '共享先验补偿', unavailable: '不可用',
} as const
const selectedEvidenceLabel = computed(() => {
  const status = selectedGlyph.value?.inference?.evidence_status
  return status ? selectedEvidenceLabels[status] : ''
})
const selectedAppliedSummary = computed(() => {
  const inference = selectedGlyph.value?.inference
  if (!inference || inference.applied_components === undefined) return ''
  const eligible = inference.eligible_components ?? 0
  if (eligible) return `${inference.applied_components} / ${eligible} 个可调整部件`
  return inference.matched_components.length ? `${inference.applied_components} 个` : ''
})
const reviewChanges = ref(new Set<string>())
const reviewSaving = ref(false)
const reviewMessage = ref('')
const reviewError = ref('')
const reviewConflict = ref(false)
const reviewGlyphs = computed(() => report.value?.glyphs.filter(isReviewableGlyph) ?? [])
const hasReviewableGlyphs = computed(() => Boolean(revision.value && reviewGlyphs.value.length))
const canSaveReview = computed(() => hasReviewableGlyphs.value && reviewChanges.value.size > 0
  && project.value?.status !== 'processing' && !reviewSaving.value && !reviewConflict.value)
const reviewChangeLabel = computed(() => {
  const changed = reviewGlyphs.value.filter(glyph => reviewChanges.value.has(glyph.char))
  const restoreCount = changed.filter(glyph => glyph.status === 'excluded').length
  const excludeCount = changed.length - restoreCount
  return [excludeCount ? `待剔除 ${excludeCount} 个` : '', restoreCount ? `待恢复 ${restoreCount} 个` : ''].filter(Boolean).join('，')
})
const visibleGlyphFilters = computed(() => glyphFilters.filter(filter => {
  if (filter.id === 'excluded') return Boolean(report.value?.excluded_count)
  if (filter.id === 'changes') return hasReviewableGlyphs.value
  return true
}))
const GLYPHS_PER_PAGE = 36
const filteredGlyphs = computed(() => {
  const query = new Set(Array.from(glyphQuery.value).filter(character => character.trim()))
  return (report.value?.glyphs ?? []).filter(glyph => {
    if (query.size && !query.has(glyph.char)) return false
    if (glyphFilter.value === 'all') return true
    if (glyphFilter.value === 'changes') return reviewChanges.value.has(glyph.char)
    const group = glyph.status === 'excluded' ? 'excluded' : glyph.included ? glyph.source : 'missing'
    return group === glyphFilter.value
  })
})
const pageCount = computed(() => Math.max(1, Math.ceil(filteredGlyphs.value.length / GLYPHS_PER_PAGE)))
const visibleGlyphs = computed(() => filteredGlyphs.value.slice((glyphPage.value - 1) * GLYPHS_PER_PAGE, glyphPage.value * GLYPHS_PER_PAGE))

let font: FontFace | undefined
let activeLoad = 0
let fontLoadId = 0
let selectedTile: HTMLElement | null = null

function componentLabel({ component, role }: ComponentPosition) {
  return `${component}（${componentRoles[role] ?? role}）`
}

async function selectGlyph(char: string, event: MouseEvent) {
  selectedTile = event.currentTarget as HTMLElement
  selectedChar.value = char
  if (fontGlyphs.value.has(char) && fontState.value === 'ready') previewText.value = char
  await nextTick()
  glyphDetail.value?.focus({ preventScroll: true })
  glyphDetail.value?.scrollIntoView({ block: 'nearest' })
}

function closeGlyphDetail() {
  selectedChar.value = ''
  const focusTarget = selectedTile?.isConnected ? selectedTile : document.getElementById('glyph-heading')
  selectedTile = null
  focusTarget?.focus()
}

function glyphLabel(glyph: GenerationGlyph) {
  if (reviewChanges.value.has(glyph.char)) return willExcludeGlyph(glyph) ? '待剔除' : '待恢复'
  if (glyph.status === 'excluded') return '已剔除'
  if (!glyph.included) return '未生成'
  return glyph.source === 'original' ? '原笔迹' : '补字待核对'
}

function isReviewableGlyph(glyph: GenerationGlyph) {
  return glyph.source === 'inferred' && (glyph.included || glyph.status === 'excluded')
}

function willExcludeGlyph(glyph: GenerationGlyph) {
  return (glyph.status === 'excluded') !== reviewChanges.value.has(glyph.char)
}

function toggleGlyphReview(glyph: GenerationGlyph) {
  if (reviewChanges.value.has(glyph.char)) reviewChanges.value.delete(glyph.char)
  else reviewChanges.value.add(glyph.char)
  reviewMessage.value = ''
  reviewError.value = ''
}

function resetReview() {
  reviewChanges.value.clear()
  if (!reviewConflict.value) reviewError.value = ''
}

async function saveReview() {
  if (!canSaveReview.value || !project.value || !revision.value) return
  const load = activeLoad
  const excludedChars = reviewGlyphs.value.filter(willExcludeGlyph).map(glyph => glyph.char).join('')
  reviewMessage.value = ''
  reviewError.value = ''
  reviewSaving.value = true
  try {
    const { data } = await saveReviewedFont(projectId.value, revision.value, excludedChars)
    if (load !== activeLoad) return
    project.value = { ...project.value, generation: data, generated_chars: data.coverage_count }
    reviewChanges.value.clear()
    if (glyphFilter.value === 'changes' || (glyphFilter.value === 'excluded' && !data.excluded_count)) glyphFilter.value = 'all'
    setReportSamples(data)
    reviewMessage.value = `已保存修订字体，共剔除 ${data.excluded_count ?? 0} 个补字。`
    void loadPreviewFont()
  } catch (error) {
    if (load !== activeLoad) return
    reviewConflict.value = isAxiosError(error) && error.response?.status === 409
    reviewError.value = reviewConflict.value
      ? '字体版本已变化或正在生成。重新加载项目后可以继续核对。'
      : '无法保存修订字体，请稍后重试。'
  } finally {
    if (load === activeLoad) reviewSaving.value = false
  }
}

function previewGlyph(char: string) {
  previewText.value = char
  document.getElementById('font-preview-heading')?.scrollIntoView({ block: 'start' })
}

function clearFont() {
  if (font) document.fonts.delete(font)
  font = undefined
}

async function loadPreviewFont() {
  const load = activeLoad
  const fontLoad = ++fontLoadId
  clearFont()
  fontState.value = 'loading'
  try {
    const candidate = new FontFace(fontFamily, 'url(' + JSON.stringify(downloadUrl.value) + ') format("truetype")')
    const face = await candidate.load()
    if (load !== activeLoad || fontLoad !== fontLoadId) return
    document.fonts.add(face)
    font = face
    fontState.value = 'ready'
  } catch {
    if (load === activeLoad && fontLoad === fontLoadId) fontState.value = 'failed'
  }
}

async function loadSampleText(load: number) {
  try {
    const { data } = await getCharacters(projectId.value)
    if (load !== activeLoad) return
    sampleText.value = data.characters.slice(0, 30).map(item => item.char).join('')
  } catch {
    // The editable sample text and font remain available.
  }
}

function setReportSamples(generation: GenerationReport) {
  const included = generation.glyphs.filter(glyph => glyph.included)
  sampleText.value = included.filter(glyph => glyph.source === 'original').slice(0, 30).map(glyph => glyph.char).join('')
  inferredSampleText.value = included.filter(glyph => glyph.source === 'inferred').slice(0, 30).map(glyph => glyph.char).join('')
  return included
}

async function loadProject() {
  const load = ++activeLoad
  clearFont()
  loading.value = true
  loadError.value = ''
  project.value = null
  sampleText.value = ''
  inferredSampleText.value = ''
  previewText.value = defaultText
  fontState.value = 'idle'
  glyphFilter.value = 'all'
  glyphQuery.value = ''
  glyphPage.value = 1
  selectedChar.value = ''
  selectedTile = null
  reviewChanges.value.clear()
  reviewSaving.value = false
  reviewMessage.value = ''
  reviewError.value = ''
  reviewConflict.value = false
  try {
    const { data } = await getProject(projectId.value)
    if (load !== activeLoad) return
    project.value = data
    if (data.font_ready) {
      void loadPreviewFont()
      if (data.generation) {
        const included = setReportSamples(data.generation)
        const defaultCandidates = Array.from(defaultText).filter(char => included.some(glyph => glyph.char === char)).join('')
        if (previewText.value === defaultText) previewText.value = defaultCandidates.length >= 5 ? defaultText : sampleText.value || inferredSampleText.value || defaultText
      } else {
        void loadSampleText(load)
      }
    }
  } catch (error) {
    if (load !== activeLoad) return
    loadError.value = isAxiosError(error) && error.response?.status === 404
      ? '找不到该项目，请返回首页查看或新建项目。'
      : '无法连接项目服务，请稍后重试。'
  } finally {
    if (load === activeLoad) loading.value = false
  }
}

watch(projectId, loadProject, { immediate: true })
watch([glyphFilter, glyphQuery], () => { glyphPage.value = 1 })
watch(pageCount, count => { glyphPage.value = Math.min(glyphPage.value, count) })
onUnmounted(() => {
  activeLoad++
  clearFont()
})
</script>

<style scoped>
.download-page { color: var(--app-ink); }
.download-heading { display: flex; align-items: end; justify-content: space-between; gap: 20px; }
.download-heading p { margin-top: 8px; color: #596760; }
.download-back { flex-shrink: 0; }
.download-layout { display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(280px, 1fr); gap: 24px; align-items: start; }
.previous-output { grid-column: 1 / -1; padding: 10px 14px; color: var(--app-muted); font-size: 13px; }
.previous-output a { margin-left: 4px; }
.preview-surface, .export-surface, .download-state { padding: clamp(20px, 3vw, 30px); }
.preview-surface h2, .export-surface h2, .download-state h2 { margin: 0; font-size: 19px; font-weight: 700; line-height: 1.45; }
.download-state { display: grid; gap: 13px; min-height: 190px; align-content: center; justify-items: center; text-align: center; }
.download-state p { margin: 0; color: #596760; font-size: 14px; }
.download-state .button { margin-top: 4px; }
.state-icon { inline-size: 44px; block-size: 44px; border-radius: 10px; background: #e8f0e9; color: #17473c; font-size: 22px; }
.preview-heading { display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.preview-sizes { display: flex; gap: 3px; padding: 3px; background: #edf0e9; border-radius: 9px; }
.preview-sizes button, .preview-presets button {
  font: inherit;
  font-size: 12px;
  color: #485851;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  padding: 5px 8px;
  cursor: pointer;
}
.preview-sizes button:hover, .preview-presets button:hover { color: #17473c; background: #e8f0e9; }
.preview-sizes button[aria-pressed="true"] { color: #17473c; background: white; border-color: #e3e7df; font-weight: 700; }
.preview-specimen {
  display: grid;
  align-content: center;
  min-height: 254px;
  margin: 17px 0;
  padding: 22px;
  border: 1px solid #e3e7df;
  border-radius: 12px;
  background: #f8f8f2;
}
.specimen-text { margin: 0; color: #153d32; font-size: var(--preview-size); line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; font-family: 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif; }
.specimen-text .original, .specimen-text .inferred, .specimen-text .legacy, .glyph-tile .covered, .glyph-detail-mark.covered { font-family: var(--output-family), 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif; font-synthesis: none; }
.specimen-text .inferred { color: #875127; text-decoration: underline solid #b98253; text-decoration-thickness: 1px; text-underline-offset: .2em; }
.specimen-text .fallback { color: #69736b; text-decoration: underline dotted #78837a; text-decoration-thickness: 1px; text-underline-offset: .2em; }
.specimen-state { display: grid; gap: 12px; margin: 0; justify-items: center; text-align: center; color: #596760; font-size: 14px; }
.specimen-state p { margin: 0; }
.download-spinner { color: #317763; font-size: 23px; animation: spin 900ms linear infinite; }
.preview-label { display: block; margin-bottom: 6px; color: #485851; font-size: 13px; font-weight: 650; }
.preview-surface textarea {
  display: block;
  width: 100%;
  min-height: 66px;
  padding: 10px 12px;
  resize: vertical;
  color: #202a26;
  font: inherit;
  font-size: 14px;
  line-height: 1.5;
  background: white;
  border: 1px solid #dce3da;
  border-radius: 10px;
}
.preview-surface textarea:focus-visible { outline: 2px solid #317763; outline-offset: 2px; }
.preview-controls { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-top: 7px; color: #596760; font-size: 12px; }
.preview-presets { display: flex; flex-wrap: wrap; gap: 5px; }
.preview-presets button { border-color: #e3e7df; }
.preview-note { margin-top: 12px; font-size: 12px; color: #596760; line-height: 1.6; }
.preview-legend { display: flex; align-items: center; flex-wrap: wrap; gap: 5px 13px; margin-top: 12px; font-size: 12px; color: var(--app-muted); }
.legend-key { display: inline-flex; align-items: center; gap: 5px; }
.legend-key i { width: 16px; height: 2px; background: #17473c; }
.legend-key .legend-inferred { background: #ad7643; }
.legend-key .legend-missing { height: 0; background: none; border-bottom: 2px dotted #78837a; }
.file-summary { display: flex; align-items: center; gap: 12px; margin-top: 20px; padding-bottom: 17px; border-bottom: 1px solid #e3e7df; }
.file-symbol { display: grid; place-items: center; inline-size: 44px; block-size: 44px; flex: 0 0 auto; background: #e8f0e9; color: #17473c; font-size: 24px; border-radius: 10px; }
.file-name { display: grid; gap: 3px; overflow-wrap: anywhere; }
.file-name strong { font-size: 15px; }
.file-name span { color: #596760; font-size: 12px; }
.file-metrics { display: grid; gap: 10px; margin: 14px 0 18px; }
.file-metrics div { display: flex; justify-content: space-between; gap: 12px; font-size: 14px; }
.file-metrics dt { color: #596760; }
.file-metrics dd { margin: 0; font-weight: 650; }
.file-metrics .method-counts { display: grid; gap: 2px; text-align: end; }
.download-file { display: flex; justify-content: center; width: 100%; }
.review-note { margin: 0 0 13px; padding: 9px 11px; background: #faf1e6; color: #714621; border-radius: 8px; font-size: 12px; line-height: 1.55; }
.artifact-links { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-top: 10px; }
.artifact-links a { font-size: 12px; font-weight: 650; text-underline-offset: 3px; }
.install-help { margin-top: 22px; padding-top: 15px; border-top: 1px solid #e3e7df; }
.install-help h3 { margin: 0 0 13px; font-size: 14px; }
.install-help dl { display: grid; gap: 10px; margin: 0; }
.install-help dt { font-size: 13px; font-weight: 650; }
.install-help dd { margin: 0; font-size: 12px; color: #596760; line-height: 1.6; }
.model-evidence { grid-column: 1 / -1; padding: clamp(17px, 3vw, 24px); }
.model-evidence h2 { margin: 0; font-size: 18px; }
.evidence-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px 20px; margin: 14px 0; }
.evidence-metrics dt { color: var(--app-muted); font-size: 12px; }
.evidence-metrics dd { margin: 4px 0 0; color: var(--app-pine); font-size: 15px; font-weight: 650; }
.evidence-interval { display: block; margin-top: 3px; color: var(--app-muted); font-size: 12px; font-weight: 400; }
.evidence-note { margin-top: 7px; color: var(--app-muted); font-size: 12px; line-height: 1.6; }
.evidence-fingerprints { display: flex; flex-wrap: wrap; gap: 6px 20px; margin-top: 10px; color: var(--app-muted); font-size: 12px; }
.evidence-fingerprints code { color: var(--app-pine); overflow-wrap: anywhere; }
.glyph-inventory { grid-column: 1 / -1; padding: clamp(17px, 3vw, 24px); }
.inventory-heading { display: flex; align-items: end; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
.inventory-heading h2 { margin: 0; font-size: 18px; }
.inventory-heading p, .inventory-search span, .inventory-pagination, .inventory-empty { color: var(--app-muted); font-size: 12px; }
.inventory-heading p { margin-top: 3px; }
.inventory-search { display: grid; gap: 4px; }
.inventory-search input { width: min(38vw, 202px); min-width: 120px; padding: 5px 8px; border: 1px solid var(--app-border); border-radius: 7px; color: var(--app-ink); background: #fff; }
.review-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 13px; padding: 10px 12px; border: 1px solid #dbe6d9; border-radius: 8px; background: #f3f7ef; }
.review-action-copy { flex: 1 1 200px; display: grid; gap: 3px; color: var(--app-muted); font-size: 12px; }
.review-action-copy [role="status"] { color: var(--app-pine); font-weight: 700; }
.review-actions .button, .review-result .button { min-height: 34px; padding: 6px 10px; font-size: 13px; }
.review-result { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 9px; color: var(--app-pine); font-size: 13px; }
.review-error { color: #8a3f2e; }
.sample-suggestions { margin-top: 11px; padding: 9px 12px; color: var(--app-muted); border: 1px solid var(--app-border); border-radius: 8px; font-size: 13px; }
.sample-suggestions summary { color: var(--app-pine); font-weight: 700; cursor: pointer; }
.sample-suggestions p { margin-top: 7px; }
.sample-suggestions ul { display: flex; flex-wrap: wrap; gap: 6px; margin: 9px 0; padding: 0; list-style: none; }
.sample-suggestions li { display: flex; align-items: center; gap: 6px; padding: 4px 8px; border-radius: 6px; background: #f3f7ef; }
.sample-suggestions li strong { color: var(--app-pine); font-size: 18px; font-weight: 650; }
.sample-suggestions .button { min-height: 33px; padding: 5px 10px; font-size: 12px; }
.inventory-filters { display: flex; flex-wrap: wrap; gap: 5px; margin: 13px 0 11px; }
.inventory-filters button { min-height: 31px; padding: 4px 9px; border: 1px solid var(--app-border); border-radius: 7px; background: white; color: var(--app-muted); cursor: pointer; font-size: 12px; }
.inventory-filters button:hover, .inventory-filters button[aria-pressed='true'] { background: #eaf2e9; border-color: #c5d7cc; color: var(--app-pine); }
.inventory-filters button[aria-pressed='true'] { font-weight: 700; }
.glyph-detail { margin-bottom: 11px; padding: 12px; border: 1px solid #c5d7cc; border-radius: 9px; background: #f6f8f3; scroll-margin-block: 12px; }
.glyph-detail header { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.glyph-detail-mark { display: grid; place-items: center; inline-size: 52px; block-size: 52px; flex: none; border: 1px solid var(--app-border); border-radius: 8px; background: white; color: var(--app-pine); font-size: 29px; }
.glyph-detail-title { flex: 1; min-width: 110px; }
.glyph-detail h3 { font-size: 15px; }
.glyph-detail-title p { color: var(--app-muted); font-size: 12px; }
.glyph-detail-actions { display: flex; flex-wrap: wrap; gap: 5px; }
.glyph-detail-actions .button { min-height: 32px; padding: 5px 8px; font-size: 12px; }
.glyph-evidence { display: grid; gap: 5px; margin-top: 11px; padding-top: 9px; border-top: 1px solid var(--app-border); font-size: 13px; }
.glyph-evidence > div { display: flex; align-items: baseline; flex-wrap: wrap; column-gap: 12px; }
.glyph-evidence dt { min-width: 96px; color: var(--app-muted); }
.glyph-evidence ul { display: flex; flex-wrap: wrap; gap: 4px 15px; padding: 0; margin: 0; list-style: none; }
.glyph-reference-chars { color: var(--app-muted); }
.glyph-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(69px, 1fr)); gap: 6px; }
.glyph-card { display: grid; grid-template-rows: minmax(65px, 1fr) auto; border: 1px solid var(--app-border); border-radius: 8px; background: #f7f8f3; color: #17473c; }
.glyph-card.inferred { background: #faf3e9; color: #875127; }
.glyph-card.missing { color: var(--app-muted); }
.glyph-card.has-review-change { border-color: #a97b49; }
.glyph-card.is-selected { border-color: var(--app-accent); box-shadow: inset 0 0 0 1px var(--app-accent); }
.glyph-tile { display: grid; gap: 5px; justify-items: center; align-content: center; padding: 5px; border: 0; border-radius: 7px; background: transparent; color: inherit; font-size: 11px; cursor: pointer; }
.glyph-tile:hover { background: #eaf3ec; }
.glyph-tile strong { font-size: 26px; font-weight: 400; line-height: 1.2; }
.glyph-review { display: flex; align-items: center; justify-content: center; gap: 4px; min-height: 30px; padding: 3px; border-top: 1px solid #eadac9; font-size: 11px; cursor: pointer; }
.glyph-review input { inline-size: 14px; block-size: 14px; accent-color: #875127; }
.glyph-review:has(input:disabled) { cursor: default; }
.inventory-pagination, .inventory-pagination nav { display: flex; align-items: center; gap: 7px; }
.inventory-pagination { justify-content: space-between; margin-top: 10px; }
.inventory-pagination .button { min-height: 30px; padding: 4px 8px; font-size: 12px; }
.inventory-empty { margin: 9px 0; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .download-spinner { animation: none; } }
@media (max-width: 760px) {
  .download-layout { grid-template-columns: 1fr; gap: 16px; }
  .download-heading { align-items: start; flex-direction: column; gap: 12px; }
  .preview-specimen { min-height: 205px; padding: 15px; }
}
</style>
