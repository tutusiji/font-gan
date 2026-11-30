<template>
  <div class="stage-container training-page">
    <header class="stage-heading training-heading">
      <div>
        <h1>生成个人手写字体</h1>
        <p>保留已写字的原笔迹，尝试用你的笔画习惯生成未写过的汉字。</p>
      </div>
      <RouterLink v-if="project" :to="annotationsRoute" class="button button-secondary training-back">
        <el-icon><ArrowLeft /></el-icon>
        返回标注
      </RouterLink>
    </header>

    <div v-if="loading" class="surface training-loading" role="status">正在读取项目…</div>
    <section v-else-if="loadError" class="surface training-loading" role="alert">
      <h2>无法读取项目</h2>
      <p>{{ loadError }}</p>
      <button class="button button-primary" type="button" @click="loadProject">重新加载</button>
    </section>

    <div v-else-if="project" class="training-layout">
      <form class="surface training-settings" @submit.prevent="startGeneration">
        <h2>生成设置</h2>
        <p class="generation-intro">已保存的原笔迹会一同导出。补字使用样本拟合笔画与结构，生成后请核对。</p>
        <fieldset :disabled="busy" class="mode-group">
          <legend>生成范围</legend>
          <label v-for="item in modes" :key="item.value" class="mode-choice" :class="{ selected: mode === item.value }">
            <el-icon class="mode-icon"><component :is="item.icon" /></el-icon>
            <span class="mode-copy">
              <strong>{{ item.title }}</strong>
              <span>{{ item.description }}</span>
            </span>
            <input v-model="mode" type="radio" name="generation-mode" :value="item.value">
          </label>
        </fieldset>

        <div v-if="mode === 'custom'" class="custom-target">
          <label for="generation-target">要生成的汉字</label>
          <textarea id="generation-target" v-model="targetText" rows="3" :disabled="busy" placeholder="例如，春天的笔记"
            :aria-invalid="Boolean(targetError)" aria-describedby="target-hint"></textarea>
          <p id="target-hint" :class="{ 'target-error': targetError }">{{ targetError || `共 ${customCharacters.length} 个不同汉字，最多 512 个。自动去掉重复字与空白。` }}</p>
        </div>

        <div class="training-action">
          <button class="button button-primary generate-button" type="submit" :disabled="busy || !hasEnoughSamples || (mode === 'custom' && !validTarget)">
            <el-icon><VideoPlay /></el-icon>
            {{ busy ? '正在生成字体…' : project.font_ready ? '重新生成字体' : '生成字体' }}
          </button>
          <span v-if="!hasEnoughSamples">至少保存 {{ minTrainingCharacters }} 个不同的手写字才能开始。</span>
        </div>
      </form>

      <aside class="surface training-summary">
        <h2>项目概览</h2>
        <div class="summary-project">
          <el-icon><Folder /></el-icon>
          <span>{{ project.name }}</span>
        </div>
        <dl class="summary-metrics">
          <div>
            <dt>已保存字形</dt>
            <dd>{{ project.recognized_chars }} <span>个</span></dd>
          </div>
          <div>
            <dt>已上传照片</dt>
            <dd>{{ project.uploaded_images }} <span>张</span></dd>
          </div>
        </dl>
        <p v-if="hasEnoughSamples" class="sample-note">不同结构和笔画的样本有助于拟合。实际笔迹相似度需看生成结果。</p>
        <div v-if="busy" class="job-status job-in-progress" aria-live="polite">
          <div class="job-title">
            <el-icon class="training-spinner"><Loading /></el-icon>
            <h3>{{ submitting ? '正在启动任务' : '正在生成字体' }}</h3>
          </div>
          <el-progress :percentage="percentage" :show-text="true" color="#317763" />
          <p>{{ pollError || (submitting ? '正在提交生成设置。' : progressMessage) }}</p>
        </div>
        <div v-else-if="generationError || project.status === 'failed'" class="job-status job-error" role="alert">
          <div class="job-title">
            <el-icon><WarningFilled /></el-icon>
            <h3>生成失败</h3>
          </div>
          <p>{{ generationError || project.message || '请检查生成设置后重试。' }}</p>
        </div>
        <div v-else-if="project.font_ready" class="job-status job-complete" role="status">
          <div class="job-title">
            <el-icon><CircleCheckFilled /></el-icon>
            <h3>字体文件已就绪</h3>
          </div>
          <p v-if="project.generation">TTF 含 {{ project.generation.coverage_count }} 个字形。其中 {{ project.generation.traced_count }} 个保留原笔迹<span v-if="project.generation.review_count">，{{ project.generation.review_count }} 个补字待核对</span>。</p>
          <p v-else>可预览并下载 TTF 文件。</p>
        </div>
        <div v-else-if="!hasEnoughSamples" class="job-status job-idle">
          <div class="job-title">
            <el-icon><WarningFilled /></el-icon>
            <h3>还差 {{ minTrainingCharacters - project.recognized_chars }} 个字形</h3>
          </div>
          <p>返回标注页继续添加和保存样本。</p>
        </div>
        <RouterLink v-if="project.font_ready && !busy" :to="downloadRoute" class="button button-secondary result-link">
          查看字体并下载
          <el-icon><ArrowRight /></el-icon>
        </RouterLink>
      </aside>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, RouterLink } from 'vue-router'
