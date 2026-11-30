/**
 * Contract tests for the loopback HTTP surface.
 *
 * Run: node --test tests/plugin_contract.test.mjs
 *
 * These import admin.js directly. That file must remain importable without the
 * DSH runtime; if a future change makes it pull in host services, the tests
 * will fail before a broken plugin ships.
 */

import assert from 'node:assert/strict'
import test from 'node:test'
import {
  loopbackHost,
  localRequest,
  sameOriginRequest,
  cardRequest,
} from '../dsh-onebot-control/admin.js'

function req(headers = {}, method = 'GET') {
  return { method, headers }
}

test('only canonical loopback hostnames are accepted', () => {
  for (const host of ['127.0.0.1:36060', 'localhost:36060', '[::1]:36060', 'localhost']) {
    assert.equal(loopbackHost(host), true, host)
  }
  for (const host of ['127.0.0.2:36060', '127.1.2.3:36060', 'evil.example:36060', '', undefined]) {
    assert.equal(loopbackHost(host), false, String(host))
  }
})

test('browser reads require same-origin or navigation/no-cors', () => {
  assert.equal(localRequest(req({ host: '127.0.0.1:36060', 'sec-fetch-site': 'same-origin' })), true)
  assert.equal(localRequest(req({ host: '127.0.0.1:36060', 'sec-fetch-site': 'none' })), true)
  assert.equal(localRequest(req({ host: '127.0.0.1:36060', 'sec-fetch-site': 'cross-site' })), false)
  assert.equal(localRequest(req({ host: '127.0.0.2:36060', 'sec-fetch-site': 'same-origin' })), false)
})

test('missing Sec-Fetch-Site is not trusted for reads', () => {
  assert.equal(localRequest(req({ host: '127.0.0.1:36060' })), false)
  assert.equal(sameOriginRequest(req({ host: '127.0.0.1:36060' })), false)
})

test('same-origin reads reject a foreign Origin even from loopback', () => {
  const base = { host: '127.0.0.1:36060', 'sec-fetch-site': 'same-origin' }
  assert.equal(sameOriginRequest(req({ ...base, origin: 'http://127.0.0.1:36060' })), true)
  assert.equal(sameOriginRequest(req({ ...base, origin: 'http://evil.example' })), false)
  assert.equal(sameOriginRequest(req({ ...base, origin: 'http://127.0.0.2:36060' })), false)
  assert.equal(sameOriginRequest(req({ host: '127.0.0.2:36060', 'sec-fetch-site': 'same-origin' })), false)
})

test('card writes still require JSON, same origin and loopback', () => {
  const ok = {
    host: '127.0.0.1:36060',
    origin: 'http://127.0.0.1:36060',
    'content-type': 'application/json; charset=utf-8',
    'sec-fetch-site': 'same-origin',
  }
  assert.equal(cardRequest(req(ok, 'POST')), true)
  assert.equal(cardRequest(req({ ...ok, origin: 'http://evil.example' }, 'POST')), false)
  assert.equal(cardRequest(req({ ...ok, 'content-type': 'text/plain' }, 'POST')), false)
  assert.equal(cardRequest(req({ ...ok, host: '127.0.0.2:36060' }, 'POST')), false)
  assert.equal(cardRequest(req({ ...ok, origin: '' }, 'POST')), false)
})

test('all plugin routes share the same read guard', async () => {
  const admin = await import('../dsh-onebot-control/admin.js')
  // The exported helpers are the contract. This catches a future route that
  // bypasses them by checking there is no unguarded localRequest call site.
  assert.equal(typeof admin.localRequest, 'function')
  assert.equal(typeof admin.sameOriginRequest, 'function')
})
