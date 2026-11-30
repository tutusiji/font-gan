<template>
  <section class="surface case-font" :class="{ 'compact-preview': compact }" :aria-labelledby="headingId">
    <header class="preview-heading">
      <h2 :id="headingId">{{ heading }}</h2>
      <a v-if="state === 'ready' && source" class="button preview-download" :href="source" :download="filename">
        <el-icon aria-hidden="true"><Download /></el-icon> 下载 TTF
      </a>
    </header>

    <div class="preview-columns">
      <figure class="specimen generated-specimen" :aria-busy="state === 'loading'">
        <figcaption>
          <span>案例字体</span>
          <span v-if="state === 'ready' && filename" class="specimen-detail" :title="filename">{{ filename }}</span>
        </figcaption>
        <div v-if="state === 'loading'" class="specimen-state" role="status">正在加载实际字体文件…</div>
        <div v-else-if="state === 'error'" class="specimen-state" role="alert">
          <p>{{ source ? '无法加载案例字体。' : '当前案例没有可加载的字体文件。' }}</p>
          <button v-if="source" type="button" class="button" @click="loadFont(source)">重试加载</button>
        </div>
        <p v-else-if="!text.trim()" class="specimen-state">输入文字后即可预览。</p>
        <p v-else class="specimen-text" :style="familyStyle">
          <template v-for="(run, index) in textRuns" :key="index"><span :class="run.kind">{{ run.text }}</span></template>
        </p>
      </figure>

      <figure v-if="!compact" class="specimen reference-specimen">
        <figcaption><span>系统字体</span><span class="specimen-detail">对照</span></figcaption>
        <p v-if="text.trim()" class="specimen-text">{{ text }}</p>
        <p v-else class="specimen-state">输入文字后即可预览。</p>
      </figure>
    </div>

    <div v-if="!compact" class="preview-editor">
      <div class="editor-heading">
        <label :for="inputId">试写文字</label>
        <button class="reset-text" type="button" :disabled="text === sampleText" @click="text = sampleText">恢复示例</button>
      </div>
      <textarea :id="inputId" v-model="text" rows="2" maxlength="180" :aria-describedby="coverageId"
        placeholder="输入要对照的文字"></textarea>
    </div>
    <p :id="coverageId" class="coverage-note" role="status">
      <template v-if="state === 'ready' && coverage.total">
        <strong>已覆盖 {{ coverage.covered }} / {{ coverage.total }} 字</strong>
        <span v-if="compact && coverage.covered === coverage.total">字库共 {{ supportedChars.size }} 个汉字</span>
        <span v-if="coverage.covered < coverage.total">灰色点线字使用系统字体。空白不计入。</span>
        <span v-else-if="!compact">空白不计入。</span>
      </template>
      <template v-else-if="state === 'ready'">输入非空白字符可查看覆盖范围。</template>
      <template v-else-if="!compact">字体加载后可核对覆盖范围。</template>
    </p>
  </section>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, useId, watch } from 'vue'
import { Download } from '@element-plus/icons-vue'

const props = withDefaults(defineProps<{
  source: string
  filename?: string
  coveredCharacters: string
  sampleText: string
  compact?: boolean
  heading?: string
}>(), { filename: 'case-output.ttf', heading: '实际导出的字体' })

const componentId = useId()
const headingId = `${componentId}-heading`
const inputId = `${componentId}-text`
const coverageId = `${componentId}-coverage`
const family = `CaseHandwriting-${componentId.replace(/[^a-zA-Z0-9_-]/g, '-')}`
const familyStyle = { '--case-family': `"${family}"` }
const text = ref(props.sampleText)
const state = ref<'loading' | 'ready' | 'error'>('loading')
const supportedChars = computed(() => new Set(props.coveredCharacters))

type RunKind = 'covered' | 'uncovered' | 'whitespace'

const textRuns = computed(() => {
  const runs: { kind: RunKind; text: string }[] = []
  for (const character of text.value) {
    const kind = character.trim() === '' ? 'whitespace' : supportedChars.value.has(character) ? 'covered' : 'uncovered'
    const last = runs[runs.length - 1]
    if (last?.kind === kind) last.text += character
    else runs.push({ kind, text: character })
  }
  return runs
})

const coverage = computed(() => {
  const characters = Array.from(text.value).filter(character => character.trim() !== '')
  return { total: characters.length, covered: characters.filter(character => supportedChars.value.has(character)).length }
})

