<template>
  <div class="preview-page">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>训练模型 & 生成字体</span>
          <el-tag v-if="project">{{ project.name }}</el-tag>
        </div>
      </template>

      <el-alert type="info" :closable="false" style="margin-bottom: 20px;">
        <template #title>
          <div>
            <strong>流程说明：</strong> 系统会先用你上传的手写字训练一个专属模型（约 30-60 分钟），然后生成完整字体。
            <br>已识别 <strong>{{ project?.recognized_chars || 0 }}</strong> 个字符作为训练样本。
          </div>
        </template>
      </el-alert>

      <el-form label-width="120px" style="max-width: 600px;">
        <el-form-item label="生成模式">
          <el-radio-group v-model="mode">
            <el-radio value="preview">预览 (300字，约30分钟)</el-radio>
            <el-radio value="full">完整 (6763字，约60分钟)</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item label="训练参数">
          <el-collapse>
            <el-collapse-item title="高级参数（可调整训练时长和质量）">
              <el-form-item label="VQ-VAE 轮次">
                <el-input-number v-model="vqvaeEpochs" :min="10" :max="500" :step="10" />
                <span class="param-hint">默认 100，减少可加快训练</span>
              </el-form-item>
              <el-form-item label="LDM 轮次">
                <el-input-number v-model="ldmEpochs" :min="50" :max="1000" :step="25" />
                <span class="param-hint">默认 250，减少可加快训练</span>
              </el-form-item>
              <el-form-item label="Batch Size">
                <el-input-number v-model="batchSize" :min="1" :max="16" :step="1" />
                <span class="param-hint">RTX 2080 建议 4-8</span>
              </el-form-item>
            </el-collapse-item>
          </el-collapse>
        </el-form-item>

        <el-form-item>
          <el-button
            type="primary"
            size="large"
            :loading="generating"
            :disabled="(project?.recognized_chars || 0) < 10"
            @click="handleGenerate"
          >
            {{ generating ? '训练中...' : '开始训练 & 生成' }}
          </el-button>
        </el-form-item>
      </el-form>

      <!-- Progress -->
      <div v-if="generating" style="margin: 20px 0;">
        <el-progress
          :percentage="Math.round(progress * 100)"
          :status="progress >= 1 ? 'success' : undefined"
        />
        <p class="status-message">{{ statusMessage }}</p>
      </div>
    </el-card>

    <!-- Preview result -->
    <el-card v-if="fontReady" style="margin-top: 20px;">
      <template #header>
        <div class="card-header">
          <span>字体预览</span>
          <el-button type="primary" @click="$router.push(`/project/${projectId}/download`)">
            下载字体
          </el-button>
        </div>
      </template>

      <div class="preview-controls">
        <el-input
          v-model="previewText"
          placeholder="输入预览文字"
          size="large"
        />
      </div>

      <div class="preview-frame">
        <iframe
          :src="previewUrl"
          frameborder="0"
          width="100%"
          height="400"
        ></iframe>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getProject, generateFont, getPreviewUrl, type Project } from '../api'

const route = useRoute()
const projectId = route.params.id as string

const project = ref<Project | null>(null)
const mode = ref('preview')
const vqvaeEpochs = ref(100)
const ldmEpochs = ref(250)
const batchSize = ref(8)
const generating = ref(false)
const progress = ref(0)
const statusMessage = ref('')
const fontReady = ref(false)
const previewText = ref('天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏')

let pollTimer: number | null = null

const previewUrl = computed(() =>
  fontReady.value ? getPreviewUrl(projectId, previewText.value) : ''
)

onMounted(async () => {
  try {
    const { data } = await getProject(projectId)
    project.value = data
    fontReady.value = data.font_ready
  } catch {
    ElMessage.error('项目不存在')
  }
})

onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})

const pollStatus = () => {
  pollTimer = window.setInterval(async () => {
    try {
      const { data } = await getProject(projectId)
      progress.value = data.progress
      statusMessage.value = data.message
      project.value = data

      if (data.status === 'completed') {
        generating.value = false
        fontReady.value = data.font_ready
        if (pollTimer) clearInterval(pollTimer)
        ElMessage.success('字体生成完成！')
      } else if (data.status === 'failed') {
        generating.value = false
        if (pollTimer) clearInterval(pollTimer)
        ElMessage.error('生成失败：' + data.message)
      }
    } catch {
      // ignore
    }
  }, 2000)
}

const handleGenerate = async () => {
  generating.value = true
  progress.value = 0
  statusMessage.value = '准备训练数据...'

  try {
    await generateFont(projectId, mode.value, vqvaeEpochs.value, ldmEpochs.value, batchSize.value)
    pollStatus()
  } catch (err: any) {
    generating.value = false
    ElMessage.error(err.response?.data?.detail || '生成失败')
  }
}
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.status-message {
  text-align: center;
  color: #666;
  margin: 8px 0;
  font-size: 14px;
}

.param-hint {
  margin-left: 12px;
  color: #999;
  font-size: 12px;
}

.preview-controls {
  margin-bottom: 16px;
}

.preview-frame {
  border: 1px solid #e4e7ed;
  border-radius: 8px;
  overflow: hidden;
}
</style>
