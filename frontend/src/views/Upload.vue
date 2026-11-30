<template>
  <div class="stage-container upload-page">
    <header class="stage-heading upload-heading">
      <h1>上传手写照片</h1>
      <p>添加一张或多张手写照片，接下来为字形添加标注。</p>
    </header>

    <div class="upload-layout">
      <div class="upload-main">
        <section class="surface upload-card" aria-labelledby="upload-title" :aria-busy="uploading">
          <div class="upload-card-heading">
            <h2 id="upload-title">添加照片</h2>
            <span v-if="uploading">正在上传</span>
          </div>

          <input
            ref="fileInput"
            type="file"
            accept="image/*"
            multiple
            hidden
            :disabled="uploading"
            @change="handleFileSelection"
          >
          <div
            class="drop-area"
            :class="{ 'drop-area--active': dragging }"
            @dragenter.prevent="handleDragOver"
            @dragover.prevent="handleDragOver"
            @dragleave="handleDragLeave"
            @drop.prevent="handleDrop"
          >
            <span class="drop-icon" aria-hidden="true"><Upload /></span>
            <strong>{{ dragging ? '松开以添加照片' : '拖放照片到这里' }}</strong>
            <p>推荐 JPG 或 PNG，可一次选择多张。</p>
            <button class="upload-button upload-button--choose" type="button" :disabled="uploading" @click="fileInput?.click()">
              选择照片
            </button>
          </div>

          <section v-if="fileList.length" class="queue" aria-labelledby="queue-title">
            <div class="queue-heading">
              <h3 id="queue-title">待上传照片</h3>
              <span>{{ fileList.length }} 张</span>
            </div>
            <ul class="photo-list">
              <li v-for="photo in fileList" :key="photo.file.name" class="photo-item">
                <span class="photo-preview" aria-hidden="true">
                  <img v-if="photo.url" :src="photo.url" alt="" @error="clearThumbnail(photo)">
                  <Picture v-else />
                </span>
                <span class="photo-info">
                  <strong :title="photo.file.name">{{ photo.file.name }}</strong>
                  <small>{{ formatSize(photo.file.size) }}</small>
                </span>
                <button
                  class="photo-control"
                  type="button"
                  title="移除照片"
                  :aria-label="`移除 ${photo.file.name}`"
                  :disabled="uploading"
                  @click="removeFile(photo)"
                >
                  <Close aria-hidden="true" />
                </button>
              </li>
            </ul>
          </section>

          <p v-if="selectionNotice" class="upload-notice" role="status">{{ selectionNotice }}</p>
          <p v-if="uploadError" class="upload-error" role="alert">{{ uploadError }}</p>
          <div class="upload-actions">
            <button
              v-if="project?.uploaded_images"
              class="upload-button upload-button--existing"
              type="button"
              :disabled="uploading"
              @click="openAnnotations()"
            >
              返回文字标注
            </button>
            <button
              class="upload-button upload-button--primary"
              type="button"
              :disabled="!project || !fileList.length || uploading"
              @click="handleUpload"
            >
              {{ uploading ? '正在上传…' : '上传并开始标注' }}
              <ArrowRight v-if="!uploading" aria-hidden="true" />
            </button>
          </div>
        </section>

        <section v-if="project?.uploaded_filenames?.length" class="surface upload-card existing-photos" aria-labelledby="existing-title">
          <div class="upload-card-heading">
            <h2 id="existing-title">已上传照片</h2>
            <span>{{ project.uploaded_filenames.length }} 张</span>
          </div>
          <ul class="photo-list">
            <li v-for="filename in project.uploaded_filenames" :key="filename">
              <button class="existing-photo" type="button" :disabled="uploading" @click="openAnnotations(filename)">
                <Picture aria-hidden="true" />
                <span :title="filename">{{ filename }}</span>
                <ArrowRight aria-hidden="true" />
              </button>
            </li>
          </ul>
        </section>
      </div>

      <aside class="surface photo-guide" aria-labelledby="photo-guide-title">
        <h2 id="photo-guide-title">如何拍出好样本</h2>
        <div class="guide-illustration" aria-hidden="true">
          <div class="guide-paper">
            <span>手</span><span>写</span><span>字</span>
            <span>一</span><span>二</span><span>三</span>
          </div>
        </div>
        <ul class="guide-list">
          <li>
            <CircleCheck aria-hidden="true" />
            <div><h3>拍清楚字迹</h3><p>从纸面正上方拍摄，保持光线均匀，避开阴影。</p></div>
          </li>
          <li>
            <CircleCheck aria-hidden="true" />
            <div><h3>保留完整格线</h3><p>格纸尽量一字一格，四边完整入镜。普通白纸也可以上传。</p></div>
          </li>
          <li>
            <CircleCheck aria-hidden="true" />
            <div><h3>尽量使用同一人的笔迹</h3><p>同一项目可补充多张照片，保持字体风格一致。</p></div>
          </li>
        </ul>
      </aside>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ArrowRight, CircleCheck, Close, Picture, Upload } from '@element-plus/icons-vue'
