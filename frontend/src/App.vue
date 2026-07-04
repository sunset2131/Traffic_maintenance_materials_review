<template>
  <div class="app-container">
    <el-container>
      <!-- 顶部标题栏 -->
      <el-header class="app-header">
        <h1>交维材料 AI 审核系统</h1>
      </el-header>

      <!-- 主体内容 -->
      <el-main class="app-main">
        <!-- 步骤一：上传区域 -->
        <UploadZone />

        <el-divider />

        <!-- 步骤二：审核结果 -->
        <ReviewResult />
      </el-main>

      <!-- 底部 -->
      <el-footer class="app-footer">
        <span>交维材料 AI 审核系统 v0.1.0 | MVP 阶段</span>
      </el-footer>
    </el-container>
  </div>
</template>

<script setup>
import UploadZone from './components/UploadZone.vue'
import ReviewResult from './components/ReviewResult.vue'
</script>

<style>
/* 全局样式 */
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
}

.app-container {
  min-height: 100vh;
  background: #f5f7fa;
}

.app-header {
  background: #409eff;
  color: #fff;
  display: flex;
  align-items: center;
  padding: 0 24px;
  height: 60px;
}

.app-header h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 500;
}

.app-main {
  max-width: 1200px;
  margin: 0 auto;
  padding: 24px;
}

.app-footer {
  text-align: center;
  color: #999;
  font-size: 13px;
  padding: 16px;
}
</style>
