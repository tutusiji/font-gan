<template>
  <div class="page" @wheel.prevent="onWheel">
    <!-- Full-screen canvas -->
    <canvas
      ref="canvasRef"
      class="canvas"
      @mousedown="onMouseDown"
      @mousemove="onMouseMove"
      @mouseup="onMouseUp"
      @mouseleave="onMouseUp"
      @contextmenu.prevent
    ></canvas>

    <!-- Floating toolbar -->
    <div class="toolbar">
      <div class="tb-left">
        <span class="tb-title">文字标注</span>
        <el-tag v-if="project" size="small" type="info">{{ project.name }}</el-tag>
      </div>
      <div class="tb-center">
        <el-radio-group v-model="mode" size="small">
          <el-radio-button value="select">选择</el-radio-button>
          <el-radio-button value="draw">画框</el-radio-button>
        </el-radio-group>
        <el-button-group size="small" style="margin-left: 12px;">
          <el-button @click="zoomIn">+</el-button>
          <el-button @click="zoomFit">适配</el-button>
          <el-button @click="zoomOut">-</el-button>
        </el-button-group>
        <span class="zoom-label">{{ Math.round(zoom * 100) }}%</span>
      </div>
      <div class="tb-right">
        <div class="sensitivity-group">
          <span class="sens-label">精度</span>
          <el-slider
            v-model="sensitivity"
            :min="1"
            :max="10"
            :step="1"
            :show-tooltip="true"
            style="width: 100px;"
          />
          <span class="sens-value">{{ sensitivity }}</span>
        </div>
        <el-radio-group v-model="labelPos" size="small" style="margin-left: 8px;">
          <el-radio-button value="right">右</el-radio-button>
          <el-radio-button value="bottom">下</el-radio-button>
          <el-radio-button value="top">上</el-radio-button>
          <el-radio-button value="left">左</el-radio-button>
        </el-radio-group>
        <el-button size="small" :loading="detecting" @click="autoDetect">
          一键标注
        </el-button>
        <el-button type="danger" size="small" :disabled="!boxes.length" @click="recognizeAll">
          识别文字 ({{ boxes.length }})
        </el-button>
        <el-button type="success" size="small" :disabled="!boxes.some(b => b.text)" @click="confirmAndNext">
          确认并生成
        </el-button>
      </div>
    </div>

    <!-- Floating hint bar -->
    <div class="hint-bar">
      <span v-if="mode === 'draw'">左键拖拽画框 | 滚轮缩放 | 右键/中键拖拽平移 | 点击"一键标注"自动标记单字</span>
      <span v-else>左键选中/拖拽 | 边角拖拽缩放 | Delete 删除 | 滚轮缩放 | 右键/中键平移</span>
    </div>

    <!-- Floating right panel (collapsible) -->
    <div class="panel" :class="{ collapsed: panelCollapsed }">
      <div class="panel-toggle" @click="panelCollapsed = !panelCollapsed">
        <span>{{ panelCollapsed ? '◀' : '▶' }}</span>
        <span v-if="panelCollapsed" class="toggle-badge">{{ boxes.filter(b => b.text).length }}/{{ boxes.length }}</span>
      </div>
      <div v-show="!panelCollapsed" class="panel-body" @wheel.stop>
        <div class="panel-header">
          <span>识别结果</span>
          <el-tag size="small">{{ boxes.filter(b => b.text).length }}/{{ boxes.length }}</el-tag>
        </div>

        <div v-if="!boxes.length" class="empty-hint">
          在图片上画框标注文字区域<br>然后点击"识别文字"
        </div>

        <div class="char-list" @wheel.stop>
          <div
            v-for="(box, idx) in boxes"
            :key="box.id"
            class="char-row"
            :class="{ active: selectedBoxId === box.id }"
            @click="selectBox(box.id)"
          >
            <span class="char-index">{{ idx + 1 }}</span>
            <el-input
              v-model="box.text"
              size="small"
              placeholder="未识别"
              class="char-input"
              @change="renderCanvas"
              @click.stop
            />
            <span v-if="box.confidence > 0" class="char-conf" :class="box.confidence > 0.8 ? 'high' : 'low'">
              {{ Math.round(box.confidence * 100) }}%
            </span>
            <el-button text size="small" type="danger" @click.stop="removeBox(box.id)">
              <el-icon><Delete /></el-icon>
            </el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Delete } from '@element-plus/icons-vue'
