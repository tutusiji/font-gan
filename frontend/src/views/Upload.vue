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
          上传并开始标注 ({{ fileList.length }} 张照片)
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getProject, uploadImages, type Project } from '../api'

const route = useRoute()
const router = useRouter()
const projectId = route.params.id as string

const project = ref<Project | null>(null)
const fileList = ref<File[]>([])
const uploading = ref(false)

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
    await uploadImages(projectId, fileList.value, true)
    ElMessage.success('图片上传成功，请在标注页面画框识别文字')
    fileList.value = []
    router.push(`/project/${projectId}/characters`)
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
</style>
