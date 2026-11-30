<template>
  <div class="page">
    <a class="skip-link" href="#annotation-workspace">跳到标注区域</a>
    <header class="editor-header">
      <div class="editor-title">
        <RouterLink to="/" class="brand editor-brand" aria-label="笔迹工坊首页">
          <span class="brand-mark" aria-hidden="true">字</span>
          <span class="brand-wordmark">笔迹工坊</span>
        </RouterLink>
        <span class="header-divider" aria-hidden="true"></span>
        <div class="project-heading">
          <h1>文字标注</h1>
          <p v-if="project" :title="project.name">{{ project.name }}</p>
        </div>
      </div>

      <div class="header-actions">
        <span v-if="imageReady" class="save-status" :class="{ dirty: hasUnsavedChanges }" role="status">
          <el-icon><CircleCheck /></el-icon>
          {{ saving ? '保存中' : hasUnsavedChanges ? '有未保存的修改' : '已保存' }}
        </span>
        <el-button :loading="saving" :disabled="editingDisabled || !imageReady" @click="saveCurrentAnnotations()">
          保存标注
        </el-button>
        <el-button type="primary" :disabled="editingDisabled || !imageReady" @click="confirmAndNext">
          保存并继续
          <el-icon class="el-icon--right"><ArrowRight /></el-icon>
        </el-button>
      </div>
    </header>

    <main id="annotation-workspace" class="editor-workspace" :class="{ 'panel-collapsed': panelCollapsed }" tabindex="-1">
      <section class="document" aria-label="照片标注区域">
        <div class="document-toolbar">
          <div class="photo-tools">
            <div v-if="sourceImages.length" class="source-field">
              <el-icon aria-hidden="true"><Picture /></el-icon>
              <select
                class="source-picker"
                aria-label="手写照片"
                :value="sourceImage"
                :title="sourceImage"
                :disabled="editingDisabled"
                @change="changeSource"
              >
                <option v-if="!sourceImage" disabled value="">选择手写照片</option>
                <option v-for="filename in sourceImages" :key="filename" :value="filename">{{ filename }}</option>
              </select>
            </div>
            <el-button text :disabled="editingDisabled || !project" @click="openUpload">
              <el-icon class="el-icon--left"><Plus /></el-icon>
              补充照片
            </el-button>
          </div>

          <div class="annotation-tools">
            <div class="tool-group" aria-label="标注工具">
              <button class="tool-button" type="button" :disabled="editingDisabled || !imageReady" :aria-pressed="mode === 'select' && !gridOpen" @click="mode = 'select'">
                <el-icon aria-hidden="true"><Pointer /></el-icon><span>选择</span>
              </button>
              <button class="tool-button" type="button" :disabled="editingDisabled || !imageReady" :aria-pressed="mode === 'draw' && !gridOpen" @click="mode = 'draw'">
                <el-icon aria-hidden="true"><Crop /></el-icon><span>画框</span>
              </button>
              <button class="tool-button" type="button" :disabled="busy || !imageReady" :aria-pressed="panToolActive" @click="togglePanTool">
                <el-icon aria-hidden="true"><Rank /></el-icon><span>平移</span>
              </button>
            </div>
            <div class="scan-tools">
              <el-button :loading="detecting" :disabled="editingDisabled || !imageReady" @click="autoDetect">
                <el-icon class="el-icon--left"><MagicStick /></el-icon>
                一键标注
              </el-button>
              <el-button class="grid-trigger" :type="gridOpen ? 'primary' : undefined" :aria-pressed="gridOpen" :disabled="!imageReady || busy" @click="gridOpen ? closeGrid() : openGrid()">
                <el-icon class="el-icon--left"><Grid /></el-icon>
                {{ gridOpen ? '退出方格作文' : '方格作文' }}
              </el-button>
              <el-button :loading="recognizing" :disabled="editingDisabled || !imageReady || !boxes.length" @click="recognizeAll">
                识别文字<span v-if="boxes.length" class="scan-count">{{ boxes.length }}</span>
              </el-button>
            </div>
            <el-popover v-model:visible="settingsOpen" placement="bottom-end" :width="246" trigger="click">
              <template #reference>
                <el-button class="settings-trigger" :disabled="!imageReady" aria-label="标注设置" title="标注设置">
                  <el-icon><Setting /></el-icon>
                </el-button>
              </template>
              <div class="editor-settings">
                <label class="sensitivity-label">
                  <span>一键标注灵敏度</span>
                  <el-slider v-model="sensitivity" :min="1" :max="10" :step="1" :disabled="editingDisabled" aria-label="一键标注灵敏度" />
                </label>
                <label class="settings-label">
                  <span>文字标签位置</span>
                  <select v-model="labelPos" class="source-picker">
                    <option value="right">右侧</option>
                    <option value="bottom">下方</option>
                    <option value="top">上方</option>
                    <option value="left">左侧</option>
                  </select>
                </label>
              </div>
            </el-popover>
          </div>
        </div>

        <div class="canvas-area">
          <canvas
            ref="canvasRef"
            class="canvas"
            aria-label="照片与标注画布"
            :aria-describedby="gridOpen ? 'canvas-grid-hint' : 'canvas-default-hint'"
            @pointerdown="onMouseDown"
            @pointermove="onMouseMove"
            @pointerup="onMouseUp"
            @pointerleave="onMouseUp"
            @pointercancel="cancelPointer"
            @wheel.prevent="onWheel"
            @contextmenu.prevent
          ></canvas>

          <div v-if="!imageReady" class="canvas-placeholder">
            <el-icon aria-hidden="true"><Picture /></el-icon>
            <p>{{ loading ? '正在打开照片…' : sourceImages.length ? '当前照片无法打开' : '先添加一张手写照片' }}</p>
            <el-button v-if="!loading && project" @click="openUpload">返回上传</el-button>
          </div>
        </div>

        <footer class="canvas-footer">
          <p v-if="gridOpen" id="canvas-grid-hint" class="canvas-hint">{{ gridAreaHint }}</p>
          <p v-else id="canvas-default-hint" class="canvas-hint">
            {{ mode === 'draw' ? '拖拽框选一个字' : mode === 'pan' ? '拖动画布查看照片' : '选择字框后可移动、缩放或删除' }}
            <span class="hint-secondary"> · 滚轮缩放 · 右键或中键平移</span>
          </p>
          <el-button v-if="gridOpen && panelCollapsed" class="reopen-grid" text @click="expandGridPanel">查看方格设置</el-button>
          <div class="zoom-tools" aria-label="画布缩放">
            <button type="button" class="zoom-button" aria-label="缩小" title="缩小" :disabled="!imageReady" @click="zoomOut"><el-icon><Minus /></el-icon></button>
            <span class="zoom-label">{{ Math.round(zoom * 100) }}%</span>
            <button type="button" class="zoom-button" aria-label="放大" title="放大" :disabled="!imageReady" @click="zoomIn"><el-icon><Plus /></el-icon></button>
            <button type="button" class="zoom-button fit-button" aria-label="适配照片" title="适配照片" :disabled="!imageReady" @click="zoomFit"><el-icon><FullScreen /></el-icon></button>
          </div>
        </footer>
      </section>

      <aside ref="panelRef" class="panel" :aria-label="gridOpen ? '方格作文' : '识别结果'">
        <div class="panel-header">
          <div class="panel-heading">
            <h2>{{ gridOpen ? '方格作文' : '识别结果' }}</h2>
            <p v-if="!panelCollapsed">{{ gridOpen ? '按方格定位并识别手写汉字' : '核对字框与对应文字' }}</p>
          </div>
          <span v-if="panelCollapsed && !gridOpen" class="collapsed-count">{{ labeledCount }}/{{ boxes.length }}</span>
          <button
            type="button"
            class="panel-toggle"
            :aria-expanded="!panelCollapsed"
            :aria-label="`${panelCollapsed ? '展开' : '收起'}${gridOpen ? '方格作文设置' : '识别结果'}`"
            aria-controls="annotation-panel-content"
            @click="panelCollapsed = !panelCollapsed"
          >
            <el-icon><Expand v-if="panelCollapsed" /><Fold v-else /></el-icon>
            <span class="panel-toggle-text">{{ panelCollapsed ? '展开' : '收起' }}{{ gridOpen ? '方格设置' : '识别结果' }}</span>
          </button>
        </div>

        <div v-show="!panelCollapsed" id="annotation-panel-content" class="panel-content">
          <template v-if="gridOpen">
            <div class="grid-settings">
              <div class="settings-fields">
                <label class="settings-label">
                  <span>格线颜色</span>
                  <select v-model="gridRuleColor" class="source-picker" :disabled="gridAnalyzing">
                    <option value="red">红色</option>
                    <option value="green">绿色</option>
                    <option value="neutral">黑色或灰色</option>
                  </select>
                </label>
                <label class="settings-label">
                  <span>行间排版</span>
                  <select v-model="gridRowLayout" class="source-picker" :disabled="gridAnalyzing">
                    <option value="guttered">行间留白</option>
                    <option value="continuous">连续方格</option>
                  </select>
                </label>
              </div>
              <div>
                <div class="field-title">识别范围</div>
                <div class="grid-actions area-actions">
                  <button class="tool-button" type="button" :aria-pressed="!gridCustomArea" :disabled="gridAnalyzing" @click="setGridArea(false)">整张照片</button>
                  <button class="tool-button" type="button" :aria-pressed="gridCustomArea" :disabled="gridAnalyzing" @click="setGridArea(true)">
                    {{ gridCustomArea ? '重选四角' : '选择四角' }}
                  </button>
                </div>
                <p class="grid-note" aria-live="polite">{{ gridAreaHint }}</p>
              </div>
              <div class="grid-actions">
                <el-button type="primary" :loading="gridAnalyzing" :disabled="!gridAreaValid" @click="previewGrid">识别并预览</el-button>
                <el-button @click="closeGrid">{{ gridPreview ? '取消预览' : '取消' }}</el-button>
              </div>
              <p v-if="gridError" class="grid-error" role="alert">{{ gridError }}</p>
            </div>

            <template v-if="gridPreview">
              <div class="grid-results">
                <p><strong>{{ gridPreview.rows }} 行 × {{ gridPreview.columns }} 列</strong><span class="result-separator">·</span>{{ gridPreview.boxes.length }} 个候选</p>
                <p v-if="gridPreview.boxes.length" class="grid-note">请核对每个字。未识别或所在行参考分低于 80% 的格子优先标出。</p>
                <label v-if="gridReviewCount" class="review-filter">
                  <input v-model="gridOnlyReview" type="checkbox">只看待核对（{{ gridReviewCount }}）
                </label>
              </div>
              <div v-if="visibleGridBoxes.length" class="grid-list">
                <button
                  v-for="box in visibleGridBoxes"
                  :key="`${box.row}-${box.column}`"
                  type="button"
                  class="grid-result"
                  :class="{ active: gridSelectedBox === box, review: needsGridReview(box) }"
                  @click="selectGridBox(box)"
                >
                  <span>第 {{ box.row }} 行 · 第 {{ box.column }} 列</span>
                  <strong>{{ box.text || '未识别' }}</strong>
                  <span v-if="box.text">行参考 {{ Math.round(box.confidence * 100) }}%</span>
                </button>
              </div>
              <div v-if="gridPreview.boxes.length" class="grid-actions grid-apply">
                <el-button type="primary" @click="applyGridPreview(false)">添加新框</el-button>
                <el-button :disabled="!boxes.length" @click="applyGridPreview(true)">替换区域内标注</el-button>
              </div>
            </template>
          </template>
          <template v-else>
            <div v-if="boxes.length" class="annotation-counts">
              <span><strong>{{ boxes.length }}</strong> 个字框</span>
              <span><strong>{{ labeledCount }}</strong> 已填字</span>
              <span v-if="labeledCount !== boxes.length"><strong>{{ boxes.length - labeledCount }}</strong> 待填写</span>
            </div>

            <div v-else class="empty-hint">
              <span class="empty-icon" aria-hidden="true"><el-icon><EditPen /></el-icon></span>
              <strong>还没有标注</strong>
              <p>用「画框」圈出一个字，再填写文字。也可用「一键标注」或「方格作文」自动定位。</p>
            </div>

            <div v-if="boxes.length" class="char-list">
              <div
                v-for="(box, idx) in boxes"
                :key="box.id"
                class="char-row"
                :class="{ active: selectedBoxId === box.id }"
                @click="selectBox(box.id)"
              >
                <button type="button" class="char-index" :aria-label="`定位第 ${idx + 1} 个字框`" @click.stop="selectBox(box.id, true)">{{ idx + 1 }}</button>
                <el-input
                  v-model="box.text"
                  :aria-label="`第 ${idx + 1} 个框的字符`"
                  placeholder="未填写"
                  class="char-input"
                  :disabled="busy || !imageReady"
                  @focus="selectBox(box.id)"
                  @input="box.confidence = 0; renderCanvas()"
                  @click.stop
                />
                <span v-if="box.confidence > 0" class="char-conf" :class="{ low: box.confidence < .8 }">{{ Math.round(box.confidence * 100) }}%</span>
                <el-button text size="small" class="delete-box" :aria-label="`删除第 ${idx + 1} 个框`" :disabled="busy || !imageReady" @click.stop="removeBox(box.id)">
                  <el-icon><Delete /></el-icon>
                </el-button>
              </div>
            </div>
          </template>
        </div>
      </aside>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowRight, CircleCheck, Crop, Delete, EditPen, Expand, Fold, FullScreen, Grid,
  MagicStick, Minus, Picture, Plus, Pointer, Rank, Setting,
} from '@element-plus/icons-vue'
import {
  getProject, getCharacters, getAnnotations, saveAnnotations, recognizeBatch, detectText, recognizeGrid,
  getSourceImageUrl, type Project, type AnnotationBox, type AnnotationsResponse, type BBox,
  type GridPoint, type GridRuleColor, type GridRowLayout, type GridBox, type GridRecognition,
} from '../api'