import {
  getProject, getCharacters, recognizeBatch, detectText,
  getSourceImageUrl, type Project, type BBox as ApiBBox,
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

const project = ref<Project | null>(null)
const sourceImage = ref('')
const mode = ref<'select' | 'draw'>('draw')
const boxes = ref<Box[]>([])
const selectedBoxId = ref<number | null>(null)
const panelCollapsed = ref(false)
const detecting = ref(false)
const sensitivity = ref(5)
const labelPos = ref<'right' | 'left' | 'top' | 'bottom'>('right')

const canvasRef = ref<HTMLCanvasElement | null>(null)

let imageW = 0
let imageH = 0
let image: HTMLImageElement | null = null
let boxIdCounter = 0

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

function imgToScreenLen(len: number): number {
  return len * zoom.value
}

// --- Helpers ---
function dist(x1: number, y1: number, x2: number, y2: number) {
  return Math.sqrt((x1 - x2) ** 2 + (y1 - y2) ** 2)
}

function nextId() { return ++boxIdCounter }

function selectBox(id: number) {
  selectedBoxId.value = id
  renderCanvas()
}

function removeBox(id: number) {
  boxes.value = boxes.value.filter(b => b.id !== id)
  if (selectedBoxId.value === id) selectedBoxId.value = null
  renderCanvas()
}

// --- Zoom/Pan ---
function zoomIn() { setZoom(zoom.value * 1.3) }
function zoomOut() { setZoom(zoom.value / 1.3) }

function zoomFit() {
  if (!canvasRef.value || !image) return
  const cw = canvasRef.value.width
  const ch = canvasRef.value.height
  const scaleX = cw / imageW
  const scaleY = ch / imageH
  const newZoom = Math.min(scaleX, scaleY) * 0.95
  zoom.value = newZoom
  panX.value = (cw - imageW * newZoom) / 2
  panY.value = (ch - imageH * newZoom) / 2
  renderCanvas()
}

function setZoom(newZoom: number, centerX?: number, centerY?: number) {
  const canvas = canvasRef.value
  if (!canvas) return
  const cx = centerX ?? canvas.width / 2
  const cy = centerY ?? canvas.height / 2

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
  if (!canvasRef.value) return
  const canvas = canvasRef.value
  canvas.width = window.innerWidth
  canvas.height = window.innerHeight
}

function renderCanvas() {
  const canvas = canvasRef.value
  if (!canvas || !image) return

  const ctx = canvas.getContext('2d')!
  const cw = canvas.width
  const ch = canvas.height

  ctx.clearRect(0, 0, cw, ch)

  // Checkerboard background
  ctx.fillStyle = '#2d2d2d'
  ctx.fillRect(0, 0, cw, ch)

  ctx.save()
  ctx.translate(panX.value, panY.value)
  ctx.scale(zoom.value, zoom.value)

  // Image shadow
  ctx.shadowColor = 'rgba(0,0,0,0.4)'
  ctx.shadowBlur = 20 / zoom.value
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, imageW, imageH)
  ctx.shadowBlur = 0

  // Draw image
  ctx.drawImage(image, 0, 0, imageW, imageH)

  // Draw boxes (in image coordinates)
  const lineWidth = Math.max(1, 2 / zoom.value)
  const handleSize = Math.max(2, HANDLE_PX / zoom.value)

  for (let idx = 0; idx < boxes.value.length; idx++) {
    const box = boxes.value[idx]
    const isSelected = box.id === selectedBoxId.value

    // Fill
    ctx.fillStyle = isSelected ? 'rgba(255, 0, 0, 0.18)' : 'rgba(255, 0, 0, 0.08)'
    ctx.fillRect(box.x, box.y, box.w, box.h)

    // Border
    ctx.strokeStyle = isSelected ? '#ff0000' : 'rgba(255, 60, 60, 0.75)'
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

    ctx.fillStyle = '#ff0000'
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
      ctx.fillStyle = '#e63946'
      ctx.fillText(box.text, lx, ly)
    }

    // Resize handles
    if (isSelected) {
      ctx.fillStyle = '#ff0000'
      for (const [, hx, hy] of getHandles(box)) {
        ctx.fillRect(hx - handleSize / 2, hy - handleSize / 2, handleSize, handleSize)
      }
    }
  }

  ctx.restore()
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

