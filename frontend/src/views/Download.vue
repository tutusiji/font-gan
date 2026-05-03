<template>
  <div class="download-page">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>下载字体</span>
          <el-tag v-if="project" type="success">{{ project.name }}</el-tag>
        </div>
      </template>

      <div v-if="project" class="project-info">
        <el-descriptions :column="2" border>
          <el-descriptions-item label="项目名称">{{ project.name }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="project.status === 'completed' ? 'success' : 'info'">
              {{ statusText }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="已识别字符">{{ project.recognized_chars }}</el-descriptions-item>
          <el-descriptions-item label="已生成字符">{{ project.generated_chars }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <div v-if="project?.font_ready">
        <el-result
          icon="success"
          title="字体已生成"
          sub-title="您的手写字体已准备就绪，可以预览和下载"
        >
          <template #extra>
            <el-button type="primary" size="large" @click="downloadFont">
              下载 TTF 字体文件
            </el-button>
            <el-button size="large" @click="$router.push(`/project/${projectId}/preview`)">
              返回训练页面
            </el-button>
          </template>
        </el-result>

        <!-- Font preview -->
        <el-card style="margin-top: 20px;">
          <template #header>
            <span>字体预览</span>
          </template>
          <div class="preview-input">
            <el-input
              v-model="previewText"
              placeholder="输入要预览的文字"
              size="large"
              clearable
            >
              <template #prepend>预览文字</template>
            </el-input>
          </div>
          <div class="preview-frame">
            <iframe
              :src="previewUrl"
              frameborder="0"
              width="100%"
              height="300"
            ></iframe>
          </div>
          <div class="preview-sizes">
            <el-button size="small" @click="previewText = '天地玄黄宇宙洪荒日月盈昃辰宿列张'">常用字</el-button>
            <el-button size="small" @click="previewText = '天地玄黄宇宙洪荒日月盈昃辰宿列张寒来暑往秋收冬藏闰余成岁律吕调阳云腾致雨露结为霜金生丽水玉出昆冈'">千字文</el-button>
            <el-button size="small" @click="previewText = '我爱中华人民共和国'">测试句</el-button>
            <el-button size="small" @click="previewText = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'">英文</el-button>
          </div>
        </el-card>

        <!-- Install instructions -->
        <el-card style="margin-top: 20px;">
          <template #header>
            <span>安装说明</span>
          </template>
          <el-steps direction="vertical" :active="3">
            <el-step title="下载字体" description="点击上方按钮下载 TTF 文件" />
            <el-step title="安装字体">
              <template #description>
                <p>Windows：右键 TTF 文件 → 安装</p>
                <p>Mac：双击 TTF 文件 → 安装字体</p>
              </template>
            </el-step>
            <el-step title="使用字体" description="在 Word、Photoshop、微信等应用中选择手写字体" />
            <el-step title="分享字体" description="将 TTF 文件发送给朋友，他们也可以使用你的手写字体" />
          </el-steps>
        </el-card>
      </div>

      <div v-else class="no-font">
        <el-empty description="字体尚未生成">
          <el-button type="primary" @click="$router.push(`/project/${projectId}/preview`)">
            去生成字体
          </el-button>
        </el-empty>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getProject, getCharacters, getDownloadUrl, getPreviewUrl, type Project } from '../api'

const route = useRoute()
const projectId = route.params.id as string

const project = ref<Project | null>(null)
const previewText = ref('')

onMounted(async () => {
  try {
    const { data } = await getProject(projectId)
    project.value = data

    // Pre-fill preview text with recognized characters
    if (!previewText.value) {
      try {
        const { data: charData } = await getCharacters(projectId)
        if (charData.characters.length > 0) {
          previewText.value = charData.characters.map(c => c.char).join('')
        }
      } catch {}
    }

    // Fallback
    if (!previewText.value) {
      previewText.value = '天地玄黄宇宙洪荒日月盈昃辰宿列张'
    }
  } catch {
    ElMessage.error('项目不存在')
  }
})

const statusText = computed(() => {
  const map: Record<string, string> = {
    pending: '等待中',
    processing: '处理中',
    completed: '已完成',
    failed: '失败',
  }
  return map[project.value?.status || ''] || project.value?.status
})

const previewUrl = computed(() =>
  project.value?.font_ready ? getPreviewUrl(projectId, previewText.value) : ''
)

const downloadFont = () => {
  window.open(getDownloadUrl(projectId), '_blank')
}
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.project-info {
  margin-bottom: 24px;
}

.preview-input {
  margin-bottom: 16px;
}

.preview-frame {
  border: 1px solid #e4e7ed;
  border-radius: 8px;
  overflow: hidden;
  margin-bottom: 12px;
}

.preview-sizes {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.no-font {
  padding: 40px 0;
}
</style>