interface Box {
  id: number
  // All coordinates in image pixels
  x: number
  y: number
  w: number
  h: number
  text: string
  confidence: number
}

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string
const NARROW_EDITOR_WIDTH = 900

const project = ref<Project | null>(null)
const sourceImages = ref<string[]>([])
const sourceImage = ref('')
const mode = ref<'select' | 'draw' | 'pan'>('draw')
const boxes = ref<Box[]>([])
const labeledCount = computed(() => boxes.value.filter(box => box.text.trim()).length)
const selectedBoxId = ref<number | null>(null)
const panelCollapsed = ref(window.innerWidth < NARROW_EDITOR_WIDTH)
const detecting = ref(false)
const recognizing = ref(false)
const saving = ref(false)
const loading = ref(true)
const imageReady = ref(false)
const busy = computed(() => loading.value || detecting.value || recognizing.value || saving.value)
const sensitivity = ref(5)
const labelPos = ref<'right' | 'left' | 'top' | 'bottom'>('right')
const settingsOpen = ref(false)
const gridOpen = ref(false)
const gridPan = ref(false)
const panToolActive = computed(() => gridOpen.value ? gridPan.value : mode.value === 'pan')
const editingDisabled = computed(() => busy.value || gridOpen.value)
const gridRuleColor = ref<GridRuleColor>('red')
const gridRowLayout = ref<GridRowLayout>('guttered')
const gridCustomArea = ref(false)
const gridCorners = ref<GridPoint[]>([])
const gridAnalyzing = ref(false)
const gridConfirming = ref(false)
const gridPreview = ref<GridRecognition | null>(null)
const gridError = ref('')
const gridOnlyReview = ref(false)
const gridSelectedBox = ref<GridBox | null>(null)
const gridReviewCount = computed(() => gridPreview.value?.boxes.filter(needsGridReview).length ?? 0)
const visibleGridBoxes = computed(() => {
  const candidates = gridPreview.value?.boxes ?? []
  return gridOnlyReview.value ? candidates.filter(needsGridReview) : candidates
})
const cornerNames = ['左上', '右上', '右下', '左下']
const gridAreaValid = computed(() => {
  if (!gridCustomArea.value) return true
  const corners = gridCorners.value
  return corners.length === 4 && corners.every((point, i) =>
    cornerCross(point, corners[(i + 1) % 4], corners[(i + 2) % 4]) > 0,
  )
})
const gridAreaHint = computed(() => {
  if (!gridCustomArea.value) return '整页都是方格时可直接识别。照片里有其他内容时，请选正文四角。'
  if (gridCorners.value.length < 4) return `点击方格正文的${cornerNames[gridCorners.value.length]}角（${gridCorners.value.length + 1}/4）`
  return gridAreaValid.value ? '可拖动任一角微调范围。' : '请按左上、右上、右下、左下的顺序围住正文。'
})
let draggedGridCorner: number | null = null
let gridRequest: AbortController | null = null