function onMouseDown(e: MouseEvent) {
  if (!canvasRef.value) return
  const [sx, sy] = getScreenPos(e)
  const [imgX, imgY] = screenToImg(sx, sy)

  // Middle button or right button = pan
  if (e.button === 1 || e.button === 2) {
    isPanning = true
    panStartX = e.clientX
    panStartY = e.clientY
    panStartPanX = panX.value
    panStartPanY = panY.value
    canvasRef.value.style.cursor = 'grabbing'
    return
  }

  if (e.button !== 0) return

  // Space + left click = pan
  if (spaceHeld) {
    isPanning = true
    panStartX = e.clientX
    panStartY = e.clientY
    panStartPanX = panX.value
    panStartPanY = panY.value
    canvasRef.value.style.cursor = 'grabbing'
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
    isDrawing = true
    drawStartImgX = imgX
    drawStartImgY = imgY
  }
}

function onMouseMove(e: MouseEvent) {
  if (!canvasRef.value) return
  const [sx, sy] = getScreenPos(e)
  const [imgX, imgY] = screenToImg(sx, sy)

  // Panning
  if (isPanning) {
    panX.value = panStartPanX + (e.clientX - panStartX)
    panY.value = panStartPanY + (e.clientY - panStartY)
    renderCanvas()
    return
  }

  // Drawing
  if (isDrawing) {
    renderCanvas()
    const ctx = canvasRef.value.getContext('2d')!
    const [x1, y1] = imgToScreen(Math.min(drawStartImgX, imgX), Math.min(drawStartImgY, imgY))
    const w = Math.abs(imgX - drawStartImgX) * zoom.value
    const h = Math.abs(imgY - drawStartImgY) * zoom.value
    ctx.strokeStyle = '#ff0000'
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
      box.x = imgX - dragOffsetX
      box.y = imgY - dragOffsetY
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

function onMouseUp(e: MouseEvent) {
  if (isPanning) {
    isPanning = false
    if (canvasRef.value) {
      canvasRef.value.style.cursor = mode.value === 'draw' ? 'crosshair' : 'default'
    }
    return
  }

  if (isDrawing && canvasRef.value) {
    const [sx, sy] = getScreenPos(e)
    const [imgX, imgY] = screenToImg(sx, sy)

    const x = Math.min(drawStartImgX, imgX)
    const y = Math.min(drawStartImgY, imgY)
    const w = Math.abs(imgX - drawStartImgX)
    const h = Math.abs(imgY - drawStartImgY)

    if (w > 3 && h > 3) {
      boxes.value.push({
        id: nextId(),
        x: Math.round(x),
        y: Math.round(y),
        w: Math.round(w),
        h: Math.round(h),
        text: '',
        confidence: 0,
      })
      selectedBoxId.value = boxes.value[boxes.value.length - 1].id
    }
    isDrawing = false
    renderCanvas()
  }
  isDragging = false
  isResizing = false
  resizeHandle = ''
}

function resizeBox(box: Box, imgX: number, imgY: number) {
  const minX = box.x
  const minY = box.y
  const maxX = box.x + box.w
  const maxY = box.y + box.h

  switch (resizeHandle) {
    case 'br':
      box.w = Math.max(5, imgX - box.x); box.h = Math.max(5, imgY - box.y); break
    case 'bl':
      box.w = Math.max(5, maxX - imgX); box.x = Math.min(imgX, maxX - 5); box.h = Math.max(5, imgY - box.y); break
    case 'tr':
      box.w = Math.max(5, imgX - box.x); box.h = Math.max(5, maxY - imgY); box.y = Math.min(imgY, maxY - 5); break
    case 'tl':
      box.w = Math.max(5, maxX - imgX); box.h = Math.max(5, maxY - imgY); box.x = Math.min(imgX, maxX - 5); box.y = Math.min(imgY, maxY - 5); break
    case 'tm':
      box.h = Math.max(5, maxY - imgY); box.y = Math.min(imgY, maxY - 5); break
    case 'bm':
      box.h = Math.max(5, imgY - box.y); break
    case 'ml':
      box.w = Math.max(5, maxX - imgX); box.x = Math.min(imgX, maxX - 5); break
    case 'mr':
      box.w = Math.max(5, imgX - box.x); break
  }
}

// --- Keyboard ---
let spaceHeld = false

function handleKeydown(e: KeyboardEvent) {
  if (e.code === 'Space' && !spaceHeld) {
    spaceHeld = true
    if (canvasRef.value && !isPanning) canvasRef.value.style.cursor = 'grab'
  }
  if (e.key === 'Delete' && selectedBoxId.value && !(e.target as HTMLElement).matches('input, textarea')) {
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
      canvasRef.value.style.cursor = mode.value === 'draw' ? 'crosshair' : 'default'
    }
  }
}

// --- Auto detect ---
async function autoDetect() {
  if (!sourceImage.value) return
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
    ElMessage.error('检测失败：' + (err.response?.data?.detail || err.message))
  } finally {
    detecting.value = false
  }
}