let activeLoad = 0
let font: FontFace | undefined

function clearFont() {
  if (font) document.fonts.delete(font)
  font = undefined
}

async function loadFont(source: string) {
  const revision = ++activeLoad
  clearFont()
  state.value = source ? 'loading' : 'error'
  if (!source) return

  try {
    const candidate = new FontFace(family, `url(${JSON.stringify(source)}) format("truetype")`)
    const loaded = await candidate.load()
    if (revision !== activeLoad) return
    document.fonts.add(loaded)
    font = loaded
    state.value = 'ready'
  } catch {
    if (revision === activeLoad) state.value = 'error'
  }
}

watch(() => props.source, loadFont, { immediate: true })
watch(() => props.sampleText, sample => { text.value = sample })

onUnmounted(() => {
  activeLoad++
  clearFont()
})
</script>

<style scoped>
.case-font { padding: clamp(14px, 2.2vw, 23px); }
.preview-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 9px 14px; margin-bottom: 12px; }
.preview-heading h2 { color: var(--app-ink); font-size: 19px; font-weight: 750; }
.preview-download { min-height: 34px; padding: 5px 10px; gap: 6px; font-size: 12px; }
.preview-columns { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.specimen { min-width: 0; min-height: 125px; padding: 11px 13px; border: 1px solid var(--app-border); border-radius: 11px; }
.generated-specimen { background: #f0f5ed; border-color: #dbe7da; }
.reference-specimen { background: #f8f8f4; }
.specimen figcaption { display: flex; justify-content: space-between; gap: 8px; color: var(--app-pine); font-size: 12px; font-weight: 700; }
.specimen-detail { min-width: 0; overflow: hidden; color: var(--app-muted); font-size: 11px; font-weight: 500; text-overflow: ellipsis; white-space: nowrap; }
.specimen-text {
  margin: 10px 0 0;
  color: var(--app-ink);
  font-family: 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif;
  font-size: clamp(22px, 3vw, 36px);
  font-weight: 400;
  line-height: 1.53;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.specimen-text .covered { font-family: var(--case-family), 'Microsoft YaHei', 'PingFang SC', 'Noto Sans CJK SC', sans-serif; font-synthesis: none; }
.specimen-text .uncovered { color: #666e65; text-decoration: underline dotted #7b857b; text-decoration-thickness: 1px; text-underline-offset: .18em; }
.specimen-state { display: grid; justify-items: start; gap: 6px; margin: 12px 0 0; color: var(--app-muted); font-size: 13px; }
.specimen-state .button { min-height: 32px; padding: 4px 8px; font-size: 12px; }
.preview-editor { display: grid; gap: 5px; margin-top: 11px; }
.editor-heading { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.editor-heading label { color: var(--app-ink); font-size: 13px; font-weight: 650; }
.reset-text { padding: 3px 0; border: 0; background: transparent; color: var(--app-pine); font-size: 12px; text-decoration: underline; text-underline-offset: 2px; cursor: pointer; }
.reset-text:disabled { color: var(--app-muted); text-decoration: none; cursor: default; }
.preview-editor textarea { width: 100%; min-height: 56px; padding: 7px 9px; resize: vertical; border: 1px solid var(--app-border); border-radius: 8px; background: #fff; color: var(--app-ink); font-size: 13px; }
.preview-editor textarea::placeholder { color: var(--app-muted); }
.coverage-note { display: flex; flex-wrap: wrap; gap: 2px 7px; margin-top: 6px; color: var(--app-muted); font-size: 12px; }
.coverage-note strong { color: var(--app-pine); }

.compact-preview { padding: clamp(15px, 2.5vw, 24px); background: #eef3ea; border-color: #d5e2d7; }
.compact-preview .preview-columns { grid-template-columns: minmax(0, 1fr); }
.compact-preview .generated-specimen { min-height: 150px; padding: 12px 16px 17px; background: #fffdf6; border-color: #e5e4d6; }
.compact-preview .specimen-text { font-size: clamp(22px, 3.6vw, 48px); line-height: 1.42; }
.compact-preview .coverage-note { margin-top: 9px; }

@media (max-width: 620px) {
  .preview-columns { grid-template-columns: minmax(0, 1fr); gap: 7px; }
  .specimen { min-height: 89px; }
}
</style>
