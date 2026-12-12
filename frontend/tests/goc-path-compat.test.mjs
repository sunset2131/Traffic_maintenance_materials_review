// Base-path compatibility for the /smc/ deployment.
//
// Rules covered:
// - Deep links live under /smc/ and /smc/settings is recognized after a reload.
// - SPA navigation never emits a bare /settings or /.
// - The API stays same-origin under /smc_api.
//
// Run: node --test frontend/tests/goc-path-compat.test.mjs

import assert from 'node:assert/strict'
import {
  API_BASE, BASE_PATH, BASE_URL, isSettingsPath, stripBase, withBase,
} from '../src/lib/basePath.js'

assert.equal(BASE_URL, '/smc/', 'Vite and the app share the /smc/ base')
assert.equal(BASE_PATH, '/smc', 'base path must have no trailing slash')
assert.equal(API_BASE, '/smc_api', 'the API is same-origin under /smc_api')
assert.equal(withBase('/settings'), '/smc/settings', 'settings deep link must include the base')
assert.equal(withBase('/'), '/smc/', 'workbench root must include the base')
assert.equal(withBase('/smc/settings'), '/smc/settings', 'already-based paths must not double-prefix')
assert.equal(stripBase('/smc/settings'), '/settings', 'base must be removable for routing')
assert.equal(stripBase('/smc/'), '/', 'base root must normalize to /')
assert.equal(isSettingsPath('/smc/settings'), true, 'settings deep link must be recognized')
assert.equal(isSettingsPath('/smc/settings/'), true, 'trailing slash must be recognized')
assert.equal(isSettingsPath('/settings'), true, 'root-mounted tests/dev fallback still work')
assert.equal(isSettingsPath('/smc/systems'), false, 'other pages are not settings')

console.log('goc path compatibility: /smc deep links and /smc_api base passed')
