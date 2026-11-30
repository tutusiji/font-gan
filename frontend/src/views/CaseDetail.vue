<template>
  <div class="stage-container case-page">
    <nav class="case-breadcrumbs" aria-label="案例导航">
      <RouterLink :to="{ name: 'Home', hash: '#cases' }">
        <span aria-hidden="true">←</span> 返回案例列表
      </RouterLink>
    </nav>

    <div v-if="state === 'loading'" class="surface case-state" role="status">
      <span class="case-spinner" aria-hidden="true"></span>
      正在加载案例数据…
    </div>
    <div v-else-if="state === 'missing'" class="surface case-state">
      <h1>找不到该案例</h1>
      <RouterLink class="button" :to="{ name: 'Home', hash: '#cases' }">浏览其他案例</RouterLink>
    </div>
    <div v-else-if="state === 'failed'" class="surface case-state" role="alert">
      <h1>案例数据加载失败</h1>
      <button class="button" type="button" @click="loadCase(caseId)">重新加载</button>
    </div>

    <article v-else-if="detail" aria-labelledby="case-title">
      <header class="case-intro">
        <div class="case-heading">
          <p class="case-category">{{ detail.category }}</p>
          <h1 id="case-title">{{ detail.title }}</h1>
          <p class="case-description">{{ detail.description }}</p>
        </div>
        <button class="button case-download" type="button" @click="downloadCase">
          <el-icon aria-hidden="true"><Download /></el-icon>
          下载完整数据 <span class="file-extension">JSON</span>
        </button>
      </header>

      <div v-if="detail.id === 'unseen-glyphs'" class="case-font-outputs">
        <div v-if="componentSpecimen" id="component-transfer" class="case-font-output">
          <CaseFontPreview v-bind="componentCaseFont" />
          <p class="case-font-source">同一测试书写者的 64 个留出字。用 128 个参考字提取偏旁信息，生成后实际导出 TTF。</p>
          <p class="case-font-source case-output-links">
            独立测试中 {{ componentSpecimen.applied }} / {{ componentSpecimen.total }} 个补字采用偏旁迁移。
            <a href="/__case_assets/learned-v4-baseline.ttf" download>下载同一人 V3 对照</a>
            <a href="/__case_assets/learned-v4-comparison.png" target="_blank" rel="noopener">逐字对照图 ↗</a>
            <a href="/__case_assets/learned-v4-summary.json" download>下载完整评测</a>
          </p>
        </div>
        <div v-if="learnedSpecimen" class="case-font-output">
          <CaseFontPreview v-bind="learnedSpecimen.font" />
          <p class="case-font-source">共享模型用 {{ learnedSpecimen.trainingWriters }} 位书写者的独立数据训练。这张稿纸的书写者未参与训练，16 个字均从个人参考中留出。</p>
          <p class="case-font-source case-output-links">
            补字平均墨迹 IoU 为 {{ learnedSpecimen.overlap }}，同图几何拟合为 {{ learnedSpecimen.baseline }}。
            <a :href="learnedSpecimen.reportUrl" download>下载学习版逐字评测</a>
            <a v-if="learnedSpecimen.hasTestSummary" href="/__case_assets/learned-v3-test-summary.json" download>下载独立书写者评测</a>
          </p>
        </div>
        <div v-if="showLocalAssets" class="case-font-output">
          <CaseFontPreview v-bind="unseenCaseFont" />
          <p class="case-font-source">49 个不同原稿字用于拟合。这里的 16 个字全部留出，页面排版使用生成后的 TTF。</p>
          <p class="case-font-source case-output-links">
            <a href="/__case_assets/unseen-comparison.png" target="_blank" rel="noopener">逐字对照图 ↗</a>
            <a href="/__case_assets/unseen-report.json" download="unseen-report.json">下载逐字评测 JSON</a>
          </p>
        </div>
        <div class="case-font-output">
          <CaseFontPreview v-bind="annotatedCaseFont" heading="从原稿描摹的 TTF" />
          <p class="case-font-source">样张使用人工核对的 65 个已写字导出。</p>
        </div>
      </div>

      <dl v-if="detail.metrics.length" class="case-metrics" aria-label="关键结果">
        <div v-for="metric in detail.metrics" :key="metric.label" class="surface case-metric">
          <dt>{{ metric.label }}</dt>
          <dd class="metric-value">{{ metric.value }}</dd>
          <dd v-if="metric.detail" class="metric-note">{{ metric.detail }}</dd>
        </div>
      </dl>

      <div class="case-layout">
        <section v-if="activeSection" class="surface case-data" aria-labelledby="case-data-title">
          <div class="section-heading">
            <h2 id="case-data-title">实验数据</h2>
          </div>
          <div class="case-tabs" role="tablist" aria-label="数据表" @keydown="onTabKeydown">
            <button
              v-for="section in detail.sections"
              :id="sectionId('tab', section.id)"
              :key="section.id"
              type="button"
              role="tab"
              :tabindex="activeSection.id === section.id ? 0 : -1"
              :aria-controls="sectionId('panel', section.id)"
              :aria-selected="activeSection.id === section.id"
              @click="selectSection(section.id)"
            >{{ section.title }}</button>
          </div>

          <div
            v-for="section in detail.sections"
            :id="sectionId('panel', section.id)"
            :key="section.id"
            v-show="activeSection.id === section.id"
            class="table-panel"
            role="tabpanel"
            tabindex="0"
            :aria-labelledby="sectionId('tab', section.id)"
          >
            <template v-if="activeSection.id === section.id">
              <p v-if="section.description" class="table-description">{{ section.description }}</p>
              <div class="table-toolbar">
                <label v-if="section.rows.length > 12" class="table-search">
                  <el-icon aria-hidden="true"><Search /></el-icon>
                  <input v-model="query" type="search" placeholder="搜索表中数据" aria-label="搜索表中数据">
                </label>
                <p class="table-count" role="status">{{ countText }}</p>
              </div>

              <div v-if="visibleRows.length" class="table-viewport" tabindex="0" role="region" :aria-label="`${section.title}数据表`">
                <table class="data-table">
                  <thead>
                    <tr>
                      <th v-for="column in section.columns" :key="column.key" scope="col" :class="column.kind">{{ column.label }}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(row, index) in visibleRows" :key="pageStart + index">
                      <td v-for="column in section.columns" :key="column.key" :class="column.kind">
                        <span v-if="column.kind === 'status' && row[column.key] != null && row[column.key] !== ''" class="status-cell" :class="statusClass(row[column.key])">
                          {{ row[column.key] }}
                        </span>
                        <template v-else>{{ displayValue(row[column.key]) }}</template>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-else class="no-rows">
                <p>{{ query.trim() ? '没有找到匹配的数据' : '该表暂无数据' }}</p>
                <button v-if="query.trim()" class="button" type="button" @click="query = ''">清除搜索</button>
              </div>

              <nav v-if="pageCount > 1" class="table-pagination" aria-label="数据表分页">
                <button class="button" type="button" :disabled="page === 1" @click="page--">上一页</button>
                <span>第 {{ page }} / {{ pageCount }} 页</span>
                <button class="button" type="button" :disabled="page === pageCount" @click="page++">下一页</button>
              </nav>
            </template>
          </div>
        </section>

        <aside v-if="detail.sources.length || detail.notes.length" class="case-context" aria-label="案例说明">
          <section v-if="detail.sources.length" class="surface context-card" aria-labelledby="case-sources-title">
            <h2 id="case-sources-title">数据来源</h2>
            <ul class="case-sources">
              <li v-for="source in detail.sources" :key="source.url">
                <a :href="source.url" target="_blank" rel="noopener noreferrer">
                  {{ source.title }} <span aria-hidden="true">↗</span><span class="sr-only">（新标签页）</span>
                </a>
                <p v-if="source.description">{{ source.description }}</p>
              </li>
            </ul>
          </section>
          <section v-if="detail.notes.length" class="surface context-card case-notes" aria-labelledby="case-notes-title">
            <h2 id="case-notes-title">实验说明</h2>
            <p v-for="(note, index) in detail.notes" :key="index">{{ note }}</p>
          </section>
        </aside>
      </div>
    </article>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, shallowRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Download, Search } from '@element-plus/icons-vue'