const canvasRef = ref<HTMLCanvasElement | null>(null)
const panelRef = ref<HTMLElement | null>(null)
const savedBoxes = ref('')
const hasUnsavedChanges = computed(() => imageReady.value && annotationSnapshot() !== savedBoxes.value)

let imageW = 0
let imageH = 0
let image: HTMLImageElement | null = null
let boxIdCounter = 0
let canvasObserver: ResizeObserver | undefined
let viewportW = 0
let viewportH = 0
let pixelRatio = 1

// Viewport transform
let zoom = ref(1)
let panX = ref(0)
let panY = ref(0)

// Interaction state
let isDrawing = false
let isDragging = false
let isResizing = false
let isPanning = false
let dragOffsetX = 0
let dragOffsetY = 0
let drawStartImgX = 0
let drawStartImgY = 0
let panStartX = 0
let panStartY = 0
let panStartPanX = 0
let panStartPanY = 0
let resizeHandle = ''

const HANDLE_PX = 8 // handle size in screen pixels

// --- Coordinate conversion ---
function imgToScreen(ix: number, iy: number): [number, number] {
  return [ix * zoom.value + panX.value, iy * zoom.value + panY.value]
}

function screenToImg(sx: number, sy: number): [number, number] {
  return [(sx - panX.value) / zoom.value, (sy - panY.value) / zoom.value]
}

// --- Helpers ---
function dist(x1: number, y1: number, x2: number, y2: number) {
  return Math.sqrt((x1 - x2) ** 2 + (y1 - y2) ** 2)
}

function nextId() { return ++boxIdCounter }

function selectBox(id: number, reveal = false) {
  selectedBoxId.value = id
  if (reveal) {
    const box = boxes.value.find(candidate => candidate.id === id)
    if (box) revealBox(box)
  }
  renderCanvas()
}

function revealBox(box: BBox) {
  const [left, top] = imgToScreen(box.x, box.y)
  const [right, bottom] = imgToScreen(box.x + box.w, box.y + box.h)
  if (left >= 0 && right <= viewportW && top >= 0 && bottom <= viewportH) return
  panX.value = viewportW / 2 - (box.x + box.w / 2) * zoom.value
  panY.value = viewportH / 2 - (box.y + box.h / 2) * zoom.value
}

function removeBox(id: number) {
  if (editingDisabled.value || !imageReady.value) return
  boxes.value = boxes.value.filter(b => b.id !== id)
  if (selectedBoxId.value === id) selectedBoxId.value = null
  renderCanvas()
}

function getErrorMessage(err: any): string {
  const detail = err.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map(item => item.msg).join('；')
  return err.message || '请求失败，请重试'
}

function getAnnotationBoxes(validateText = true): AnnotationBox[] {
  return boxes.value.map((box, index) => {
    const text = box.text.trim()
    if (validateText && [...text].length > 1) throw new Error(`第 ${index + 1} 个框只能填写一个字符`)
    const x = Math.round(box.x)
    const y = Math.round(box.y)
    const w = Math.round(box.x + box.w) - x
    const h = Math.round(box.y + box.h) - y
    if (![x, y, w, h].every(Number.isFinite) || x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > imageW || y + h > imageH) {
      throw new Error(`第 ${index + 1} 个框超出图片范围或尺寸无效`)
    }
    return { x, y, w, h, text, confidence: box.confidence }
  })
}

function applyAnnotations(data: AnnotationsResponse) {
  boxes.value = data.boxes.map((box, index) => ({
    ...box,
    id: boxes.value[index]?.id ?? nextId(),
  }))
  if (!boxes.value.some(box => box.id === selectedBoxId.value)) selectedBoxId.value = null
  if (project.value) project.value.recognized_chars = data.recognized_chars
  savedBoxes.value = annotationSnapshot()
  renderCanvas()
}

function annotationSnapshot(): string {
  return JSON.stringify(boxes.value.map(({ x, y, w, h, text, confidence }) => [x, y, w, h, text, confidence]))
}

