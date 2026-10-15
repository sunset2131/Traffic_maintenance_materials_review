import { ref } from 'vue'
import { downloadMaterialTemplate, fetchMaterialTemplates } from '../api'
import { readBlobError, readError, saveBlob } from '../lib/format'

// 容器模板按域区分，选错域会导致材料目录对不上模板；下拉菜单与下载弹窗共用同一句提示。
export const CONTAINER_TEMPLATE_HINT = '容器模板按域选择：BM 域用《BM域容器模板》，S 域用《S域容器模板》；OS 域没有容器模板。'

export function hasContainerTemplate(templates = []) {
  return templates.some((item) => item.id.includes('container'))
}

// 纳管材料模板：列表完全由服务端返回（按磁盘实际文件过滤），前端不写死模板 ID 或文件名。
// 列表只在首次打开或显式刷新时拉取，避免每次展开菜单都请求。
export function useMaterialTemplates() {
  const templates = ref([])
  const loading = ref(false)
  const error = ref('')
  const downloadingId = ref(null)
  let loaded = false

  async function load({ force = false } = {}) {
    if (loading.value || (loaded && !force)) return
    loading.value = true
    error.value = ''
    try {
      templates.value = await fetchMaterialTemplates()
      loaded = true
    } catch (err) {
      error.value = readError(err, '模板列表加载失败。')
    } finally {
      loading.value = false
    }
  }

  // 下载成功后直接触发浏览器保存；失败原因交给调用方决定怎么提示。
  async function download(template) {
    if (!template?.id || downloadingId.value) return { ok: false }
    downloadingId.value = template.id
    try {
      const { blob, filename } = await downloadMaterialTemplate(template.id)
      saveBlob(blob, filename)
      return { ok: true, filename }
    } catch (err) {
      return { ok: false, message: await readBlobError(err, '模板下载失败，请稍后重试。') }
    } finally {
      downloadingId.value = null
    }
  }

  return { templates, loading, error, downloadingId, load, download }
}