import { isAxiosError } from 'axios'
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getProject, uploadImages, type Project } from '../api'

interface SelectedPhoto {
  file: File
  url: string
}

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string

const project = ref<Project | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)
const fileList = ref<SelectedPhoto[]>([])
const uploading = ref(false)
const dragging = ref(false)
const selectionNotice = ref('')
const uploadError = ref('')

onMounted(async () => {
  try {
    const { data } = await getProject(projectId)
    project.value = data
  } catch (error) {
    uploadError.value = isAxiosError(error) && error.response?.status === 404
      ? '找不到这个项目，请返回首页重新创建。'
      : '暂时无法读取项目，请刷新页面重试。'
  }
})

function addFiles(files: FileList | File[]) {
  const names = new Set(fileList.value.map(photo => photo.file.name))
  let unsupported = 0
  let duplicates = 0
  for (const file of files) {
    if (!file.type.startsWith('image/') && !/\.(jpe?g|png|bmp|tiff?|webp|avif|heic)$/i.test(file.name)) {
      unsupported++
      continue
    }
    if (names.has(file.name)) {
      duplicates++
      continue
    }
    names.add(file.name)
    fileList.value.push({ file, url: URL.createObjectURL(file) })
  }

  const notices = []
  if (unsupported) notices.push(`已跳过 ${unsupported} 个非图片文件。`)
  if (duplicates) notices.push(`已跳过 ${duplicates} 张同名照片。`)
  selectionNotice.value = notices.join('')
  if (project.value) uploadError.value = ''
}

function handleFileSelection(event: Event) {
  const input = event.target as HTMLInputElement
  if (input.files) addFiles(input.files)
  input.value = ''
}

function handleDragOver(event: DragEvent) {
  if (!event.dataTransfer?.types.includes('Files')) return
  event.dataTransfer.dropEffect = uploading.value ? 'none' : 'copy'
  dragging.value = !uploading.value
}

function handleDragLeave(event: DragEvent) {
  if (event.relatedTarget instanceof Node && (event.currentTarget as HTMLElement).contains(event.relatedTarget)) return
  dragging.value = false
}

function handleDrop(event: DragEvent) {
  dragging.value = false
  if (uploading.value || !event.dataTransfer?.files.length) return
  addFiles(event.dataTransfer.files)
}

function clearThumbnail(photo: SelectedPhoto) {
  if (photo.url) URL.revokeObjectURL(photo.url)
  photo.url = ''
}

function removeFile(photo: SelectedPhoto) {
  clearThumbnail(photo)
  fileList.value = fileList.value.filter(item => item !== photo)
  selectionNotice.value = ''
}

function clearFiles() {
  fileList.value.forEach(clearThumbnail)
  fileList.value = []
}

onBeforeUnmount(clearFiles)

