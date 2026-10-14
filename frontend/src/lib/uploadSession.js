const STORAGE_KEY = 'handover.pendingUpload.v1'

function storage() {
  try {
    return window.sessionStorage
  } catch (_error) {
    // 隐私模式等场景下访问存储会抛异常，退化为不记录，不影响上传本身。
    return null
  }
}

export function rememberUploadSession(record) {
  if (!record?.id) return
  try {
    storage()?.setItem(STORAGE_KEY, JSON.stringify({ ...record, savedAt: Date.now() }))
  } catch (_error) {
    // 存储写入失败不影响本次上传。
  }
}

export function readUploadSession() {
  try {
    const raw = storage()?.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    return parsed?.id ? parsed : null
  } catch (_error) {
    return null
  }
}

export function forgetUploadSession(id = null) {
  try {
    const store = storage()
    if (!store) return
    if (id && readUploadSession()?.id !== id) return
    store.removeItem(STORAGE_KEY)
  } catch (_error) {
    // 忽略存储异常。
  }
}
