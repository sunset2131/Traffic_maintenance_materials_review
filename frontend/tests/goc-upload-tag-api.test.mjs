// The upload-session tag reaches the frontend only through the X-Upload-Session-Tag
// response header. The session JSON must stay unchanged, and invalid/missing tags are
// reported as an empty (unusable) tag rather than trusted. Upload requests may later send
// the same raw tag as the optional X-Expected-Upload-Session precondition (see
// upload-session-precondition.test.mjs); the login/exchange body never carries it.
//
// Run: node --test frontend/tests/goc-upload-tag-api.test.mjs

import assert from 'node:assert/strict'
import axios from 'axios'

const TAG = '0123456789abcdef0123456789abcdef'
let nextHeaders = {}
let nextStatus = 200
let nextData = { state: 'authenticated', username: 'zhangsan', display_name: '张三', user_id: 'u-1' }
const requests = []

axios.defaults.adapter = async (config) => {
  requests.push({ url: String(config.url || ''), method: String(config.method || 'get').toLowerCase(), data: config.data })
  const response = {
    data: nextData,
    status: nextStatus,
    statusText: nextStatus === 200 ? 'OK' : 'Error',
    headers: nextHeaders,
    config,
  }
  if (nextStatus < 200 || nextStatus >= 300) {
    throw new axios.AxiosError(
      `Request failed with status code ${nextStatus}`,
      'ERR_BAD_REQUEST',
      config,
      null,
      response,
    )
  }
  return response
}

const api = await import('../src/api/index.js')

const sessionBody = { state: 'authenticated', username: 'zhangsan', display_name: '张三', user_id: 'u-1' }

// --- session read returns the tag separately from the JSON --------------------------------
nextHeaders = { 'x-upload-session-tag': TAG }
nextData = sessionBody
const read = await api.fetchAuthSessionWithTag()
assert.deepEqual(read.session, sessionBody, 'the session JSON must not gain tag fields')
assert.equal(read.uploadSessionTag, TAG, 'the tag is read from the response header')
assert.equal(requests[0].url, '/auth/session', 'the tag comes from the existing session endpoint')

// The legacy helper keeps its return shape for callers that only need the JSON.
nextHeaders = { 'x-upload-session-tag': TAG }
assert.deepEqual(await api.fetchAuthSession(), sessionBody, 'fetchAuthSession still returns only the session body')

// --- missing / invalid headers are not trusted -------------------------------------------
nextHeaders = {}
assert.equal((await api.fetchAuthSessionWithTag()).uploadSessionTag, '', 'a missing header yields no tag')
nextHeaders = { 'x-upload-session-tag': TAG.toUpperCase() }
assert.equal((await api.fetchAuthSessionWithTag()).uploadSessionTag, '', 'an uppercase tag is rejected')
nextHeaders = { 'x-upload-session-tag': `${TAG}0` }
assert.equal((await api.fetchAuthSessionWithTag()).uploadSessionTag, '', 'an over-long tag is rejected')
nextHeaders = { 'x-upload-session-tag': ['123'] }
assert.equal((await api.fetchAuthSessionWithTag()).uploadSessionTag, '', 'a non-string header is rejected')
nextHeaders = { 'x-upload-session-tag': ` ${TAG} ` }
assert.equal((await api.fetchAuthSessionWithTag()).uploadSessionTag, TAG, 'surrounding whitespace is tolerated')
// Real axios responses expose an AxiosHeaders instance with a case-insensitive get().
assert.equal(
  api.readUploadSessionTag(new Headers({ 'X-Upload-Session-Tag': TAG })),
  TAG,
  'a Headers-like response is read case-insensitively',
)
assert.equal(
  api.readUploadSessionTag(new Headers({ 'X-Upload-Session-Tag': TAG.toUpperCase() })),
  '',
  'a Headers-like response still rejects an invalid tag',
)

// --- token exchange ----------------------------------------------------------------------
requests.length = 0
nextHeaders = { 'x-upload-session-tag': TAG }
const exchanged = await api.exchangeGocTokenWithTag('secret-token')
assert.deepEqual(exchanged.session, sessionBody, 'the exchange JSON is unchanged')
assert.equal(exchanged.uploadSessionTag, TAG, 'a successful exchange returns the new session tag')
assert.deepEqual(JSON.parse(requests[0].data), { snc_token: 'secret-token' }, 'the token still travels in the body only')
assert.equal(JSON.parse(requests[0].data).uploadSessionTag, undefined, 'the token exchange body never carries the tag')

// The conflict response (409) carries no tag and no session JSON.
requests.length = 0
nextStatus = 409
nextHeaders = {}
nextData = { detail: { code: 'GOC_IDENTITY_CONFLICT', message: 'conflict' } }
await assert.rejects(() => api.exchangeGocTokenWithTag('secret-token'), (error) => {
  assert.equal(error.response.status, 409, 'the conflict status reaches the gate')
  assert.equal(api.readUploadSessionTag(error.response), '', 'an error response has no usable tag')
  return true
})
nextStatus = 200

console.log('goc upload tag api: header extraction and unchanged session JSON passed')