import CaseFontPreview from '../components/CaseFontPreview.vue'
import { annotatedCaseFont, componentCaseFont, learnedPhotoCaseFont, learnedV3PhotoCaseFont, unseenCaseFont } from '../data/case-font'
import { loadCaseDetail } from '../data/cases'

type Detail = NonNullable<Awaited<ReturnType<typeof loadCaseDetail>>>

const PAGE_SIZE = 24
const decimalFormat = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 4, useGrouping: false })
const route = useRoute()
const showLocalAssets = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
const componentSpecimen = shallowRef<{ applied: number; total: number }>()
const learnedSpecimen = shallowRef<{
  font: typeof learnedPhotoCaseFont
  trainingWriters: number
  overlap: string
  baseline: string
  reportUrl: string
  hasTestSummary: boolean
}>()
const caseId = computed(() => typeof route.params.caseId === 'string' ? route.params.caseId : '')
const detail = shallowRef<Detail>()
const state = ref<'loading' | 'ready' | 'missing' | 'failed'>('loading')
const activeSectionId = ref('')
const query = ref('')
const page = ref(1)
let requestId = 0

const activeSection = computed(() => detail.value?.sections.find(section => section.id === activeSectionId.value))
const filteredRows = computed(() => {
  const rows = activeSection.value?.rows ?? []
  const needle = query.value.trim().toLocaleLowerCase()
  return needle ? rows.filter(row => Object.values(row).some(value =>
    String(value ?? '').toLocaleLowerCase().includes(needle) ||
    (typeof value === 'number' && decimalFormat.format(value).includes(needle)),
  )) : rows
})
const pageCount = computed(() => Math.max(1, Math.ceil(filteredRows.value.length / PAGE_SIZE)))
const pageStart = computed(() => (page.value - 1) * PAGE_SIZE)
const visibleRows = computed(() => filteredRows.value.slice(pageStart.value, pageStart.value + PAGE_SIZE))
const countText = computed(() => {
  const total = activeSection.value?.rows.length ?? 0
  return query.value.trim() ? `匹配 ${filteredRows.value.length} / ${total} 条` : `共 ${total} 条数据`
})

