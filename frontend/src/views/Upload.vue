<template>
  <div class="upload-page">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>上传手写照片</span>
          <el-tag v-if="project" type="info">{{ project.name }}</el-tag>
        </div>
      </template>

      <el-alert
        type="info"
        :closable="false"
        style="margin-bottom: 20px;"
      >
        <template #title>
          <div>
            <strong>上传建议：</strong>
            <ul style="margin: 8px 0 0 20px;">
              <li>支持田字格/米字格纸张，也支持普通白纸自由书写</li>
              <li>照片清晰，光线均匀，文字完整</li>
              <li>建议包含 200-500 个常用汉字</li>
              <li>可多次上传补充不同照片</li>
            </ul>
          </div>
        </template>
      </el-alert>

      <el-upload
        class="upload-area"
        drag
        multiple
        :auto-upload="false"
        :file-list="fileList"
        :on-change="handleFileChange"
        :on-remove="handleFileRemove"
        accept="image/*"
      >
        <el-icon class="el-icon--upload"><i class="el-icon-upload"></i></el-icon>
        <div class="el-upload__text">
          拖拽照片到此处，或 <em>点击上传</em>
        </div>
        <template #tip>
          <div class="el-upload__tip">支持 JPG、PNG 格式</div>
        </template>
      </el-upload>

      <div class="actions">
        <el-button
          type="primary"
          size="large"
          :loading="uploading"
          :disabled="fileList.length === 0"
          @click="handleUpload"
        >
          开始识别 ({{ fileList.length }} 张照片)
        </el-button>
      </div>
    </el-card>

    <!-- Upload results -->
    <el-card v-if="results.length > 0" style="margin-top: 20px;">
      <template #header>
        <div class="card-header">
          <span>识别结果</span>
          <el-tag type="success">共识别 {{ totalChars }} 个字符</el-tag>
        </div>
      </template>

      <div v-for="result in results" :key="result.filename" class="result-item">
        <h4>{{ result.filename }}</h4>
        <p>检测到 {{ result.characters_found }} 个字符</p>
        <div class="char-tags">
          <el-tag
            v-for="c in result.characters.slice(0, 50)"
            :key="c.char"
            size="small"
            :type="c.confidence > 0.8 ? 'success' : c.confidence > 0.5 ? 'warning' : 'danger'"
          >
            {{ c.char }}
          </el-tag>
          <el-tag v-if="result.characters.length > 50" size="small" type="info">
            +{{ result.characters.length - 50 }} 更多
          </el-tag>
        </div>
      </div>

      <div class="actions" style="margin-top: 20px;">
        <el-button @click="$router.push(`/project/${projectId}/characters`)">
          查看并修正识别结果
        </el-button>
        <el-button type="primary" @click="$router.push(`/project/${projectId}/preview`)">
          直接生成预览字体
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getProject, uploadImages, type Project, type UploadResult } from '../api'

const route = useRoute()
const projectId = route.params.id as string

const project = ref<Project | null>(null)
const fileList = ref<File[]>([])
const uploading = ref(false)
const results = ref<UploadResult[]>([])

const totalChars = computed(() =>
  results.value.reduce((sum, r) => sum + r.unique_characters, 0)
)

onMounted(async () => {
  try {
    const { data } = await getProject(projectId)
    project.value = data
  } catch {
    ElMessage.error('项目不存在')
  }
})

const handleFileChange = (file: any) => {
  fileList.value.push(file.raw)
}

const handleFileRemove = (file: any) => {
  const idx = fileList.value.indexOf(file.raw)
  if (idx >= 0) fileList.value.splice(idx, 1)
}

const handleUpload = async () => {
  if (fileList.value.length === 0) return

  uploading.value = true
  try {
    const { data } = await uploadImages(projectId, fileList.value)
    results.value = data
    ElMessage.success(`成功识别 ${totalChars.value} 个字符`)
    fileList.value = []
  } catch (err: any) {
    ElMessage.error(err.response?.data?.detail || '上传失败')
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.upload-area {
  width: 100%;
}

.actions {
  text-align: center;
  margin-top: 20px;
}

.result-item {
  padding: 12px 0;
  border-bottom: 1px solid #eee;
}

.result-item:last-child {
  border-bottom: none;
}

.result-item h4 {
  margin-bottom: 4px;
  color: #333;
}

.char-tags {
  margin-top: 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
</style>
