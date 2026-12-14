// 上传恢复的核验规则。恢复请求发出前必须先向服务端确认当前登录会话的上传标记，
// 只凭本标签页内存里的旧标记无法发现广播丢失或其他标签页换登。
//
// 这里只做纯判定，不发起任何请求；调用方只有在 { ok: true } 时才可以
// 查询、确认或取消上传会话。判定通过的请求还会带上记录创建时的标签作为
// X-Expected-Upload-Session 前置条件，用来消除核验与请求之间切换 Cookie 的竞态。

import { normalizeUploadSessionTag } from './uploadSession.js'

export const UPLOAD_SESSION_CHANGED_CODE = 'UPLOAD_SESSION_CHANGED'
// 服务端用 409 拒绝“已认证但前置条件不匹配”的上传请求。此时只停本地，
// 不能再补查或重试旧上传，也不能声称服务端已经取消成功。
export const UPLOAD_SESSION_CHANGED_MESSAGE = '登录会话已变化，已停止本地传输并清除旧记录；服务端未受理这次上传操作，请重新选择材料。'

export function isUploadSessionChanged(error) {
  const response = error?.response
  if (response?.status !== 409) return false
  return response.data?.detail?.code === UPLOAD_SESSION_CHANGED_CODE
}

export const RECOVERY_ERRORS = {
  missingRecord: '上次上传记录缺少登录会话信息，已清除，请重新选择材料。',
  anonymous: '登录状态已失效，上次上传记录已清除。请从 GOC 菜单重新进入后重新提交材料。',
  missingTag: '登录服务未返回上传校验信息，已清除上次上传记录，请重新选择材料。',
  tagMismatch: '登录会话已变化，上次上传记录属于此前的登录，已清除，请重新选择材料。',
}

// saved：sessionStorage 里读出的记录（必须已带 sessionTag）
// session：GET /auth/session 的 JSON
// sessionTag：同一次响应头里的 X-Upload-Session-Tag
export function verifyUploadSessionForRecovery(saved, session, sessionTag) {
  if (!saved?.id) return { ok: false, drop: true, reason: 'missing-record', message: RECOVERY_ERRORS.missingRecord }
  const recordTag = normalizeUploadSessionTag(saved.sessionTag)
  if (!recordTag) return { ok: false, drop: true, reason: 'legacy-record', message: RECOVERY_ERRORS.missingRecord }
  if (session?.state !== 'authenticated') {
    return { ok: false, drop: true, reason: 'anonymous', message: RECOVERY_ERRORS.anonymous }
  }
  const liveTag = normalizeUploadSessionTag(sessionTag)
  if (!liveTag) return { ok: false, drop: true, reason: 'missing-tag', message: RECOVERY_ERRORS.missingTag }
  if (liveTag !== recordTag) {
    return { ok: false, drop: true, reason: 'tag-mismatch', message: RECOVERY_ERRORS.tagMismatch }
  }
  return { ok: true, drop: false, reason: 'ok', message: '' }
}