watch(caseId, loadCase, { immediate: true })
watch(query, () => { page.value = 1 })

async function loadCase(id: string) {
  const request = ++requestId
  state.value = 'loading'
  detail.value = undefined
  learnedSpecimen.value = undefined
  componentSpecimen.value = undefined
  activeSectionId.value = ''
  query.value = ''
  page.value = 1
  try {
    const data = await loadCaseDetail(id)
    if (request !== requestId) return
    if (!data) {
      state.value = 'missing'
      return
    }
    detail.value = data
    selectSection(data.sections[0]?.id ?? '')
    state.value = 'ready'
    if (showLocalAssets && id === 'unseen-glyphs') {
      const [specimen, components] = await Promise.all([loadLearnedSpecimen(), loadComponentSpecimen()])
      if (request === requestId) {
        learnedSpecimen.value = specimen
        componentSpecimen.value = components
      }
    }
  } catch {
    if (request === requestId) state.value = 'failed'
  }
}

async function loadComponentSpecimen() {
  try {
    const response = await fetch('/__case_assets/learned-v4-summary.json')
    if (!response.ok || !response.headers.get('content-type')?.startsWith('application/json')) return
    const report = await response.json()
    if (Number.isInteger(report.applied_targets) && Number.isInteger(report.writer_target_pairs)) {
      return { applied: report.applied_targets, total: report.writer_target_pairs }
    }
  } catch {
    // Research reports may be absent on a new checkout.
  }
}

async function loadLearnedSpecimen() {
  const versions = [
    { font: learnedV3PhotoCaseFont, reportUrl: '/__case_assets/learned-v3-photo-report.json' },
    { font: learnedPhotoCaseFont, reportUrl: '/__case_assets/learned-photo-report.json' },
  ]
  for (const version of versions) {
    try {
      const response = await fetch(version.reportUrl)
      if (!response.ok || !response.headers.get('content-type')?.startsWith('application/json')) continue
      const report = await response.json()
      const rendered = report.font_exports['unseen.ttf']
      const writers = report.split_audit.cohorts.train
      if (rendered.rendered !== report.held_out.length || !Array.isArray(writers)) continue
      const summary = version.font === learnedV3PhotoCaseFont
        ? await fetch('/__case_assets/learned-v3-test-summary.json', { method: 'HEAD' }).catch(() => undefined)
        : undefined
      return {
        ...version,
        font: { ...version.font, coveredCharacters: rendered.cmap_chars.filter((char: string) => char !== ' ').join('') },
        trainingWriters: writers.length,
        overlap: report.methods.personal_style.mean_iou.toFixed(3),
        baseline: report.methods.analytical_style.mean_iou.toFixed(3),
        hasTestSummary: summary?.ok === true && summary.headers.get('content-type')?.startsWith('application/json') === true,
      }
    } catch {
      // Research artifacts are optional outside the local evaluation workspace.
    }
  }
}

