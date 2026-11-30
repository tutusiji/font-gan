<template>
  <div class="landing">
    <section class="hero" aria-labelledby="hero-title">
      <div class="hero-content">
        <h1 id="hero-title">把手写字做成<br><em>自己的字体</em></h1>
        <p class="hero-description">上传手写照片，保留已写字的笔迹，并尝试生成未写过的汉字。核对后下载可安装的 TTF。</p>

        <form id="create-project" class="create-project" :aria-busy="creating" @submit.prevent="handleCreate">
          <label for="project-name">项目名称</label>
          <div class="form-row">
            <input
              id="project-name"
              v-model="projectName"
              type="text"
              maxlength="100"
              placeholder="例如，我的手写字体"
              :disabled="creating"
              :aria-invalid="Boolean(error)"
              :aria-describedby="error ? 'create-error' : undefined"
              @input="error = ''"
            >
            <button type="submit" class="button button-primary" :disabled="creating">
              {{ creating ? '正在创建…' : '创建项目' }} <span v-if="!creating" aria-hidden="true">→</span>
            </button>
          </div>
          <p v-if="error" id="create-error" class="create-error" role="alert">{{ error }}</p>
        </form>
        <router-link v-if="recentProject" class="recent-project" :to="recentProject.url">
          <span class="recent-title">继续上次的项目「{{ recentProject.name }}」</span><span aria-hidden="true">↗</span>
        </router-link>
      </div>

      <div class="hero-output">
        <CaseFontPreview v-bind="annotatedCaseFont" compact />
        <router-link class="hero-output-link" :to="{ name: 'CaseDetail', params: { caseId: 'unseen-glyphs' } }">
          试写文字并查看导出记录 <span aria-hidden="true">→</span>
        </router-link>
      </div>
    </section>

    <section id="how-it-works" class="guide" aria-labelledby="guide-title">
      <h2 id="guide-title">制作流程</h2>
      <ol class="guide-grid">
        <li v-for="(step, index) in guide" :key="step.title" class="surface guide-step">
          <span class="guide-number" aria-hidden="true">{{ index + 1 }}</span>
          <div><h3>{{ step.title }}</h3><p>{{ step.description }}</p></div>
        </li>
      </ol>
    </section>

    <section id="cases" class="case-library" aria-labelledby="case-library-title">
      <div class="case-library-heading">
        <h2 id="case-library-title">实测案例</h2>
        <p>查看每个样本的识别过程、逐字记录和字体生成结果。</p>
      </div>
      <div class="case-grid">
        <router-link
          v-for="item in cases"
          :key="item.id"
          class="surface case-link"
          :to="{ name: 'CaseDetail', params: { caseId: item.id } }"
          :aria-label="`查看${item.title}的完整数据`"
        >
          <div class="case-art" :class="`case-art--${item.id}`" aria-hidden="true">
            <div v-if="item.id === 'composition-grid'" class="case-art-grid">
              <span v-for="(glyph, index) in ['手', '写', '文', '字', '一', '格', '一', '字']" :key="index">{{ glyph }}</span>
            </div>
            <div v-else-if="item.id === 'freehand-ocr'" class="case-art-sheet">
              <div><span>下</span><span>笔</span><span>成</span><span>字</span></div>
              <div><span>行</span><span>间</span><span>见</span><span>形</span></div>
            </div>
            <div v-else class="case-art-glyph">
              <span>永</span><i>→</i><span>永</span>
            </div>
          </div>
          <div class="case-card-content">
            <span class="case-category">{{ item.category }}</span>
            <h3>{{ item.title }}</h3>
            <p>{{ item.description }}</p>
            <dl class="case-metrics">
              <div v-for="metric in item.metrics.slice(0, 2)" :key="metric.label">
                <dt>{{ metric.label }}</dt><dd>{{ metric.value }}</dd>
              </div>
            </dl>
            <span class="case-card-action">查看完整数据 <span aria-hidden="true">→</span></span>
          </div>
        </router-link>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { createProject, getProject } from '../api'
import CaseFontPreview from '../components/CaseFontPreview.vue'
import { annotatedCaseFont } from '../data/case-font'
import { cases } from '../data/cases'

const router = useRouter()
const projectName = ref('')
const creating = ref(false)
const error = ref('')
const recentProject = ref<{ name: string; url: string }>()
const recentKey = 'font-gen:recent-project'

