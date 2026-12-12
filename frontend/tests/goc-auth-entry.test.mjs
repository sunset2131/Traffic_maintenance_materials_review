// GOC entry-token extraction and URL cleanup.
//
// Rules covered:
// - snc-token and snc_token are both recognized, in memory only.
// - duplicate names, both aliases at once and empty values are rejected as a group.
// - history.replaceState removes only the auth params and isAddShsncToken, preserving
//   the rest of the query and the hash.
// - when the address bar cannot be cleaned (missing history API, replaceState throwing
//   or silently doing nothing) the real token is never handed over: the entry is blocked
//   and the caller can only revoke the old session with an empty token.
// - capture without auth params leaves the pending entry empty; a rescan never keeps a
//   token in module state.
//
// Run: node --test frontend/tests/goc-auth-entry.test.mjs

import assert from 'node:assert/strict'
import * as entryTokenModule from '../src/auth/entryToken.js'
import {
  captureEntryToken,
  hasAuthParams,
  parseEntryToken,
  rescanEntryToken,
  stripAuthParams,
  takeEntryToken,
} from '../src/auth/entryToken.js'

function fakeBrowser(rawUrl) {
  const url = new URL(rawUrl)
  const location = { pathname: url.pathname, search: url.search, hash: url.hash }
  const calls = []
  const history = {
    state: { keep: true },
    replaceState(state, title, target) {
      calls.push({ state, title, target })
      const next = new URL(target, 'https://review.internal')
      location.pathname = next.pathname
      location.search = next.search
      location.hash = next.hash
    },
  }
  return {
    location,
    history,
    calls,
    current: () => `${location.pathname}${location.search}${location.hash}`,
  }
}

// --- parsing -----------------------------------------------------------------------------
assert.deepEqual(parseEntryToken('?snc-token=abc'), {
  present: true, ambiguous: false, empty: false, token: 'abc',
}, 'snc-token must be accepted')
assert.deepEqual(parseEntryToken('?snc_token=xyz%2B1'), {
  present: true, ambiguous: false, empty: false, token: 'xyz+1',
}, 'snc_token alias must be accepted and URL-decoded')
assert.equal(parseEntryToken('?snc-token=a&snc-token=b').ambiguous, true, 'duplicate name is ambiguous')
assert.equal(parseEntryToken('?snc-token=a&snc_token=a').ambiguous, true, 'both aliases are ambiguous')
assert.equal(parseEntryToken('?snc-token=a&snc_token=a').token, '', 'ambiguous entry never yields a token')
assert.equal(parseEntryToken('?snc_token=').empty, true, 'empty token is rejected')
assert.equal(parseEntryToken('?snc_token=%20%20').empty, true, 'whitespace-only token is rejected')
assert.equal(
  parseEntryToken('?SNC-TOKEN=abc').token,
  'abc',
  'param names are handled case-insensitively so a variant is never left in the address bar',
)
assert.equal(parseEntryToken('?group=review_ai').present, false, 'unrelated query has no entry token')
assert.equal(parseEntryToken('?snc-token=a&snc_token=b').present, true, 'presence still reported when ambiguous')

// --- search cleanup ----------------------------------------------------------------------
assert.equal(
  stripAuthParams('?snc-token=abc&group=review_ai&isAddShsncToken=1'),
  '?group=review_ai',
  'cleanup must preserve unrelated query parameters',
)
assert.equal(
  stripAuthParams('?group=review_ai&snc_token=abc'),
  '?group=review_ai',
  'cleanup must preserve ordering of unrelated parameters',
)
assert.equal(stripAuthParams('?snc_token=abc'), '', 'only-auth query becomes empty')
assert.equal(hasAuthParams('?isAddShsncToken=1'), true, 'isAddShsncToken is still cleaned')

// --- capture + history cleanup ------------------------------------------------------------
let browser = fakeBrowser('https://review.internal/smc/settings?snc-token=secret&group=review_ai&isAddShsncToken=1#panel')
let entry = captureEntryToken(browser)
assert.equal(entry.token, 'secret', 'capture must extract the token into memory')
assert.equal(entry.cleanupFailed, false, 'a successful rewrite is not a cleanup failure')
assert.equal(browser.calls.length, 1, 'capture must rewrite the address exactly once')
assert.equal(browser.current(), '/smc/settings?group=review_ai#panel', 'other query and hash must survive')
assert.deepEqual(browser.calls[0].state, { keep: true }, 'history state must be preserved')
assert.equal(takeEntryToken().token, 'secret', 'entry token must be available exactly once')
assert.equal(takeEntryToken(), null, 'taking the entry token must clear it')