import { isAxiosError } from 'axios'
import { ArrowLeft, ArrowRight, CircleCheckFilled, Collection, Document, EditPen, Folder, Loading, VideoPlay, WarningFilled } from '@element-plus/icons-vue'
import { generateFont, getProject, type Project } from '../api'

const route = useRoute()
const projectId = computed(() => String(route.params.id))
const annotationsRoute = computed(() => ({ name: 'Characters', params: { id: projectId.value }, query: { source: route.query.source } }))
const downloadRoute = computed(() => ({ name: 'Download', params: { id: projectId.value } }))
const modes = [
  { value: 'preview', title: '常用字预览', description: '先用一组常用字检查原笔迹与补字的效果。', icon: Document },
  { value: 'custom', title: '指定汉字', description: '输入你准备使用的汉字，按需补全。', icon: EditPen },
  { value: 'full', title: '扩展字集', description: '以 GB2312 的 6,763 个汉字为目标，实际覆盖见结果。', icon: Collection },
] as const

const project = ref<Project | null>(null)
const loading = ref(true)
const loadError = ref('')
const generationError = ref('')
const pollError = ref('')
const submitting = ref(false)
const mode = ref<'preview' | 'full' | 'custom'>('preview')
const targetText = ref('')
const minTrainingCharacters = 2
const hanziPattern = /^[\u3400-\u4DBF\u4E00-\u9FFF\u{20000}-\u{2A6DF}]$/u
const whitespacePattern = /^[\p{White_Space}\u001C-\u001F]$/u
const targetCharacters = computed(() => Array.from(targetText.value).filter(character => !whitespacePattern.test(character)))
const customCharacters = computed(() => [...new Set(targetCharacters.value.filter(character => hanziPattern.test(character)))])
const targetError = computed(() => {
  if (targetCharacters.value.some(character => !hanziPattern.test(character))) return '请输入汉字，去掉标点、字母和数字。'
  if (customCharacters.value.length > 512) return '最多输入 512 个不同汉字。'
  return ''
})
const validTarget = computed(() => Boolean(customCharacters.value.length) && !targetError.value)