function cornerCross(a: GridPoint, b: GridPoint, c: GridPoint) {
  return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

function needsGridReview(box: GridBox) {
  return !box.text || box.confidence < 0.8
}

function invalidateGridPreview() {
  gridPreview.value = null
  gridSelectedBox.value = null
  gridOnlyReview.value = false
  gridError.value = ''
  renderCanvas()
}

function setGridArea(custom: boolean) {
  gridCustomArea.value = custom
  gridPan.value = false
  gridCorners.value = []
  invalidateGridPreview()
  if (custom && window.innerWidth < NARROW_EDITOR_WIDTH && !panelCollapsed.value) {
    panelCollapsed.value = true
    nextTick(() => canvasRef.value?.scrollIntoView({ block: 'nearest' }))
  }
}

function openGrid() {
  gridOpen.value = true
  setGridArea(false)
  expandGridPanel()
}

function expandGridPanel() {
  panelCollapsed.value = false
  if (window.innerWidth < NARROW_EDITOR_WIDTH) nextTick(() => panelRef.value?.scrollIntoView({ block: 'nearest' }))
}

function closeGrid() {
  gridRequest?.abort()
  gridRequest = null
  gridAnalyzing.value = false
  draggedGridCorner = null
  gridOpen.value = false
  invalidateGridPreview()
}

async function previewGrid() {
  if (!gridOpen.value || !imageReady.value || !sourceImage.value || gridAnalyzing.value || !gridAreaValid.value) return
  invalidateGridPreview()
  gridAnalyzing.value = true
  const request = new AbortController()
  gridRequest = request
  try {
    const corners = gridCustomArea.value ? gridCorners.value.map(([x, y]): GridPoint => [x, y]) : null
    const { data } = await recognizeGrid(projectId, sourceImage.value, gridRuleColor.value, gridRowLayout.value, corners, request.signal)
    if (gridRequest !== request) return
    gridPreview.value = data
    if (!data.boxes.length) gridError.value = '没有找到已填写的方格，请检查排版和正文范围。'
    renderCanvas()
  } catch (err: any) {
    if (gridRequest === request) gridError.value = '识别失败：' + getErrorMessage(err)
  } finally {
    if (gridRequest === request) {
      gridAnalyzing.value = false
      gridRequest = null
    }
  }
}

function selectGridBox(box: GridBox) {
  gridSelectedBox.value = box
  revealBox(box)
  renderCanvas()
}

function togglePanTool() {
  if (gridOpen.value) gridPan.value = !gridPan.value
  else mode.value = mode.value === 'pan' ? 'select' : 'pan'
}

function overlapsGridBox(existing: BBox, candidate: BBox) {
  const w = Math.min(existing.x + existing.w, candidate.x + candidate.w) - Math.max(existing.x, candidate.x)
  const h = Math.min(existing.y + existing.h, candidate.y + candidate.h) - Math.max(existing.y, candidate.y)
  return w > 0 && h > 0 && w * h >= Math.min(existing.w * existing.h, candidate.w * candidate.h) * 0.5
}

function inGridArea(box: BBox) {
  const midpoint: GridPoint = [box.x + box.w / 2, box.y + box.h / 2]
  return !gridCustomArea.value || gridCorners.value.every((corner, i, corners) =>
    cornerCross(corner, corners[(i + 1) % corners.length], midpoint) >= 0,
  )
}

async function applyGridPreview(replace: boolean) {
  const result = gridPreview.value
  if (!result?.boxes.length || gridConfirming.value) return
  const retained = replace ? boxes.value.filter(box => !inGridArea(box)) : boxes.value
  const removed = boxes.value.length - retained.length
  if (removed) {
    gridConfirming.value = true
    try {
      await ElMessageBox.confirm(`替换将移除区域内现有的 ${removed} 个框。保存后生效。`, '替换区域内标注', {
        type: 'warning', confirmButtonText: '替换', cancelButtonText: '取消',
      })
    } catch {
      return
    } finally {
      gridConfirming.value = false
    }
  }
  if (gridPreview.value !== result) return
  const newBoxes = result.boxes
    .filter(candidate => !retained.some(existing => overlapsGridBox(existing, candidate)))
    .map(({ x, y, w, h, text }) => ({ id: nextId(), x, y, w, h, text, confidence: 0 }))
  if (!newBoxes.length) {
    ElMessage.info('候选方格已有标注。')
    return
  }
  boxes.value = [...retained, ...newBoxes]
  selectedBoxId.value = null
  mode.value = 'select'
  closeGrid()
  ElMessage.success(`已加入 ${newBoxes.length} 个框，核对后请保存标注。`)
}

// --- Zoom/Pan ---
function zoomIn() { setZoom(zoom.value * 1.3) }
function zoomOut() { setZoom(zoom.value / 1.3) }

function zoomFit() {
  if (!canvasRef.value || !image) return
  const padding = viewportW >= 600 ? 52 : 28
  const availableWidth = Math.max(1, viewportW - padding)
  const availableHeight = Math.max(1, viewportH - padding)
  const newZoom = Math.min(availableWidth / imageW, availableHeight / imageH, 20)
  zoom.value = newZoom
  panX.value = (viewportW - imageW * newZoom) / 2
  panY.value = (viewportH - imageH * newZoom) / 2
  renderCanvas()
}

function setZoom(newZoom: number, centerX?: number, centerY?: number) {
  const canvas = canvasRef.value
  if (!canvas) return
  const cx = centerX ?? viewportW / 2
  const cy = centerY ?? viewportH / 2

  // Zoom toward cursor
  const [imgX, imgY] = screenToImg(cx, cy)
  zoom.value = Math.max(0.05, Math.min(20, newZoom))
  panX.value = cx - imgX * zoom.value
  panY.value = cy - imgY * zoom.value
  renderCanvas()
}

function onWheel(e: WheelEvent) {
  const rect = canvasRef.value!.getBoundingClientRect()
  const sx = e.clientX - rect.left
  const sy = e.clientY - rect.top
  const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15
  setZoom(zoom.value * factor, sx, sy)
}

// --- Rendering ---
function resizeCanvas() {
  const canvas = canvasRef.value
  if (!canvas) return
  const width = canvas.clientWidth
  const height = canvas.clientHeight
  const ratio = window.devicePixelRatio || 1
  if (!width || !height || (width === viewportW && height === viewportH && ratio === pixelRatio)) return
  if (image && viewportW && viewportH) {
    panX.value += (width - viewportW) / 2
    panY.value += (height - viewportH) / 2
  }
  viewportW = width
  viewportH = height
  pixelRatio = ratio
  canvas.width = Math.round(width * ratio)
  canvas.height = Math.round(height * ratio)
  renderCanvas()
}

function renderCanvas() {
  const canvas = canvasRef.value
  if (!canvas) return

  const ctx = canvas.getContext('2d')!
  ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0)
  ctx.clearRect(0, 0, viewportW, viewportH)
  if (!image) return

  ctx.save()
  ctx.translate(panX.value, panY.value)
  ctx.scale(zoom.value, zoom.value)

  // Image shadow
  ctx.shadowColor = 'rgba(34,49,40,0.20)'
  ctx.shadowBlur = 15 * pixelRatio
  ctx.shadowOffsetY = 5 * pixelRatio
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, imageW, imageH)
  ctx.shadowBlur = 0
  ctx.shadowOffsetY = 0

  // Draw image
  ctx.drawImage(image, 0, 0, imageW, imageH)

  if (gridOpen.value) {
    renderGrid(ctx)
    ctx.restore()
    return
  }

  // Draw boxes (in image coordinates)
  const lineWidth = Math.max(1, 2 / zoom.value)
  const handleSize = Math.max(2, HANDLE_PX / zoom.value)

  for (let idx = 0; idx < boxes.value.length; idx++) {
    const box = boxes.value[idx]
    const isSelected = box.id === selectedBoxId.value

    // Fill
    ctx.fillStyle = isSelected ? 'rgba(49, 119, 99, 0.18)' : 'rgba(186, 102, 68, 0.09)'
    ctx.fillRect(box.x, box.y, box.w, box.h)

    // Border
    ctx.strokeStyle = isSelected ? '#175648' : '#b65633'
    ctx.lineWidth = isSelected ? lineWidth * 1.5 : lineWidth
    ctx.strokeRect(box.x, box.y, box.w, box.h)

    // Sequence number badge (top-left corner)
    const numText = String(idx + 1)
    const numFontSize = Math.max(9, Math.min(16, box.h * 0.3))
    ctx.font = `bold ${numFontSize}px sans-serif`
    const numW = ctx.measureText(numText).width + 6 / zoom.value
    const numH = numFontSize + 4 / zoom.value
    const numX = box.x - 1 / zoom.value
    const numY = box.y - numH + 1 / zoom.value

    ctx.fillStyle = isSelected ? '#175648' : '#ab5639'
    const numR = 3 / zoom.value
    ctx.beginPath()
    ctx.moveTo(numX + numR, numY)
    ctx.lineTo(numX + numW - numR, numY)
    ctx.quadraticCurveTo(numX + numW, numY, numX + numW, numY + numR)
    ctx.lineTo(numX + numW, numY + numH - numR)
    ctx.quadraticCurveTo(numX + numW, numY + numH, numX + numW - numR, numY + numH)
    ctx.lineTo(numX + numR, numY + numH)
    ctx.quadraticCurveTo(numX, numY + numH, numX, numY + numH - numR)
    ctx.lineTo(numX, numY + numR)
    ctx.quadraticCurveTo(numX, numY, numX + numR, numY)
    ctx.fill()

    ctx.fillStyle = '#ffffff'
    ctx.fillText(numText, numX + 3 / zoom.value, numY + numFontSize)

    // Text label (configurable position)
    if (box.text) {
      const fontSize = Math.max(8, Math.min(28, box.h * 0.5))
      ctx.font = `bold ${fontSize}px sans-serif`
      const tw = ctx.measureText(box.text).width
      const pad = 3 / zoom.value
      const gap = 4 / zoom.value
      let lx = 0, ly = 0
      let bgX = 0, bgY = 0

      if (labelPos.value === 'right') {
        lx = box.x + box.w + gap
        ly = box.y + box.h / 2 + fontSize * 0.35
        bgX = lx - pad
        bgY = ly - fontSize + pad
      } else if (labelPos.value === 'left') {
        lx = box.x - tw - gap - pad
        ly = box.y + box.h / 2 + fontSize * 0.35
        bgX = lx - pad
        bgY = ly - fontSize + pad
      } else if (labelPos.value === 'top') {
        lx = box.x + (box.w - tw) / 2
        ly = box.y - gap
        bgX = lx - pad
        bgY = ly - fontSize - pad
      } else { // bottom
        lx = box.x + (box.w - tw) / 2
        ly = box.y + box.h + gap + fontSize
        bgX = lx - pad
        bgY = ly - fontSize - pad
      }

      ctx.fillStyle = 'rgba(255, 255, 255, 0.92)'
      ctx.fillRect(bgX, bgY, tw + pad * 2, fontSize + pad * 2)
      ctx.fillStyle = '#713924'
      ctx.fillText(box.text, lx, ly)
    }

    // Resize handles
    if (isSelected) {
      ctx.fillStyle = '#175648'
      for (const [, hx, hy] of getHandles(box)) {
        ctx.fillRect(hx - handleSize / 2, hy - handleSize / 2, handleSize, handleSize)
      }
    }
  }

  ctx.restore()
}