// --- Recognition ---
async function recognizeAll() {
  if (!boxes.value.length || !sourceImage.value) return

  const apiBoxes: ApiBBox[] = boxes.value.map(b => ({
    x: Math.round(b.x), y: Math.round(b.y),
    w: Math.round(b.w), h: Math.round(b.h),
  }))

  try {
    const { data } = await recognizeBatch(projectId, sourceImage.value, apiBoxes)
    data.results.forEach((res, i) => {
      if (i < boxes.value.length) {
        boxes.value[i].text = res.char
        boxes.value[i].confidence = res.confidence
      }
    })
    renderCanvas()
    ElMessage.success(`识别完成，${data.results.filter(r => r.char).length} 个字符`)
  } catch (err: any) {
    ElMessage.error('识别失败：' + (err.response?.data?.detail || err.message))
  }
}

function confirmAndNext() {
  const chars = boxes.value.filter(b => b.text).map(b => b.text)
  if (!chars.length) { ElMessage.warning('没有识别到文字'); return }
  router.push(`/project/${projectId}/preview`)
}

// Re-render when label position changes
watch(labelPos, () => renderCanvas())

// --- Lifecycle ---
onMounted(async () => {
  resizeCanvas()
  window.addEventListener('resize', resizeCanvas)
  document.addEventListener('keydown', handleKeydown)
  document.addEventListener('keyup', handleKeyup)

  try {
    const { data } = await getProject(projectId)
    project.value = data

    if (data.uploaded_filenames?.length > 0) {
      sourceImage.value = data.uploaded_filenames[0]
    } else if (data.uploaded_images > 0) {
      try {
        const { data: cd } = await getCharacters(projectId)
        if (cd.characters.length > 0 && cd.characters[0].source) {
          sourceImage.value = cd.characters[0].source
        }
      } catch {}
    }

    await nextTick()
    if (sourceImage.value) loadImage()
  } catch {
    ElMessage.error('项目不存在')
  }
})

onUnmounted(() => {
  window.removeEventListener('resize', resizeCanvas)
  document.removeEventListener('keydown', handleKeydown)
  document.removeEventListener('keyup', handleKeyup)
})

function loadImage() {
  if (!sourceImage.value || !canvasRef.value) return

  image = new window.Image()
  image.crossOrigin = 'anonymous'
  image.onload = () => {
    imageW = image!.naturalWidth
    imageH = image!.naturalHeight
    zoomFit()
    loadExistingBoxes()
  }
  image.src = getSourceImageUrl(projectId, sourceImage.value)
}

async function loadExistingBoxes() {
  try {
    const { data } = await getCharacters(projectId)
    for (const c of data.characters) {
      if (c.bbox) {
        boxes.value.push({
          id: nextId(),
          x: c.bbox[0], y: c.bbox[1], w: c.bbox[2], h: c.bbox[3],
          text: c.char, confidence: c.confidence,
        })
      }
    }
    renderCanvas()
  } catch {}
}
</script>

<style scoped>
.page {
  position: fixed;
  inset: 0;
  overflow: hidden;
  background: #1a1a1a;
}

