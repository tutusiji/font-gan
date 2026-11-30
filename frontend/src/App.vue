<template>
  <template v-if="isEditor">
    <router-view />
  </template>
  <div v-else class="app-shell">
    <a class="skip-link" href="#main-content">跳到主要内容</a>
    <header class="app-header">
      <div class="app-header-inner">
        <router-link class="brand" to="/" aria-label="笔迹工坊首页">
          <span class="brand-mark" aria-hidden="true">字</span>
          <span>笔迹工坊</span>
        </router-link>

        <nav v-if="activeStep" class="workflow" aria-label="制作进度">
          <ol>
            <li
              v-for="(step, index) in steps"
              :key="step"
              :class="{ current: activeStep === index + 1, completed: activeStep > index + 1 }"
              :aria-current="activeStep === index + 1 ? 'step' : undefined"
            >
              <span class="step-number" aria-hidden="true">{{ activeStep > index + 1 ? '✓' : index + 1 }}</span>
              <span>{{ step }}</span>
            </li>
          </ol>
        </nav>
        <div v-else class="home-nav">
          <router-link class="home-cases" :to="{ name: 'Home', hash: '#cases' }">案例</router-link>
          <router-link class="home-help" :to="{ name: 'Home', hash: '#how-it-works' }">使用流程</router-link>
          <router-link class="button button-primary header-action" :to="{ name: 'Home', hash: '#create-project' }">开始制作 <span aria-hidden="true">↗</span></router-link>
        </div>
      </div>
      <div v-if="activeStep" class="mobile-workflow" aria-label="制作进度">
        <span>第 {{ activeStep }} / {{ steps.length }} 步</span>
        <strong>{{ steps[activeStep - 1] }}</strong>
      </div>
    </header>
    <main id="main-content" class="app-main" tabindex="-1">
      <router-view />
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'

const route = useRoute()
const isEditor = computed(() => route.name === 'Characters')
const steps = ['上传照片', '核对字形', '生成字体', '预览与下载']
const stepByRoute: Record<string, number> = { Upload: 1, Characters: 2, Preview: 3, Download: 4 }
const activeStep = computed(() => stepByRoute[String(route.name)] ?? 0)
</script>

<style src="./styles.css"></style>