function renderGrid(ctx: CanvasRenderingContext2D) {
  const pointSize = 10 / zoom.value
  ctx.font = `bold ${12 / zoom.value}px sans-serif`
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  for (const box of visibleGridBoxes.value) {
    const selected = gridSelectedBox.value === box
    const review = needsGridReview(box)
    const color = selected ? '#2563eb' : review ? '#af5b00' : '#0a8051'
    ctx.lineWidth = (selected ? 3 : 1.5) / zoom.value
    ctx.strokeStyle = color
    ctx.strokeRect(box.x, box.y, box.w, box.h)
    ctx.fillStyle = selected ? 'rgba(37, 99, 235, .18)' : review ? 'rgba(230, 162, 60, .16)' : 'rgba(17, 128, 81, .10)'
    ctx.fillRect(box.x, box.y, box.w, box.h)
    if (box.text) {
      ctx.fillStyle = color
      ctx.fillText(box.text, box.x + box.w / 2, box.y - 7 / zoom.value)
    }
  }
  if (!gridCustomArea.value || !gridCorners.value.length) return

  ctx.beginPath()
  for (const [index, [x, y]] of gridCorners.value.entries()) {
    if (index === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  }
  if (gridCorners.value.length === 4) ctx.closePath()
  ctx.lineWidth = 2 / zoom.value
  ctx.strokeStyle = '#2563eb'
  ctx.stroke()
  for (const [index, [x, y]] of gridCorners.value.entries()) {
    ctx.beginPath()
    ctx.arc(x, y, pointSize, 0, Math.PI * 2)
    ctx.fillStyle = '#2563eb'
    ctx.fill()
    ctx.fillStyle = '#fff'
    ctx.fillText(String(index + 1), x, y)
  }
}

// --- Box handles (in image coordinates) ---
function getHandles(box: Box) {
  return [
    ['tl', box.x, box.y],
    ['tr', box.x + box.w, box.y],
    ['bl', box.x, box.y + box.h],
    ['br', box.x + box.w, box.y + box.h],
    ['tm', box.x + box.w / 2, box.y],
    ['bm', box.x + box.w / 2, box.y + box.h],
    ['ml', box.x, box.y + box.h / 2],
    ['mr', box.x + box.w, box.y + box.h / 2],
  ] as [string, number, number][]
}

function hitTestHandleScreen(sx: number, sy: number, box: Box): string {
  const threshold = HANDLE_PX
  for (const [name, hx, hy] of getHandles(box)) {
    const [shx, shy] = imgToScreen(hx, hy)
    if (dist(sx, sy, shx, shy) <= threshold) return name
  }
  return ''
}

function hitTestBoxImg(imgX: number, imgY: number): Box | null {
  for (let i = boxes.value.length - 1; i >= 0; i--) {
    const b = boxes.value[i]
    if (imgX >= b.x && imgX <= b.x + b.w && imgY >= b.y && imgY <= b.y + b.h) return b
  }
  return null
}

// --- Mouse events ---
function getScreenPos(e: MouseEvent): [number, number] {
  const rect = canvasRef.value!.getBoundingClientRect()
  return [e.clientX - rect.left, e.clientY - rect.top]
}

function gridCornerAt(sx: number, sy: number) {
  return gridCorners.value.findIndex(([x, y]) => {
    const [screenX, screenY] = imgToScreen(x, y)
    return dist(sx, sy, screenX, screenY) <= 12
  })
}

function gridImagePoint(imgX: number, imgY: number): GridPoint {
  return [Math.max(0, Math.min(imageW - 1, Math.round(imgX))), Math.max(0, Math.min(imageH - 1, Math.round(imgY)))]
}

function onMouseDown(e: PointerEvent) {
  if (!canvasRef.value || !e.isPrimary || !imageReady.value) return
  const [sx, sy] = getScreenPos(e)
  const [imgX, imgY] = screenToImg(sx, sy)

  // Middle button or right button = pan
  if (e.button === 1 || e.button === 2) {
    e.preventDefault()
    isPanning = true
    panStartX = e.clientX
    panStartY = e.clientY
    panStartPanX = panX.value
    panStartPanY = panY.value
    canvasRef.value.style.cursor = 'grabbing'
    return
  }

  if (e.button !== 0 || busy.value || !imageReady.value) return

  // Space + left click = pan
  if (spaceHeld || panToolActive.value) {
    isPanning = true
    panStartX = e.clientX
    panStartY = e.clientY
    panStartPanX = panX.value
    panStartPanY = panY.value
    canvasRef.value.style.cursor = 'grabbing'
    return
  }

  if (gridOpen.value) {
    if (!gridCustomArea.value || gridAnalyzing.value) return
    const corner = gridCornerAt(sx, sy)
    if (corner >= 0 && gridCorners.value.length === 4) {
      draggedGridCorner = corner
      canvasRef.value.style.cursor = 'grabbing'
    } else if (gridCorners.value.length < 4 && imgX >= 0 && imgY >= 0 && imgX < imageW && imgY < imageH) {
      gridCorners.value.push(gridImagePoint(imgX, imgY))
      invalidateGridPreview()
    }
    return
  }

  if (mode.value === 'select') {
    // Check resize handles on selected box
    if (selectedBoxId.value) {
      const selBox = boxes.value.find(b => b.id === selectedBoxId.value)
      if (selBox) {
        const handle = hitTestHandleScreen(sx, sy, selBox)
        if (handle) {
          isResizing = true
          resizeHandle = handle
          return
        }
      }
    }
    // Check box hit
    const hitBox = hitTestBoxImg(imgX, imgY)
    if (hitBox) {
      selectedBoxId.value = hitBox.id
      isDragging = true
      dragOffsetX = imgX - hitBox.x
      dragOffsetY = imgY - hitBox.y
    } else {
      selectedBoxId.value = null
    }
    renderCanvas()
  } else {
    if (imgX < 0 || imgY < 0 || imgX >= imageW || imgY >= imageH) return
    isDrawing = true
    drawStartImgX = imgX
    drawStartImgY = imgY
  }
}

function onMouseMove(e: PointerEvent) {
  if (!canvasRef.value || !e.isPrimary) return
  const [sx, sy] = getScreenPos(e)
  const [imgX, imgY] = screenToImg(sx, sy)

  // Panning
  if (isPanning) {
    panX.value = panStartPanX + (e.clientX - panStartX)
    panY.value = panStartPanY + (e.clientY - panStartY)
    renderCanvas()
    return
  }

  if (busy.value || !imageReady.value) return

  if (spaceHeld || panToolActive.value) {
    canvasRef.value.style.cursor = 'grab'
    return
  }

  if (gridOpen.value) {
    if (draggedGridCorner !== null && !gridAnalyzing.value) {
      const point = gridImagePoint(imgX, imgY)
      if (gridCorners.value[draggedGridCorner].some((coord, i) => coord !== point[i])) {
        gridCorners.value[draggedGridCorner] = point
        invalidateGridPreview()
      }
    } else if (!gridCustomArea.value || gridAnalyzing.value) {
      canvasRef.value.style.cursor = 'default'
    } else if (gridCorners.value.length < 4) {
      canvasRef.value.style.cursor = 'crosshair'
    } else {
      canvasRef.value.style.cursor = gridCornerAt(sx, sy) >= 0 ? 'grab' : 'default'
    }
    return
  }

  // Drawing
  if (isDrawing) {
    renderCanvas()
    const ctx = canvasRef.value.getContext('2d')!
    const [x1, y1] = imgToScreen(Math.min(drawStartImgX, imgX), Math.min(drawStartImgY, imgY))
    const w = Math.abs(imgX - drawStartImgX) * zoom.value
    const h = Math.abs(imgY - drawStartImgY) * zoom.value
    ctx.strokeStyle = '#17473c'
    ctx.lineWidth = 2
    ctx.setLineDash([6, 4])
    ctx.strokeRect(x1, y1, w, h)
    ctx.setLineDash([])
    return
  }

  // Dragging box
  if (isDragging && selectedBoxId.value) {
    const box = boxes.value.find(b => b.id === selectedBoxId.value)
    if (box) {
      box.x = Math.max(0, Math.min(imageW - box.w, imgX - dragOffsetX))
      box.y = Math.max(0, Math.min(imageH - box.h, imgY - dragOffsetY))
      renderCanvas()
    }
    return
  }

  // Resizing box
  if (isResizing && selectedBoxId.value) {
    const box = boxes.value.find(b => b.id === selectedBoxId.value)
    if (box) {
      resizeBox(box, imgX, imgY)
      renderCanvas()
    }
    return
  }

  // Cursor hints
  if (mode.value === 'select') {
    if (selectedBoxId.value) {
      const selBox = boxes.value.find(b => b.id === selectedBoxId.value)
      if (selBox) {
        const h = hitTestHandleScreen(sx, sy, selBox)
        if (h) {
          canvasRef.value.style.cursor = (h === 'tl' || h === 'br') ? 'nwse-resize' :
            (h === 'tr' || h === 'bl') ? 'nesw-resize' :
            (h === 'tm' || h === 'bm') ? 'ns-resize' : 'ew-resize'
          return
        }
      }
    }
    canvasRef.value.style.cursor = hitTestBoxImg(imgX, imgY) ? 'move' : 'default'
  } else {
    canvasRef.value.style.cursor = spaceHeld ? 'grab' : 'crosshair'
  }
}

function onMouseUp(e: PointerEvent) {
  if (!e.isPrimary) return
  if (draggedGridCorner !== null) {
    draggedGridCorner = null
    if (canvasRef.value) canvasRef.value.style.cursor = 'grab'
    return
  }
  if (isPanning) {
    isPanning = false
    if (canvasRef.value) {
      canvasRef.value.style.cursor = panToolActive.value || spaceHeld ? 'grab' : ''
    }
    return
  }

  if (isDrawing && canvasRef.value && !busy.value && imageReady.value) {
    const [sx, sy] = getScreenPos(e)
    const [rawX, rawY] = screenToImg(sx, sy)
    const imgX = Math.max(0, Math.min(imageW, rawX))
    const imgY = Math.max(0, Math.min(imageH, rawY))
    const x = Math.round(Math.min(drawStartImgX, imgX))
    const y = Math.round(Math.min(drawStartImgY, imgY))
    const w = Math.round(Math.max(drawStartImgX, imgX)) - x
    const h = Math.round(Math.max(drawStartImgY, imgY)) - y

    if (w > 3 && h > 3) {
      boxes.value.push({
        id: nextId(), x, y, w, h,
        text: '', confidence: 0,
      })
      selectedBoxId.value = boxes.value[boxes.value.length - 1].id
    }
    renderCanvas()
  }
  isDrawing = false
  isDragging = false
  isResizing = false
  resizeHandle = ''
}

function cancelPointer(e: PointerEvent) {
  if (!e.isPrimary) return
  isDrawing = false
  isDragging = false
  isResizing = false
  isPanning = false
  draggedGridCorner = null
  resizeHandle = ''
  renderCanvas()
}

function resizeBox(box: Box, imgX: number, imgY: number) {
  let left = box.x
  let top = box.y
  let right = box.x + box.w
  let bottom = box.y + box.h
  const minW = Math.min(5, box.w)
  const minH = Math.min(5, box.h)

  if (['tl', 'bl', 'ml'].includes(resizeHandle)) left = Math.max(0, Math.min(right - minW, imgX))
  if (['tr', 'br', 'mr'].includes(resizeHandle)) right = Math.min(imageW, Math.max(left + minW, imgX))
  if (['tl', 'tr', 'tm'].includes(resizeHandle)) top = Math.max(0, Math.min(bottom - minH, imgY))
  if (['bl', 'br', 'bm'].includes(resizeHandle)) bottom = Math.min(imageH, Math.max(top + minH, imgY))

  box.x = left
  box.y = top
  box.w = right - left
  box.h = bottom - top
}

// --- Keyboard ---
let spaceHeld = false

function handleKeydown(e: KeyboardEvent) {
  if (gridOpen.value && e.key === 'Escape' && !gridConfirming.value) {
    closeGrid()
    return
  }
  if (e.target instanceof HTMLElement && e.target.closest('input, textarea, select, button, [contenteditable]')) return
  if (e.code === 'Space' && !spaceHeld) {
    spaceHeld = true
    if (canvasRef.value && !isPanning) canvasRef.value.style.cursor = 'grab'
  }
  if (e.key === 'Delete' && selectedBoxId.value) {
    removeBox(selectedBoxId.value)
  }
  if (e.key === 'Escape') {
    selectedBoxId.value = null
    renderCanvas()
  }
}

function handleKeyup(e: KeyboardEvent) {
  if (e.code === 'Space') {
    spaceHeld = false
    if (canvasRef.value && !isPanning) {
      canvasRef.value.style.cursor = panToolActive.value ? 'grab' : ''
    }
  }
}

// --- Auto detect ---
async function autoDetect() {
  if (editingDisabled.value || !imageReady.value || !sourceImage.value) return
  detecting.value = true
  try {
    const { data } = await detectText(projectId, sourceImage.value, sensitivity.value)
    // Clear existing boxes and add detected ones
    boxes.value = data.boxes.map(b => ({
      id: nextId(),
      x: b.x, y: b.y, w: b.w, h: b.h,
      text: b.text, confidence: b.confidence,
    }))
    selectedBoxId.value = null
    renderCanvas()
    ElMessage.success(`标注了 ${data.boxes.length} 个单字，请检查后点击"识别文字"`)
  } catch (err: any) {
    ElMessage.error('检测失败：' + getErrorMessage(err))
  } finally {
    detecting.value = false
  }
}

// --- Recognition ---
async function recognizeAll() {
  if (editingDisabled.value || !imageReady.value || !boxes.value.length || !sourceImage.value) return
  recognizing.value = true
  try {
    const apiBoxes = getAnnotationBoxes(false).map(({ x, y, w, h }) => ({ x, y, w, h }))
    const { data } = await recognizeBatch(projectId, sourceImage.value, apiBoxes)
    data.results.forEach((res, i) => {
      if (i < boxes.value.length) {
        Object.assign(boxes.value[i], apiBoxes[i], { text: res.char, confidence: res.confidence })
      }
    })
    savedBoxes.value = annotationSnapshot()
    renderCanvas()
    ElMessage.success(`识别完成，${data.results.filter(r => r.char).length} 个字符`)
  } catch (err: any) {
    ElMessage.error('识别失败：' + getErrorMessage(err))
  } finally {
    recognizing.value = false
  }
}

async function saveCurrentAnnotations(showMessage = true): Promise<AnnotationsResponse | null> {
  if (editingDisabled.value || !imageReady.value || !sourceImage.value) return null
  saving.value = true
  try {
    const { data } = await saveAnnotations(projectId, sourceImage.value, getAnnotationBoxes())
    applyAnnotations(data)
    if (showMessage) ElMessage.success(`标注已保存，项目共有 ${data.recognized_chars} 个不同的手写字`)
    return data
  } catch (err: any) {
    ElMessage.error('保存失败：' + getErrorMessage(err))
    return null
  } finally {
    saving.value = false
  }
}

async function confirmAndNext() {
  const data = await saveCurrentAnnotations(false)
  if (!data) return
  if (!data.recognized_chars) {
    ElMessage.warning('标注已保存，至少填写一个手写字后可进入生成设置。')
    return
  }
  await router.push({ name: 'Preview', params: { id: projectId }, query: { source: sourceImage.value } })
}

async function saveChangesBeforeLeaving() {
  return !hasUnsavedChanges.value || Boolean(await saveCurrentAnnotations(false))
}

async function changeSource(event: Event) {
  const picker = event.target as HTMLSelectElement
  const filename = picker.value
  // Keep the visible selection in sync with the current canvas until the new photo is ready.
  picker.value = sourceImage.value
  if (editingDisabled.value || filename === sourceImage.value || !(await saveChangesBeforeLeaving())) return

  loading.value = true
  try {
    await loadSource(filename)
    await router.replace({ query: { ...route.query, source: filename } })
  } catch (err: any) {
    ElMessage.error('加载标注失败：' + getErrorMessage(err))
  } finally {
    loading.value = false
  }
}

async function openUpload() {
  if (editingDisabled.value || !(await saveChangesBeforeLeaving())) return
  await router.push({ name: 'Upload', params: { id: projectId }, query: { source: sourceImage.value || undefined } })
}

// Re-render when label position changes
watch(labelPos, () => renderCanvas())
watch([gridRuleColor, gridRowLayout], invalidateGridPreview)
watch(gridOnlyReview, () => renderCanvas())
watch([mode, gridOpen, gridPan], () => {
  if (canvasRef.value) canvasRef.value.style.cursor = panToolActive.value ? 'grab' : ''
})

onBeforeRouteLeave(async () => {
  if (!hasUnsavedChanges.value) return true
  try {
    await ElMessageBox.confirm('此照片的标注还有修改。离开后，这些修改将丢失。', '有未保存的标注', {
      type: 'warning', confirmButtonText: '放弃修改并离开', cancelButtonText: '继续编辑',
    })
    return true
  } catch {
    return false
  }
})

function onBeforeUnload(event: BeforeUnloadEvent) {
  if (!hasUnsavedChanges.value) return
  event.preventDefault()
  event.returnValue = ''
}

// --- Lifecycle ---
onMounted(async () => {
  resizeCanvas()
  window.addEventListener('resize', resizeCanvas)
  window.addEventListener('beforeunload', onBeforeUnload)
  document.addEventListener('keydown', handleKeydown)
  document.addEventListener('keyup', handleKeyup)
  if (canvasRef.value) {
    canvasObserver = new ResizeObserver(resizeCanvas)
    canvasObserver.observe(canvasRef.value)
  }

  try {
    const { data } = await getProject(projectId)
    project.value = data

    sourceImages.value = data.uploaded_filenames ?? []
    if (!sourceImages.value.length && data.uploaded_images > 0) {
      const { data: legacy } = await getCharacters(projectId)
      sourceImages.value = [...new Set(legacy.characters.map(character => character.source).filter(Boolean))]
    }

    await nextTick()
    if (sourceImages.value.length) {
      const filename = route.query.source
      await loadSource(typeof filename === 'string' && sourceImages.value.includes(filename) ? filename : sourceImages.value[0])
    } else {
      ElMessage.warning('请先上传手写图片')
    }
  } catch (err: any) {
    ElMessage.error('加载标注失败：' + getErrorMessage(err))
  } finally {
    loading.value = false
  }
})

onUnmounted(() => {
  gridRequest?.abort()
  gridRequest = null
  window.removeEventListener('resize', resizeCanvas)
  window.removeEventListener('beforeunload', onBeforeUnload)
  document.removeEventListener('keydown', handleKeydown)
  document.removeEventListener('keyup', handleKeyup)
  canvasObserver?.disconnect()
})

async function loadSource(filename: string) {
  const loadImage = new Promise<HTMLImageElement>((resolve, reject) => {
    const source = new window.Image()
    source.crossOrigin = 'anonymous'
    source.onload = () => resolve(source)
    source.onerror = () => reject(new Error('原图加载失败，请刷新后重试'))
    source.src = getSourceImageUrl(projectId, filename)
  })
  const [source, { data }] = await Promise.all([loadImage, getAnnotations(projectId, filename)])
  sourceImage.value = filename
  image = source
  imageW = source.naturalWidth
  imageH = source.naturalHeight
  boxes.value = []
  selectedBoxId.value = null
  zoomFit()
  applyAnnotations(data)
  imageReady.value = true
}
</script>

<style scoped>
.page {
  --editor-ink: var(--app-ink, #202a26);
  --editor-muted: var(--app-muted, #626f66);
  --editor-pine: var(--app-pine, #17473c);
  --editor-accent: var(--app-accent, #317763);
  --editor-border: var(--app-border, #e3e7df);
  --editor-surface: var(--app-surface, #fff);
  --editor-radius: 16px;
  position: fixed;
  inset: 0;
  display: flex;
  flex-direction: column;
  overflow: auto;
  background: var(--app-bg, #f5f5ef);
  color: var(--editor-ink);
}

.editor-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex: 0 0 auto;
  flex-wrap: wrap;
  gap: 12px 24px;
  padding: 17px clamp(16px, 2.4vw, 38px);
  background: var(--editor-surface);
  border-bottom: 1px solid var(--editor-border);
}

.editor-title,
.header-actions,
.document-toolbar,
.photo-tools,
.annotation-tools,
.scan-tools,
.zoom-tools,
.tool-group {
  display: flex;
  align-items: center;
}

.editor-title {
  gap: 19px;
  min-width: 0;
}

.editor-brand {
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  gap: 10px;
  font-size: 14px;
  font-weight: 700;
  text-decoration: none;
  color: var(--editor-pine);
}

.editor-brand .brand-mark {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: 10px;
  color: #fff;
  background: var(--editor-pine);
  font-size: 21px;
  font-family: KaiTi, 'Kaiti SC', STKaiti, 'Noto Serif CJK SC', serif;
}

.header-divider {
  width: 1px;
  height: 29px;
  background: var(--editor-border);
}

.project-heading {
  min-width: 0;
}

.project-heading h1,
.panel-heading h2 {
  margin: 0;
  color: var(--editor-ink);
  font-weight: 700;
  letter-spacing: -.025em;
}

.project-heading h1 {
  font-size: 21px;
  line-height: 1.2;
}

.project-heading p,
.panel-heading p {
  margin: 4px 0 0;
  overflow: hidden;
  color: var(--editor-muted);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.project-heading p {
  max-width: min(26vw, 340px);
}

.header-actions {
  gap: 9px;
  flex-wrap: wrap;
  font-size: 13px;
}

.header-actions .el-button + .el-button,
.scan-tools .el-button + .el-button,
.grid-actions .el-button + .el-button {
  margin-left: 0;
}

.save-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-right: 6px;
  color: var(--editor-accent);
}

.save-status.dirty { color: #795436; }

.editor-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr) clamp(285px, 24vw, 355px);
  align-items: stretch;
  flex: 1;
  gap: 16px;
  width: min(100%, 1780px);
  min-height: 420px;
  margin-inline: auto;
  padding: 16px clamp(12px, 2.4vw, 38px) 20px;
}

.editor-workspace.panel-collapsed {
  grid-template-columns: minmax(0, 1fr) 52px;
}

.editor-workspace:focus {
  outline: none;
}

.document,
.panel {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--editor-border);
  border-radius: var(--editor-radius);
  background: var(--editor-surface);
  box-shadow: 0 4px 16px rgba(45, 61, 49, .035);
}

.document-toolbar {
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--editor-border);
}

.photo-tools,
.annotation-tools,
.scan-tools {
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.photo-tools .el-button {
  padding-inline: 9px;
}

.annotation-tools {
  gap: 10px;
}

.source-field {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  color: var(--editor-accent);
}

.source-field .el-icon {
  flex-shrink: 0;
  font-size: 16px;
}

.source-picker {
  width: 100%;
  min-width: 0;
  min-height: 34px;
  padding: 5px 8px;
  border: 1px solid var(--editor-border);
  border-radius: 8px;
  background: #fff;
  color: var(--editor-ink);
  font: inherit;
  font-size: 13px;
  text-overflow: ellipsis;
}

.source-field .source-picker { width: clamp(120px, 13vw, 188px); }

.source-picker:disabled {
  opacity: .66;
  cursor: not-allowed;
}

.tool-group,
.area-actions {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  border: 1px solid #e7ebe4;
  border-radius: 10px;
  background: #f4f7f1;
}

.tool-button,
.zoom-button,
.panel-toggle,
.char-index,
.grid-result {
  color: var(--editor-ink);
  font: inherit;
  cursor: pointer;
}

.tool-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  min-height: 29px;
  padding: 4px 8px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  font-size: 13px;
  white-space: nowrap;
}

.tool-button[aria-pressed='true'] {
  border-color: #dce7dd;
  background: #fff;
  color: var(--editor-pine);
  box-shadow: 0 1px 2px rgba(23, 71, 60, .07);
  font-weight: 700;
}

.tool-button:disabled,
.zoom-button:disabled {
  opacity: .52;
  cursor: not-allowed;
}

.tool-button:hover:not(:disabled):not([aria-pressed='true']),
.zoom-button:hover:not(:disabled),
.panel-toggle:hover {
  background: #e8f1e8;
  color: var(--editor-pine);
}

.scan-tools {
  gap: 6px;
}

.scan-tools .el-button,
.settings-trigger {
  min-height: 34px;
  padding: 6px 10px;
}

.scan-tools .grid-trigger:not(.el-button--primary) {
  border-color: #c7ddd1;
  background: #eef6ef;
  color: var(--editor-pine);
}

.scan-count {
  margin-inline-start: 5px;
  color: var(--editor-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.settings-trigger {
  min-width: 34px;
}

.editor-settings,
.sensitivity-label {
  display: grid;
  gap: 8px;
  font-size: 13px;
}

.editor-settings { gap: 14px; }

.canvas-area {
  position: relative;
  flex: 1;
  min-height: 230px;
  overflow: hidden;
  background-color: #eeefe8;
  background-image: radial-gradient(#dce0d6 1px, transparent 1px);
  background-size: 18px 18px;
  isolation: isolate;
}

.canvas {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  touch-action: none;
}

.canvas-placeholder {
  position: absolute;
  inset: 0;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 12px;
  padding: 20px;
  color: var(--editor-muted);
  text-align: center;
  pointer-events: none;
}

.canvas-placeholder > .el-icon {
  color: var(--editor-accent);
  font-size: 26px;
}

.canvas-placeholder .el-button { pointer-events: auto; }

.canvas-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px 15px;
  min-height: 51px;
  padding: 8px 13px;
  border-top: 1px solid var(--editor-border);
  background: #fff;
}

.canvas-hint {
  margin: 0;
  color: var(--editor-ink);
  font-size: 12px;
  line-height: 1.55;
}

.hint-secondary { color: var(--editor-muted); }

.reopen-grid { padding-inline: 5px; }

.zoom-tools {
  gap: 3px;
  margin-left: auto;
}

.zoom-button {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--editor-border);
  border-radius: 8px;
  background: #fff;
  font-size: 15px;
}

.fit-button { margin-left: 5px; }

.zoom-label {
  min-width: 45px;
  color: var(--editor-muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  text-align: center;
}

.panel-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  flex: 0 0 auto;
  padding: 16px 16px 14px;
  border-bottom: 1px solid var(--editor-border);
}

.panel-heading {
  min-width: 0;
}

.panel-heading h2 {
  font-size: 18px;
}

.panel-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex-shrink: 0;
  min-width: 32px;
  min-height: 32px;
  padding: 5px 7px;
  border: 1px solid var(--editor-border);
  border-radius: 8px;
  background: #fff;
  color: var(--editor-pine);
  font-size: 16px;
}

.panel-toggle-text {
  display: none;
}

.panel-collapsed .panel-header {
  align-items: center;
  flex-direction: column;
  padding: 9px;
  border-bottom: 0;
}

.panel-collapsed .panel-toggle { order: -1; }

.panel-collapsed .panel-heading h2 {
  margin-top: 5px;
  font-size: 13px;
  letter-spacing: .12em;
  writing-mode: vertical-rl;
}

.collapsed-count {
  color: var(--editor-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.panel-content {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  color: var(--editor-ink);
  font-size: 13px;
  overscroll-behavior: contain;
}

.annotation-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 12px 13px;
  border-bottom: 1px solid var(--editor-border);
}

.annotation-counts span {
  padding: 5px 8px;
  border-radius: 7px;
  background: #f0f5ef;
  color: var(--editor-muted);
  font-size: 11px;
  white-space: nowrap;
}

.annotation-counts strong {
  font-variant-numeric: tabular-nums;
  color: var(--editor-pine);
}

.empty-hint {
  display: grid;
  justify-items: start;
  align-content: start;
  gap: 9px;
  margin: 17px 13px;
  padding: 17px 15px;
  border: 1px dashed #cad8cd;
  border-radius: 12px;
  background: #f6f8f2;
}

.empty-hint strong {
  color: var(--editor-pine);
  font-size: 14px;
}

.empty-hint p {
  margin: 0;
  color: var(--editor-muted);
  line-height: 1.6;
}

.empty-icon {
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 8px;
  background: #e4eee2;
  color: var(--editor-accent);
  font-size: 16px;
}

.char-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-height: 0;
  overflow-y: auto;
  padding: 9px;
}

.char-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
  padding: 5px 6px;
  border-radius: 9px;
  cursor: pointer;
}

.char-row:hover,
.char-row.active,
.grid-result:hover,
.grid-result.active {
  background: #eaf3ea;
}

.char-index {
  display: grid;
  place-items: center;
  width: 32px;
  height: 34px;
  flex-shrink: 0;
  padding: 0 2px;
  border: 0;
  border-radius: 7px;
  background: #edf2e9;
  color: #406554;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.char-row.active .char-index {
  background: var(--editor-pine);
  color: white;
}

.char-input :deep(.el-input__wrapper) {
  padding-inline: 7px;
}

.char-input :deep(.el-input__inner) {
  min-width: 0;
  text-align: center;
  font-size: 16px;
}

.char-conf {
  flex-shrink: 0;
  color: #296147;
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.char-conf.low { color: #8b4e26; }

.delete-box {
  flex-shrink: 0;
  min-width: 30px;
  min-height: 31px;
  padding: 5px;
  color: var(--editor-muted);
}

.delete-box:hover:not(.is-disabled) { color: #a5402e; }

.grid-settings,
.grid-results {
  display: grid;
  gap: 11px;
  flex: 0 0 auto;
  padding: 13px 14px;
  border-bottom: 1px solid var(--editor-border);
}

.settings-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
}

.settings-label,
.field-title {
  color: var(--editor-ink);
  font-size: 12px;
  font-weight: 650;
}

.settings-label {
  display: grid;
  gap: 5px;
}

.field-title { margin-bottom: 4px; }

.grid-note,
.grid-results p {
  margin: 0;
  line-height: 1.45;
}

.grid-note {
  color: var(--editor-muted);
  font-size: 12px;
}

.area-actions + .grid-note { margin-top: 6px; }

.grid-error {
  margin: 0;
  padding: 8px;
  border-radius: 7px;
  background: #fff3e8;
  color: #873e21;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.grid-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.grid-actions .el-button { padding-inline: 10px; }

.result-separator {
  margin-inline: 6px;
  color: var(--editor-muted);
}

.review-filter {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
}

.review-filter input { accent-color: var(--editor-accent); }

.grid-list {
  flex: 1 1 auto;
  min-height: 75px;
  overflow-y: auto;
  padding: 6px;
}

.grid-result {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto minmax(58px, auto);
  align-items: center;
  gap: 5px;
  width: 100%;
  min-height: 31px;
  padding: 5px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  text-align: left;
}

.grid-result span {
  color: var(--editor-muted);
  font-size: 11px;
}

.grid-result.review strong { color: #905020; }

.grid-apply {
  flex: 0 0 auto;
  padding: 10px 12px;
  border-top: 1px solid var(--editor-border);
}

.tool-button:focus-visible,
.zoom-button:focus-visible,
.char-index:focus-visible,
.panel-toggle:focus-visible,
.source-picker:focus-visible,
.grid-result:focus-visible {
  outline: 2px solid var(--editor-accent);
  outline-offset: 2px;
}

@media (max-width: 899px) {
  .editor-workspace,
  .editor-workspace.panel-collapsed {
    grid-template-columns: minmax(0, 1fr);
    align-content: start;
    gap: 10px;
  }

  .document { min-height: 350px; }
  .canvas-area { min-height: max(255px, 43dvh); }
  .panel-content { max-height: 60dvh; }

  .panel-collapsed .panel-header {
    flex-direction: row;
    justify-content: flex-start;
    padding: 9px 12px;
  }

  .panel-collapsed .panel-toggle {
    order: 0;
    margin-left: auto;
  }

  .panel-collapsed .panel-heading h2 {
    margin-top: 0;
    font-size: 15px;
    letter-spacing: normal;
    writing-mode: initial;
  }

  .panel-toggle-text {
    display: inline;
    font-size: 12px;
  }
}

@media (max-width: 540px) {
  .editor-header {
    gap: 8px;
    padding: 11px 12px;
  }

  .editor-title { gap: 9px; }
  .header-divider { height: 25px; }
  .editor-brand .brand-mark { width: 32px; height: 32px; }
  .brand-wordmark { display: none; }
  .project-heading h1 { font-size: 18px; }
  .project-heading p { max-width: 30vw; }
  .header-actions { gap: 5px; }
  .header-actions .el-button { padding-inline: 7px; }
  .save-status { flex: 1 0 100%; margin-right: 0; font-size: 11px; }
  .editor-workspace { padding: 9px; }
  .document-toolbar { padding: 8px; }
  .document-toolbar,
  .annotation-tools { gap: 7px; }
  .tool-button,
  .scan-tools .el-button { padding-inline: 6px; }
  .hint-secondary { display: none; }
  .canvas-footer { padding: 7px 8px; }
}

@media (prefers-reduced-motion: reduce) {
  * { scroll-behavior: auto; }
}
</style>
