<template>
  <div class="home">
    <el-card class="create-card">
      <template #header>
        <div class="card-header">
          <span>创建字体项目</span>
        </div>
      </template>
      <el-form @submit.prevent="handleCreate">
        <el-form-item label="项目名称">
          <el-input
            v-model="projectName"
            placeholder="例如：我的手写字体"
            size="large"
          />
        </el-form-item>
        <el-form-item>
          <el-button
            type="primary"
            size="large"
            :loading="creating"
            @click="handleCreate"
          >
            创建项目
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card class="info-card" style="margin-top: 24px;">
      <template #header>
        <div class="card-header">
          <span>使用流程</span>
        </div>
      </template>
      <el-steps :active="0" align-center>
        <el-step title="创建项目" description="输入项目名称" />
        <el-step title="上传照片" description="上传手写文字照片" />
        <el-step title="检查识别" description="确认识别的字符是否正确" />
        <el-step title="预览字体" description="生成300字预览字体" />
        <el-step title="下载字体" description="生成完整6763字TTF字体包" />
      </el-steps>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { createProject } from '../api'

const router = useRouter()
const projectName = ref('')
const creating = ref(false)

const handleCreate = async () => {
  if (!projectName.value.trim()) {
    ElMessage.warning('请输入项目名称')
    return
  }

  creating.value = true
  try {
    const { data } = await createProject(projectName.value.trim())
    ElMessage.success('项目创建成功')
    router.push(`/project/${data.id}/upload`)
  } catch (err: any) {
    ElMessage.error(err.response?.data?.detail || '创建失败')
  } finally {
    creating.value = false
  }
}
</script>

<style scoped>
.home {
  max-width: 800px;
  margin: 0 auto;
}

.card-header {
  font-size: 18px;
  font-weight: 600;
}
</style>