const guide = [
  { title: '上传照片', description: '可上传多张。字迹清晰、拍摄端正的横排方格纸更容易识别。' },
  { title: '核对字形', description: '检查识别出的文字，修正错字或调整裁剪框。' },
  { title: '预览与下载', description: '查看原笔迹和补字，核对生成结果后下载 TTF。' },
]

onMounted(async () => {
  try {
    const id = localStorage.getItem(recentKey)
    if (!id) return
    const { data } = await getProject(id)
    const stage = data.font_ready ? 'download' : data.status === 'processing' ? 'preview' : data.uploaded_images ? 'characters' : 'upload'
    recentProject.value = { name: data.name, url: `/project/${data.id}/${stage}` }
  } catch {
    // Creating a project remains available when browser storage or an older project is unavailable.
  }
})

async function handleCreate() {
  if (creating.value) return
  const name = projectName.value.trim()
  if (!name) {
    error.value = '请输入项目名称。'
    return
  }

  creating.value = true
  error.value = ''
  try {
    const { data } = await createProject(name)
    try {
      localStorage.setItem(recentKey, data.id)
    } catch {
      // Access to this project does not depend on restoring it from the home page.
    }
    await router.push({ name: 'Upload', params: { id: data.id } })
  } catch {
    error.value = '项目创建失败，请检查本地服务后重试。'
  } finally {
    creating.value = false
  }
}
</script>