function sectionId(part: 'tab' | 'panel', id: string) {
  return `case-${part}-${id}`
}

function selectSection(id: string) {
  if (activeSectionId.value === id) return
  activeSectionId.value = id
  query.value = ''
  page.value = 1
}

async function onTabKeydown(event: KeyboardEvent) {
  const sections = detail.value?.sections ?? []
  const index = sections.findIndex(section => section.id === activeSectionId.value)
  if (index < 0) return

  const targetByKey: Record<string, number> = {
    ArrowLeft: (index - 1 + sections.length) % sections.length,
    ArrowRight: (index + 1) % sections.length,
    Home: 0,
    End: sections.length - 1,
  }
  const target = sections[targetByKey[event.key]]
  if (!target) return
  event.preventDefault()
  selectSection(target.id)
  await nextTick()
  document.getElementById(sectionId('tab', target.id))?.focus()
}

function displayValue(value: string | number | null | undefined) {
  if (typeof value === 'number') return decimalFormat.format(value)
  return value == null || value === '' ? '—' : value
}

function statusClass(value: string | number | null) {
  if (value === '正确') return 'status-correct'
  if (value === '错误' || value === '漏识别' || value === '未定位') return 'status-attention'
  return undefined
}

function downloadCase() {
  if (!detail.value) return
  const blob = new Blob([JSON.stringify(detail.value, null, 2) + '\n'], { type: 'application/json' })
  const href = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = href
  link.download = `${detail.value.id}.json`
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(href), 1000)
}
</script>

<style scoped>
.case-page { padding-block-start: 31px; }
.case-font-output { margin-bottom: 18px; }
.case-font-source { margin: 7px 2px 0; color: var(--app-muted); font-size: 13px; }
.case-output-links { display: flex; flex-wrap: wrap; gap: 12px; }
.case-output-links a { color: var(--app-pine); text-underline-offset: 3px; }

.case-breadcrumbs { margin-bottom: 18px; }
.case-breadcrumbs a {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--app-pine);
  font-size: 13px;
  font-weight: 650;
  text-decoration: none;
}
.case-breadcrumbs a:hover { text-decoration: underline; }

.case-intro {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 22px;
  margin-bottom: 22px;
  padding: clamp(21px, 3.1vw, 38px);
  border: 1px solid #d6e2d8;
  border-radius: 19px;
  background: #eaf1e7;
}
.case-heading { min-width: 0; }
.case-category { color: var(--app-accent); font-size: 13px; font-weight: 700; }
.case-intro h1 {
  margin: 6px 0 10px;
  color: var(--app-pine);
  font-size: clamp(26px, 4vw, 42px);
  font-weight: 780;
  line-height: 1.22;
  letter-spacing: -.035em;
}
.case-description { max-width: 690px; color: #41574b; line-height: 1.7; }
.case-download { flex-shrink: 0; gap: 6px; }
.file-extension { margin-left: 3px; color: var(--app-muted); font-size: 10px; }

.case-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 170px), 1fr));
  gap: 12px;
  margin-bottom: 21px;
}
.case-metric { min-width: 0; padding: 16px 17px; }
.case-metric dt { color: var(--app-muted); font-size: 13px; }
.metric-value {
  margin: 4px 0 1px;
  color: var(--app-pine);
  font-size: clamp(20px, 3vw, 29px);
  font-variant-numeric: tabular-nums;
  font-weight: 750;
  letter-spacing: -.025em;
}
.metric-note { color: var(--app-muted); font-size: 12px; line-height: 1.45; }

