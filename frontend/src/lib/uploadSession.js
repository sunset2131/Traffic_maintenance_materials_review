// 上传恢复记录只在同一次平台登录内有效：记录带着后端下发的随机会话标记
// （X-Upload-Session-Tag，32 位小写十六进制，随机生成、不参与认证）。
// 标记不是凭证；平台只把它作为同源上传接口的可选前置条件
// （X-Expected-Upload-Session）随请求头发送，不写入 URL、请求体、登录或其它接口。

const STORAGE_KEY = 'handover.pendingUpload.v2'
// 旧版记录没有会话标记，无法判断属于哪次登录，读到就删，绝不参与恢复。
const LEGACY_STORAGE_KEYS = ['handover.pendingUpload.v1']
const TAG_PATTERN = /^[0-9a-f]{32}$/

function storage() {
  try {
    return window.sessionStorage
  } catch (_error) {
    // 隐私模式等场景下访问存储会抛异常，退化为不记录，不影响上传本身。
    return null
  }
}

export function normalizeUploadSessionTag(value) {
  if (typeof value !== 'string') return ''
  const tag = value.trim()
  return TAG_PATTERN.test(tag) ? tag : ''
}

// 会话标记变化后，旧记录属于上一次登录，必须整体丢弃；
// 页面刷新后的第一次观察（previous 为空）不算变化，正常恢复。
// 标记缺失只在“原本有标记”时算一次变化：否则每次轮询都会重复丢弃并重挂工作台。
export function shouldResetUploadSession(previousTag, nextTag) {
  const previous = normalizeUploadSessionTag(previousTag)
  const next = normalizeUploadSessionTag(nextTag)
  if (!next) return Boolean(previous)
  return Boolean(previous) && previous !== next
}

function forgetLegacyRecords() {
  const store = storage()
  if (!store) return
  for (const key of LEGACY_STORAGE_KEYS) {
    try {
      store.removeItem(key)
    } catch (_error) {
      // 忽略存储异常。
    }
  }
}

function removeRecord() {
  try {
    storage()?.removeItem(STORAGE_KEY)
  } catch (_error) {
    // 忽略存储异常。
  }
}

function readRawRecord() {
  try {
    const raw = storage()?.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : null
  } catch (_error) {
    return null
  }
}

export function rememberUploadSession(record, sessionTag) {
  forgetLegacyRecords()
  const tag = normalizeUploadSessionTag(sessionTag)
  // 没有可核对的会话标记就不留记录：无法判断归属的记录宁可不要。
  if (!record?.id || !tag) {
    removeRecord()
    return false
  }
  try {
    const store = storage()
    if (!store) return false
    store.setItem(STORAGE_KEY, JSON.stringify({ ...record, sessionTag: tag, savedAt: Date.now() }))
    return true
  } catch (_error) {
    // 存储写入失败不影响本次上传，只是刷新后无法恢复。
    removeRecord()
    return false
  }
}

// 只有带同一次登录标记的记录才交还给调用方；旧版、缺失、损坏或不匹配一律当场删除，
// 保证调用方拿不到 id，也就不会拿旧记录去查询、确认或取消旧会话的上传。
export function readUploadSession(sessionTag) {
  forgetLegacyRecords()
  const tag = normalizeUploadSessionTag(sessionTag)
  if (!tag) {
    removeRecord()
    return null
  }
  const parsed = readRawRecord()
  if (!parsed?.id) {
    removeRecord()
    return null
  }
  if (normalizeUploadSessionTag(parsed.sessionTag) !== tag) {
    removeRecord()
    return null
  }
  return parsed
}

export function forgetUploadSession(id = null) {
  forgetLegacyRecords()
  if (id) {
    const current = readRawRecord()
    if (current?.id !== id) return
  }
  removeRecord()
}