<style scoped>
.landing { width: min(calc(100% - 80px), 1160px); margin-inline: auto; padding-block: 54px 54px; }
.hero { display: grid; grid-template-columns: 1fr 1.1fr; align-items: center; gap: clamp(35px, 7vw, 110px); }
.hero-content { min-width: 0; }
.hero h1 { margin: 0; color: var(--app-ink); font-size: clamp(38px, 4.45vw, 64px); font-weight: 800; line-height: 1.25; letter-spacing: -.07em; }
.hero h1 em { color: var(--app-pine); font-style: normal; }
.hero-description { max-width: 360px; margin: 20px 0 28px; color: var(--app-muted); font-size: 16px; line-height: 1.85; }
.create-project { max-width: 440px; scroll-margin-top: 24px; }
.create-project label { display: block; margin-bottom: 8px; color: var(--app-ink); font-weight: 700; }
.form-row { display: grid; grid-template-columns: minmax(100px, 1fr) auto; gap: 9px; }
.form-row input { min-width: 0; min-height: 48px; padding: 10px 13px; color: var(--app-ink); background: #fff; border: 1px solid #cfd8cf; border-radius: 9px; }
.form-row input::placeholder { color: #667168; }
.form-row input[aria-invalid='true'] { border-color: #a74438; }
.form-row button { min-height: 48px; padding-inline: 18px; white-space: nowrap; }
.create-error { margin: 7px 0 0; font-size: 13px; color: #a3372e; }
.recent-project { display: inline-flex; align-items: center; gap: 5px; max-width: 100%; margin-top: 12px; font-size: 13px; text-decoration: none; }
.recent-project:hover { text-decoration: underline; }
.recent-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.hero-output { min-width: 0; }
.hero-output-link { display: flex; align-items: center; gap: 7px; width: fit-content; margin-top: 12px; margin-left: auto; font-weight: 700; font-size: 13px; text-underline-offset: 4px; text-decoration: none; }
.hero-output-link:hover { text-decoration: underline; }

.guide { margin-top: 52px; padding-top: 24px; border-top: 1px solid #dce4da; }
.guide h2 { margin: 0 0 17px; font-size: 20px; }
.guide-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin: 0; padding: 0; }
.guide-step { display: flex; gap: 13px; padding: 16px; list-style: none; }
.guide-number { display: grid; place-items: center; flex: 0 0 31px; height: 31px; border-radius: 8px; background: #eaf1e9; color: var(--app-pine); font-size: 13px; font-weight: 700; }
.guide-step h3 { margin: 1px 0 4px; color: var(--app-ink); font-size: 15px; }
.guide-step p { margin: 0; color: var(--app-muted); font-size: 13px; line-height: 1.65; }

.case-library { margin-top: 52px; padding-top: 27px; border-top: 1px solid #dce4da; scroll-margin-top: 20px; }
.case-library-heading { margin-bottom: 19px; }
.case-library-heading h2 { margin: 0 0 5px; font-size: clamp(22px, 2.5vw, 29px); line-height: 1.3; }
.case-library-heading p { margin: 0; color: var(--app-muted); }
.case-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; }
.case-link { min-width: 0; display: flex; flex-direction: column; overflow: hidden; color: var(--app-ink); text-decoration: none; transition: border-color .16s ease, box-shadow .16s ease; }
.case-link:hover { border-color: #8faea0; box-shadow: 0 10px 22px rgb(38 70 52 / 9%); }
.case-art { display: grid; place-items: center; min-height: 132px; overflow: hidden; padding: 18px; background: #e9eee4; }
.case-art--freehand-ocr { background: #edece1; }
.case-art--unseen-glyphs { background: #e7eee9; }
.case-art-grid, .case-art-sheet, .case-art-glyph { font-family: KaiTi, 'Kaiti SC', STKaiti, 'Noto Serif CJK SC', serif; color: #254c39; }
.case-art-grid { display: grid; grid-template-columns: repeat(4, 1fr); transform: rotate(-5deg); background: #fffaf0; padding: 7px; box-shadow: 0 8px 16px #304c3620; }
.case-art-grid span { display: grid; place-items: center; min-width: 39px; min-height: 39px; margin: 0 -1px -1px 0; border: 1px solid #c9a392; font-size: 24px; line-height: 1; }
.case-art-sheet { padding: 7px 10px; transform: rotate(-5deg); background: #fffcf3; box-shadow: 0 8px 16px #304c3620; }
.case-art-sheet div { display: flex; align-items: center; gap: 7px; padding-block: 4px; border-bottom: 1px solid #d2d3bc; }
.case-art-sheet span { display: inline-grid; justify-content: center; min-width: 26px; border: 1px solid #8cae99; font-size: 21px; line-height: 1.23; }
.case-art-glyph { display: flex; align-items: center; gap: 14px; }
.case-art-glyph span { display: grid; place-items: center; width: 62px; height: 64px; border: 1px solid #d5e2d5; border-radius: 7px; background: #fffefa; font-size: 40px; line-height: 1; box-shadow: 0 6px 14px #304c3617; }
.case-art-glyph span:last-child { transform: scaleX(.84); font-weight: 700; }
.case-art-glyph i { font: normal 18px/1 Inter, system-ui, sans-serif; }
.case-card-content { display: flex; flex: 1; flex-direction: column; align-items: stretch; padding: 18px; }
.case-category { margin-bottom: 5px; color: var(--app-pine); font-weight: 700; font-size: 12px; }
.case-card-content h3 { margin: 0 0 7px; font-size: 18px; line-height: 1.4; }
.case-card-content p { flex: 1; margin: 0 0 16px; color: var(--app-muted); font-size: 13px; line-height: 1.65; }
.case-metrics { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 14px; margin: 0; padding: 12px 0; border-top: 1px solid var(--app-border); }
.case-metrics dt { color: var(--app-muted); font-size: 12px; }
.case-metrics dd { margin: 1px 0 0; color: var(--app-pine); font-size: 19px; font-weight: 750; }
.case-card-action { display: flex; align-items: center; justify-content: space-between; margin-top: 3px; color: var(--app-pine); font-weight: 700; }
.case-card-action span { font-size: 20px; font-weight: 500; }

@media (min-width: 1350px) { .landing { padding-top: 66px; } }
@media (max-width: 820px) {
  .landing { width: calc(100% - 40px); padding-block: 35px 41px; }
  .hero { gap: 26px; }
  .guide { margin-top: 36px; }
  .case-library { margin-top: 36px; }
}
@media (max-width: 655px) {
  .hero { grid-template-columns: 1fr; align-items: start; gap: 24px; }
  .hero h1 { font-size: clamp(36px, 10.3vw, 54px); }
  .hero-description { margin: 12px 0 19px; font-size: 14px; }
  .create-project { max-width: none; }
  .guide-grid { grid-template-columns: 1fr; gap: 9px; }
  .case-grid { grid-template-columns: 1fr; }
  .case-art { min-height: 116px; }
}
@media (prefers-reduced-motion: reduce) { .case-link { transition: none; } }
</style>