const busy = computed(() => submitting.value || project.value?.status === 'processing')
const hasEnoughSamples = computed(() => (project.value?.recognized_chars ?? 0) >= minTrainingCharacters)
const percentage = computed(() => Math.max(0, Math.min(100, Math.round((project.value?.progress ?? 0) * 100))))
const progressMessage = computed(() => {
  const message = project.value?.message ?? ''
  if (message.startsWith('Preparing')) return '正在准备手写样本。'
  const training = /^Training (vqvae|ldm): (\d+)\/(\d+) \(loss: ([^)]+)\)/i.exec(message)
  if (training) {
    const phase = training[1].toLowerCase() === 'vqvae' ? 'VQ-VAE' : 'LDM'
    return `${phase} 训练第 ${training[2]} / ${training[3]} 轮，损失值 ${training[4]}。`
  }
  const generation = /^Generating: (\d+)\/(\d+)/.exec(message)
  if (generation) return `已生成 ${generation[1]} / ${generation[2]} 个字形。`
  if (message.startsWith('Building TTF')) return '正在写入 TTF 字体文件。'
  return message || '正在准备个人字体生成。'
})

let pollTimer: ReturnType<typeof setTimeout> | undefined
let activeLoad = 0

function errorDetail(error: unknown, fallback: string) {
  if (isAxiosError(error)) {
    if (error.response?.status === 404) return '找不到该项目，请返回首页查看或新建项目。'
    const detail = error.response?.data?.detail
    if (typeof detail === 'string') return detail
  }
  return fallback
}

function clearPoll() {
  clearTimeout(pollTimer)
  pollTimer = undefined
}

function schedulePoll(load: number) {
  clearPoll()
  pollTimer = setTimeout(async () => {
    if (load !== activeLoad) return
    try {
      const { data } = await getProject(projectId.value)
      if (load !== activeLoad) return
      project.value = data
      pollError.value = ''
    } catch (error) {
      if (load !== activeLoad) return
      if (isAxiosError(error) && error.response?.status === 404) {
        await loadProject()
        return
      }
      pollError.value = '暂时无法读取进度，将自动重试。'
    }
    if (project.value?.status === 'processing') schedulePoll(load)
  }, 2000)
}

async function loadProject() {
  const load = ++activeLoad
  clearPoll()
  loading.value = true
  submitting.value = false
  loadError.value = ''
  generationError.value = ''
  pollError.value = ''
  mode.value = 'preview'
  targetText.value = ''
  project.value = null
  try {
    const { data } = await getProject(projectId.value)
    if (load !== activeLoad) return
    project.value = data
    if (data.status === 'processing') schedulePoll(load)
  } catch (error) {
    if (load === activeLoad) loadError.value = errorDetail(error, '无法连接项目服务，请稍后重试。')
  } finally {
    if (load === activeLoad) loading.value = false
  }
}

async function startGeneration() {
  if (!project.value || busy.value || !hasEnoughSamples.value || (mode.value === 'custom' && !validTarget.value)) return
  const load = activeLoad
  submitting.value = true
  generationError.value = ''
  try {
    const target = mode.value === 'custom' ? customCharacters.value.join('') : undefined
    await generateFont(projectId.value, mode.value === 'full' ? 'full' : 'preview', target)
    if (load !== activeLoad) return
    project.value = { ...project.value, status: 'processing', progress: 0, message: '' }
    schedulePoll(load)
  } catch (error) {
    if (load !== activeLoad) return
    if (isAxiosError(error) && error.response?.status === 409) {
      await loadProject()
      return
    }
    generationError.value = errorDetail(error, '无法启动生成任务，请稍后重试。')
  } finally {
    if (load === activeLoad) submitting.value = false
  }
}

watch(projectId, loadProject, { immediate: true })
onUnmounted(() => {
  activeLoad++
  clearPoll()
})
</script>