.canvas {
  display: block;
  width: 100%;
  height: 100%;
}

/* Floating toolbar */
.toolbar {
  width:1200px;
  position: fixed;
  top: 12px;
  left: 50%;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 16px;
  background: rgba(30, 30, 30, 0.92);
  backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  padding: 8px 20px;
  z-index: 100;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.5);
}

.tb-left, .tb-center, .tb-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.tb-title {
  color: #fff;
  font-size: 15px;
  font-weight: 600;
  white-space: nowrap;
}

.zoom-label {
  color: #aaa;
  font-size: 12px;
  min-width: 40px;
  text-align: center;
}

.sensitivity-group {
  display: flex;
  align-items: center;
  gap: 6px;
}

.sens-label {
  color: #aaa;
  font-size: 12px;
  white-space: nowrap;
}

.sens-value {
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  min-width: 16px;
  text-align: center;
}

.sensitivity-group :deep(.el-slider__runway) {
  background: rgba(255, 255, 255, 0.15);
}

.sensitivity-group :deep(.el-slider__bar) {
  background: #409eff;
}

.sensitivity-group :deep(.el-slider__button) {
  border-color: #409eff;
  width: 14px;
  height: 14px;
}

/* Hint bar */
.hint-bar {
  position: fixed;
  bottom: 12px;
  left: 50%;
  transform: translateX(-50%);
  background: rgba(30, 30, 30, 0.85);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 8px;
  padding: 6px 16px;
  z-index: 100;
}

.hint-bar span {
  color: #999;
  font-size: 12px;
}

/* Right panel */
.panel {
  position: fixed;
  top: 60px;
  right: 0;
  bottom: 40px;
  width: 340px;
  display: flex;
  z-index: 100;
  transition: transform 0.25s ease;
}

.panel.collapsed {
  transform: translateX(300px);
}

.panel-toggle {
  width: 32px;
  background: rgba(30, 30, 30, 0.92);
  backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-right: none;
  border-radius: 8px 0 0 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  color: #aaa;
  font-size: 14px;
  gap: 8px;
  flex-shrink: 0;
}

.panel-toggle:hover {
  background: rgba(50, 50, 50, 0.95);
  color: #fff;
}

.toggle-badge {
  font-size: 10px;
  background: #409eff;
  color: #fff;
  padding: 1px 5px;
  border-radius: 8px;
  writing-mode: vertical-rl;
}

.panel-body {
  flex: 1;
  background: rgba(30, 30, 30, 0.92);
  backdrop-filter: blur(12px);
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-right: none;
  border-radius: 8px 0 0 8px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 14px 8px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.06);
  color: #fff;
  font-size: 14px;
  font-weight: 600;
}

.empty-hint {
  color: #666;
  text-align: center;
  padding: 40px 16px;
  font-size: 13px;
  line-height: 1.8;
}

.char-list {
  flex: 1;
  overflow-y: auto;
  padding: 6px;
}

.char-list::-webkit-scrollbar {
  width: 5px;
}

.char-list::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.15);
  border-radius: 3px;
}

.char-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border-radius: 6px;
  margin-bottom: 2px;
  cursor: pointer;
  transition: background 0.12s;
}

.char-row:hover {
  background: rgba(255, 255, 255, 0.06);
}

.char-row.active {
  background: rgba(64, 158, 255, 0.15);
}

.char-index {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: #409eff;
  color: white;
  font-size: 11px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.char-input {
  flex: 1;
}

.char-input :deep(.el-input__wrapper) {
  background: rgba(255, 255, 255, 0.06);
  box-shadow: none;
}

.char-input :deep(.el-input__inner) {
  font-size: 18px;
  font-weight: 600;
  text-align: center;
  color: #fff;
  height: 30px;
}

.char-input :deep(.el-input__inner::placeholder) {
  color: #555;
}

.char-conf {
  font-size: 10px;
  padding: 1px 4px;
  border-radius: 3px;
  flex-shrink: 0;
}

.char-conf.high { color: #67c23a; background: rgba(103, 194, 58, 0.15); }
.char-conf.low { color: #e6a23c; background: rgba(230, 162, 60, 0.15); }
</style>
