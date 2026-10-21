<template>
  <AssetQaPanel :systems="systems" />
</template>

<script setup>
import AssetQaPanel from './AssetQaPanel.vue'
defineProps({ systems: { type: Array, default: () => [] } })
</script>