<style scoped>
.training-page { color: var(--app-ink); }
.training-heading { display: flex; align-items: end; justify-content: space-between; gap: 20px; }
.training-heading p { margin-top: 8px; color: #596760; }
.training-back { flex-shrink: 0; }
.training-layout { display: grid; grid-template-columns: minmax(0, 1.8fr) minmax(280px, 1fr); gap: 24px; align-items: start; }
.training-settings, .training-summary, .training-loading { padding: clamp(20px, 3vw, 30px); }
.training-settings h2, .training-summary h2, .training-loading h2 { margin: 0; font-size: 19px; line-height: 1.45; font-weight: 700; }
.generation-intro, .sample-note { margin-top: 8px; color: var(--app-muted); font-size: 13px; line-height: 1.6; }
.sample-note { margin-top: 13px; }
.training-loading { display: grid; justify-items: start; gap: 14px; }
.training-loading p { margin: 0; }
.mode-group { min-width: 0; margin-top: 24px; border: 0; display: grid; gap: 10px; }
.mode-group legend { margin-bottom: 10px; font-size: 13px; font-weight: 650; color: #485851; }
.mode-choice {
  display: flex;
  align-items: center;
  gap: 14px;
  min-height: 73px;
  padding: 12px 15px;
  border: 1px solid #e3e7df;
  border-radius: 12px;
  cursor: pointer;
}
.mode-choice:hover, .mode-choice.selected { border-color: #317763; }
.mode-choice.selected { background: #f1f6f1; }
.mode-choice:focus-within { outline: 2px solid #317763; outline-offset: 2px; }
.mode-group:disabled .mode-choice { cursor: default; }
.mode-icon { background: #e8f0e9; color: #17473c; font-size: 20px; inline-size: 40px; block-size: 40px; border-radius: 9px; flex: 0 0 auto; }
.mode-copy { flex: 1; display: grid; gap: 3px; }
.mode-copy strong { font-size: 15px; }
.mode-copy span { font-size: 13px; line-height: 1.5; color: #596760; }
.mode-choice input { inline-size: 16px; block-size: 16px; accent-color: #17473c; flex: 0 0 auto; }
.custom-target { display: grid; gap: 6px; margin-top: 18px; }
.custom-target label { font-size: 13px; font-weight: 650; }
.custom-target textarea { width: 100%; padding: 9px 10px; resize: vertical; color: var(--app-ink); background: #fff; border: 1px solid var(--app-border); border-radius: 8px; }
.custom-target textarea[aria-invalid='true'] { border-color: #a34e37; }
.custom-target p { color: var(--app-muted); font-size: 12px; }
.custom-target p.target-error { color: #8a3f2e; }
.training-action { display: flex; align-items: center; gap: 12px 16px; flex-wrap: wrap; margin-top: 22px; }
.training-action > span { font-size: 13px; color: #596760; }
.summary-project { display: flex; align-items: center; gap: 8px; margin-top: 17px; color: #485851; font-size: 14px; overflow-wrap: anywhere; }
.summary-project .el-icon { color: #317763; flex-shrink: 0; }
.summary-metrics { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 20px 0 0; }
.summary-metrics div { padding: 11px 13px; background: #f5f5ef; border-radius: 10px; }
.summary-metrics dt { font-size: 12px; color: #596760; }
.summary-metrics dd { margin-top: 4px; font-size: 24px; font-weight: 700; font-variant-numeric: tabular-nums; }
.summary-metrics dd span { font-size: 12px; font-weight: 400; color: #596760; }
.job-status { display: grid; gap: 9px; padding: 14px; margin-top: 18px; border-radius: 10px; font-size: 13px; line-height: 1.55; overflow-wrap: anywhere; }
.job-status h3 { margin: 0; font-size: 14px; }
.job-status p { margin: 0; }
.job-title { display: flex; align-items: center; gap: 7px; }
.job-in-progress, .job-complete { background: #eef6ee; color: #17473c; }
.job-error { background: #fdf0eb; color: #8a3f2e; }
.job-idle { background: #faf2e6; color: #694817; }
.result-link { display: flex; justify-content: center; margin-top: 14px; }
.training-spinner { animation: spin 900ms linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .training-spinner { animation: none; } }
@media (max-width: 760px) {
  .training-layout { grid-template-columns: 1fr; gap: 16px; }
  .training-heading { align-items: start; flex-direction: column; gap: 12px; }
}
</style>