function formatSize(size: number) {
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`
  return size >= 1024 ? `${Math.round(size / 1024)} KB` : `${size} B`
}

function openAnnotations(filename?: string) {
  return router.push({
    name: 'Characters',
    params: { id: projectId },
    query: { source: filename ?? route.query.source },
  })
}

async function handleUpload() {
  if (uploading.value || !fileList.value.length || !project.value) return

  uploading.value = true
  uploadError.value = ''
  selectionNotice.value = ''
  try {
    const { data } = await uploadImages(projectId, fileList.value.map(photo => photo.file), true)
    clearFiles()
    await openAnnotations(data[0]?.filename)
  } catch (error) {
    const detail = isAxiosError(error) ? error.response?.data?.detail : undefined
    uploadError.value = typeof detail === 'string' && detail ? detail : '上传失败，请检查图片和网络后重试。'
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped>
.upload-page {
  color: #202a26;
}

.upload-heading {
  margin-bottom: 28px;
}

.upload-heading h1 {
  margin: 0;
  font-size: clamp(27px, 4vw, 37px);
  font-weight: 680;
  letter-spacing: -0.035em;
  line-height: 1.23;
}

.upload-heading p {
  margin: 9px 0 0;
  color: #5d6a63;
  font-size: 15px;
  line-height: 1.65;
}

.upload-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(270px, 0.46fr);
  align-items: start;
  gap: 22px;
}

.upload-main {
  display: grid;
  gap: 16px;
  min-width: 0;
}

.upload-card,
.photo-guide {
  min-width: 0;
  padding: 24px;
  border: 1px solid #e3e7df;
  border-radius: 16px;
  background: #fff;
}

.upload-card-heading,
.queue-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.upload-card-heading span,
.queue-heading span {
  flex-shrink: 0;
  color: #627169;
  font-size: 13px;
}

.upload-card h2,
.photo-guide h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 650;
  line-height: 1.45;
}

.drop-area {
  display: grid;
  justify-items: center;
  min-height: 242px;
  align-content: center;
  padding: 28px 16px;
  border: 1px dashed #aac2b4;
  border-radius: 12px;
  background: #f7faf6;
  text-align: center;
  transition: background 160ms ease, border-color 160ms ease;
}

.drop-area--active {
  border-color: #317763;
  background: #eaf4ee;
}

.drop-icon {
  display: grid;
  width: 46px;
  height: 46px;
  margin-bottom: 13px;
  place-items: center;
  border-radius: 12px;
  background: #e7f1e9;
  color: #256452;
}

.drop-icon svg {
  width: 24px;
  height: 24px;
}

.drop-area strong {
  font-size: 17px;
  font-weight: 650;
}

.drop-area p {
  margin: 6px 0 15px;
  color: #627169;
  font-size: 13px;
}

.upload-button {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  gap: 8px;
  min-height: 40px;
  padding: 0 15px;
  border: 1px solid transparent;
  border-radius: 8px;
  font: inherit;
  font-size: 14px;
  font-weight: 620;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease;
}

.upload-button--choose {
  border-color: #cfe0d5;
  background: #fff;
  color: #17473c;
}

.upload-button--choose:hover:not(:disabled),
.upload-button--existing:hover:not(:disabled) {
  border-color: #a8c4b2;
  background: #eef5ee;
}

.upload-button--existing {
  border-color: #e0e6dd;
  background: #fff;
  color: #375146;
}

.upload-button--primary {
  min-height: 43px;
  padding: 0 17px;
  background: #17473c;
  color: #fff;
}

.upload-button--primary:hover:not(:disabled) {
  background: #286451;
}

.upload-button--primary:disabled {
  background: #e3ece4;
  color: #57685d;
  cursor: default;
}

.upload-button svg,
.existing-photo svg {
  flex-shrink: 0;
  width: 16px;
  height: 16px;
}

.queue {
  margin-top: 24px;
}

.queue-heading {
  margin-bottom: 9px;
}

.queue-heading h3,
.guide-list h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 650;
  line-height: 1.55;
}

.photo-list,
.guide-list {
  padding: 0;
  margin: 0;
  list-style: none;
}

.photo-list {
  display: grid;
  gap: 6px;
}

.photo-item,
.existing-photo {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
  padding: 7px 9px;
  border: 1px solid #e8ece6;
  border-radius: 9px;
}

.photo-preview {
  display: grid;
  width: 42px;
  height: 42px;
  flex: 0 0 42px;
  overflow: hidden;
  place-items: center;
  border-radius: 6px;
  background: #eff4ed;
  color: #527163;
}

.photo-preview img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.photo-preview svg {
  width: 19px;
  height: 19px;
}

.photo-info {
  display: grid;
  min-width: 0;
  flex: 1;
  gap: 3px;
}

.photo-info strong,
.existing-photo span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  font-weight: 570;
}

.photo-info small {
  color: #627169;
  font-size: 12px;
}

.photo-control {
  display: grid;
  width: 33px;
  height: 33px;
  flex-shrink: 0;
  place-items: center;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: #526359;
  cursor: pointer;
}

.photo-control svg {
  width: 16px;
  height: 16px;
}

.photo-control:hover:not(:disabled),
.existing-photo:hover:not(:disabled) {
  background: #eef4ef;
}

.photo-control:disabled,
.upload-button:disabled,
.existing-photo:disabled {
  cursor: default;
}

.upload-button:focus-visible,
.photo-control:focus-visible,
.existing-photo:focus-visible {
  outline: 2px solid #317763;
  outline-offset: 3px;
}

.upload-notice,
.upload-error {
  margin: 14px 0 0;
  font-size: 13px;
  line-height: 1.55;
}

.upload-notice {
  color: #536459;
}

.upload-error {
  padding: 10px 12px;
  border-radius: 8px;
  background: #fcf0e9;
  color: #92432d;
}

.upload-actions {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 20px;
}

.existing-photo {
  justify-content: space-between;
  width: 100%;
  min-height: 40px;
  padding: 7px 12px;
  background: #fff;
  color: #36564a;
  text-align: left;
  cursor: pointer;
}

.existing-photo span {
  flex: 1;
}

.guide-illustration {
  display: grid;
  min-height: 132px;
  margin: 15px 0 19px;
  place-items: center;
  overflow: hidden;
  border-radius: 10px;
  background: #eef4eb;
}

.guide-paper {
  display: grid;
  grid-template-columns: repeat(3, 35px);
  padding: 7px 8px;
  transform: rotate(-5deg);
  border: 1px solid #d7e2d3;
  border-radius: 4px;
  background: #fffef7;
  box-shadow: 0 5px 11px #263d2820;
}

.guide-paper span {
  display: grid;
  height: 35px;
  place-items: center;
  border: 1px solid #d6decd;
  border-right: 0;
  color: #375249;
  font-family: KaiTi, STKaiti, serif;
  font-size: 21px;
  line-height: 1;
}

.guide-paper span:nth-child(n+4) {
  border-top: 0;
}

.guide-paper span:nth-child(3n) {
  border-right: 1px solid #d6decd;
}

.guide-list {
  display: grid;
  gap: 15px;
}

.guide-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}

.guide-list svg {
  flex: 0 0 16px;
  width: 16px;
  height: 16px;
  margin-top: 3px;
  color: #317763;
}

.guide-list p {
  margin: 3px 0 0;
  color: #5d6a63;
  font-size: 13px;
  line-height: 1.65;
}

@media (max-width: 760px) {
  .upload-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 16px;
  }

  .upload-heading {
    margin-bottom: 20px;
  }

  .upload-card,
  .photo-guide {
    padding: 17px;
  }
}

@media (max-width: 440px) {
  .upload-actions .upload-button--primary {
    flex: 1;
  }
}
</style>
