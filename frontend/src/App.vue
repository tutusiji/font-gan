<template>
  <el-container class="app-container">
    <el-header class="app-header">
      <h1 @click="$router.push('/')">手写字体生成器</h1>
      <span class="subtitle">上传手写照片，生成专属字体</span>
    </el-header>
    <el-main class="app-main">
      <router-view />
    </el-main>
  </el-container>
</template>

<script setup lang="ts">
</script>

<style>
* {
  margin: 0;
  padding: 0;
  box-sizing: border-box;
}

body {
  font-family: 'PingFang SC', 'Microsoft YaHei', sans-serif;
  background: #f5f7fa;
}

.app-container {
  min-height: 100vh;
}

.app-header {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 32px;
  height: 64px;
}

.app-header h1 {
  font-size: 22px;
  cursor: pointer;
  font-weight: 600;
}

.app-header .subtitle {
  font-size: 14px;
  opacity: 0.85;
}

.app-main {
  max-width: 1200px;
  margin: 0 auto;
  padding: 24px 32px;
  width: 100%;
}
</style>
