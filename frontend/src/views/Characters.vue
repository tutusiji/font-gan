<template>
  <div class="characters-page">
    <el-card>
      <template #header>
        <div class="card-header">
          <span>识别的字符 ({{ characters.length }})</span>
          <div>
            <el-button @click="$router.push(`/project/${projectId}/upload`)">
              返回上传
            </el-button>
            <el-button type="primary" @click="$router.push(`/project/${projectId}/preview`)">
              生成预览字体
            </el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="characters.length < 50"
        type="warning"
        :closable="false"
        style="margin-bottom: 16px;"
      >
        识别的字符较少（{{ characters.length }} 个），建议上传更多照片以获得更好的字体效果。
      </el-alert>

      <div class="char-grid">
        <div
          v-for="c in characters"
          :key="c.char"
          class="char-card"
          :class="{ 'low-confidence': c.confidence < 0.6 }"
          @click="openEdit(c)"
        >
          <div class="char-display">{{ c.char }}</div>
          <div class="char-info">
            <span class="unicode">{{ c.unicode }}</span>
            <el-progress
              :percentage="Math.round(c.confidence * 100)"
              :stroke-width="4"
              :show-text="false"
              :status="c.confidence > 0.8 ? 'success' : c.confidence > 0.5 ? 'warning' : 'exception'"
            />
          </div>
        </div>
      </div>
    </el-card>

    <!-- Edit dialog -->
    <el-dialog v-model="editVisible" title="修正字符" width="400px">
      <div v-if="editingChar" style="text-align: center;">
        <p>原始识别：</p>
        <div class="edit-char-display">{{ editingChar.char }}</div>
        <p style="margin: 16px 0;">正确字符：</p>
        <el-input
          v-model="correctedChar"
          maxlength="1"
          style="width: 120px; text-align: center; font-size: 32px;"
          size="large"
        />
      </div>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" @click="saveCorrection">保存修正</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getCharacters, updateCharacter, type CharacterInfo } from '../api'

const route = useRoute()
const projectId = route.params.id as string

const characters = ref<CharacterInfo[]>([])
const editVisible = ref(false)
const editingChar = ref<CharacterInfo | null>(null)
const correctedChar = ref('')

onMounted(async () => {
  try {
    const { data } = await getCharacters(projectId)
    characters.value = data.characters
  } catch (err: any) {
    ElMessage.error('获取字符列表失败')
  }
})

const openEdit = (c: CharacterInfo) => {
  editingChar.value = c
  correctedChar.value = c.char
  editVisible.value = true
}

const saveCorrection = async () => {
  if (!editingChar.value || !correctedChar.value) return

  try {
    await updateCharacter(projectId, editingChar.value.char, correctedChar.value)

    // Update local state
    const idx = characters.value.findIndex(c => c.char === editingChar.value!.char)
    if (idx >= 0) {
      characters.value[idx] = {
        ...characters.value[idx],
        char: correctedChar.value,
        unicode: `U+${correctedChar.value.charCodeAt(0).toString(16).toUpperCase().padStart(4, '0')}`,
      }
    }

    editVisible.value = false
    ElMessage.success('修正成功')
  } catch (err: any) {
    ElMessage.error(err.response?.data?.detail || '修正失败')
  }
}
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.char-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
  gap: 12px;
}

.char-card {
  border: 2px solid #e4e7ed;
  border-radius: 8px;
  padding: 12px;
  text-align: center;
  cursor: pointer;
  transition: all 0.2s;
}

.char-card:hover {
  border-color: #667eea;
  transform: translateY(-2px);
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
}

.char-card.low-confidence {
  border-color: #e6a23c;
  background: #fdf6ec;
}

.char-display {
  font-size: 36px;
  line-height: 1.2;
  margin-bottom: 8px;
}

.char-info {
  font-size: 11px;
  color: #999;
}

.unicode {
  display: block;
  margin-bottom: 4px;
}

.edit-char-display {
  font-size: 64px;
  margin: 16px 0;
  line-height: 1.2;
}
</style>