.case-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(220px, 264px); align-items: start; gap: 16px; }
.case-data { min-width: 0; overflow: hidden; }
.section-heading { padding: 17px 19px 10px; }
.section-heading h2, .context-card h2 { font-size: 17px; font-weight: 740; }
.case-tabs { display: flex; gap: 4px; overflow-x: auto; padding: 2px 14px 0; border-bottom: 1px solid var(--app-border); scrollbar-width: thin; }
.case-tabs button {
  flex: 0 0 auto;
  padding: 9px 10px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--app-muted);
  font-weight: 650;
  cursor: pointer;
}
.case-tabs button:hover { color: var(--app-pine); background: #f4f7f1; }
.case-tabs button[aria-selected='true'] { border-color: var(--app-accent); color: var(--app-pine); }
.case-tabs button:focus-visible { outline-offset: -2px; }
.table-panel { padding: 15px 18px 18px; }
.table-panel:focus-visible, .table-viewport:focus-visible { outline-offset: -2px; }
.table-description { color: var(--app-muted); font-size: 13px; line-height: 1.65; }
.table-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 12px; min-height: 35px; margin: 8px 0 9px; }
.table-search { display: flex; align-items: center; gap: 5px; flex: 1 1 150px; max-width: 230px; padding: 4px 8px; border: 1px solid var(--app-border); border-radius: 8px; color: var(--app-muted); }
.table-search:focus-within { border-color: var(--app-focus); }
.table-search input { width: 100%; min-width: 0; padding: 4px 2px; border: 0; background: transparent; color: var(--app-ink); outline: none; }
.table-search input::placeholder { color: var(--app-muted); }
.table-count { margin-left: auto; color: var(--app-muted); font-size: 12px; }
.table-viewport { max-width: 100%; overflow: auto; border: 1px solid var(--app-border); border-radius: 9px; }
.data-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.data-table th, .data-table td { min-width: 60px; padding: 9px 10px; border-bottom: 1px solid var(--app-border); text-align: left; vertical-align: middle; }
.data-table th { background: #f1f5ee; color: #405448; font-size: 12px; font-weight: 700; white-space: nowrap; }
.data-table td { overflow-wrap: anywhere; }
.data-table tbody tr:last-child td { border-bottom: 0; }
.data-table tbody tr:hover { background: #f7f9f5; }
.data-table .number { text-align: right; font-variant-numeric: tabular-nums; }
.data-table .glyph { text-align: center; }
.data-table td.glyph { color: var(--app-pine); font-size: 16px; font-weight: 650; }
.status-cell { display: inline-block; border-radius: 5px; padding: 2px 5px; background: #eef2eb; color: #41564a; font-size: 11px; }
.status-correct { background: #e6f1e8; color: #1f573d; }
.status-attention { background: #f8eee3; color: #814523; }
.table-pagination { display: flex; justify-content: flex-end; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 12px; color: var(--app-muted); font-size: 12px; }
.table-pagination .button { min-height: 31px; padding: 3px 9px; }
.no-rows { display: grid; place-items: center; gap: 9px; min-height: 92px; color: var(--app-muted); }

.case-context { display: grid; gap: 13px; }
.context-card { min-width: 0; padding: 16px 17px; }
.case-sources { display: grid; gap: 10px; margin: 10px 0 0; padding: 0; list-style: none; }
.case-sources a { color: var(--app-pine); font-weight: 650; overflow-wrap: anywhere; text-underline-offset: 3px; }
.case-sources p, .case-notes p { color: var(--app-muted); font-size: 12px; line-height: 1.65; }
.case-sources p { margin-top: 4px; }
.case-notes p { margin-top: 8px; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

.case-state { display: grid; place-items: center; gap: 12px; padding: 36px 20px; color: var(--app-muted); text-align: center; }
.case-state h1 { color: var(--app-ink); font-size: 23px; }
.case-spinner { display: block; width: 21px; height: 21px; border: 2px solid var(--app-border); border-top-color: var(--app-accent); border-radius: 50%; animation: spin 850ms linear infinite; }
@keyframes spin { to { transform: rotate(1turn); } }

@media (max-width: 860px) {
  .case-layout { grid-template-columns: minmax(0, 1fr); }
  .case-context { grid-template-columns: repeat(auto-fit, minmax(min(100%, 240px), 1fr)); }
}
@media (max-width: 540px) {
  .case-page { padding-block-start: 21px; }
  .case-intro { display: grid; justify-items: start; gap: 14px; margin-bottom: 14px; }
  .case-metrics { grid-template-columns: repeat(auto-fit, minmax(min(100%, 123px), 1fr)); gap: 8px; }
  .case-metric { padding: 12px; }
  .table-panel { padding: 12px; }
  .case-tabs { padding-inline: 9px; }
}
@media (prefers-reduced-motion: reduce) { .case-spinner { animation: none; } }
</style>