browser = fakeBrowser('https://review.internal/smc/?snc_token=&group=mail')
entry = captureEntryToken(browser)
assert.equal(entry.empty, true, 'empty token must be reported as blocked')
assert.equal(browser.current(), '/smc/?group=mail', 'empty token must still be removed from the address')
takeEntryToken()

browser = fakeBrowser('https://review.internal/smc/?snc-token=a&snc_token=b')
entry = captureEntryToken(browser)
assert.equal(entry.ambiguous, true, 'dual aliases must be reported as blocked')
assert.equal(browser.current(), '/smc/', 'dual aliases must be removed from the address')
takeEntryToken()

browser = fakeBrowser('https://review.internal/smc/?isAddShsncToken=1&group=review_ai')
entry = captureEntryToken(browser)
assert.equal(entry.present, false, 'a marker without a token is not an entry token')
assert.equal(browser.calls.length, 1, 'the marker must still be removed from the address')
assert.equal(browser.current(), '/smc/?group=review_ai', 'the marker must not disturb other query parameters')
takeEntryToken()

browser = fakeBrowser('https://review.internal/smc/settings?group=review_ai')
assert.equal(captureEntryToken(browser), null, 'a normal URL needs no capture')
assert.equal(browser.calls.length, 0, 'a normal URL must not replace history')

// --- cleanup failures --------------------------------------------------------------------
browser = fakeBrowser('https://review.internal/smc/?isAddShsncToken=true')
browser.history.replaceState = () => { throw new Error('unavailable') }
assert.equal(captureEntryToken(browser).present, false, 'a marker alone must not revoke a session')
assert.equal(takeEntryToken().cleanupFailed, false)

// Without a usable history API the address keeps the token, so the token must not be used.
const stuckLocation = { pathname: '/smc/', search: '?snc-token=secret&group=review_ai', hash: '' }
entry = captureEntryToken({ location: stuckLocation })
assert.equal(entry.present, true, 'an uncleanable entry is still an entry and must block recovery')
assert.equal(entry.cleanupFailed, true, 'a missing history API is a cleanup failure')
assert.equal(entry.token, '', 'the real token must never be handed over after a failed cleanup')
assert.equal(entry.empty, true, 'callers fall back to the empty-token revoke path')
assert.equal(entry.ambiguous, false, 'a single well-formed token is not ambiguous, just unusable')
assert.equal(takeEntryToken().token, '', 'the pending entry must not keep the real token')
assert.equal(stuckLocation.search, '?snc-token=secret&group=review_ai', 'the address still carries the token')

// replaceState throwing (rate limit, origin or state-size rejection) must fail closed too.
browser = fakeBrowser('https://review.internal/smc/settings?snc_token=secret#panel')
browser.history.replaceState = () => { throw new Error('SecurityError') }
entry = captureEntryToken(browser)
assert.equal(entry.cleanupFailed, true, 'a throwing replaceState is a cleanup failure')
assert.equal(entry.token, '', 'a throwing replaceState must not leak the token')
assert.equal(entry.present, true, 'the blocked entry must still stop the old session from being restored')
assert.equal(browser.current(), '/smc/settings?snc_token=secret#panel', 'a failed rewrite leaves the address untouched')
assert.equal(takeEntryToken().token, '', 'no token may be cached after a failed rewrite')

// A replaceState that returns without rewriting the address is just as unsafe.
browser = fakeBrowser('https://review.internal/smc/?snc-token=secret')
browser.history.replaceState = () => {}
entry = captureEntryToken(browser)
assert.equal(entry.cleanupFailed, true, 'a rewrite that leaves the token in the URL counts as a failure')
assert.equal(entry.token, '', 'an ineffective rewrite must not leak the token')
takeEntryToken()

// --- rescanning --------------------------------------------------------------------------
// The token captured at boot must not stay in module state across popstate/pageshow rescans.
browser = fakeBrowser('https://review.internal/smc/?snc-token=secret')
assert.equal(captureEntryToken(browser).token, 'secret', 'boot capture still extracts the token once')
assert.equal(rescanEntryToken(), null, 'a rescan without auth params finds nothing')
assert.equal(takeEntryToken(), null, 'a rescan must drop an unconsumed token from module state')

assert.equal(
  'peekEntryToken' in entryTokenModule,
  false,
  'no peek outlet may keep the token readable after the entry was handled',
)

console.log('goc auth entry: token extraction, ambiguity, URL cleanup and blocked cleanup passed')
