import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import test from 'node:test'

import { createControlClient, deriveControlBase, ControlRequestError } from '../dsh-onebot-control/control-client.js'

function listen(server) {
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => resolve(server.address().port))
  })
}

test('deriveControlBase strips only the send suffix', () => {
  assert.equal(
    deriveControlBase('http://127.0.0.1:36060/control/send'),
    'http://127.0.0.1:36060',
  )
  assert.equal(
    deriveControlBase('http://127.0.0.1:36060/api/control/send/'),
    'http://127.0.0.1:36060/api',
  )
  assert.throws(() => deriveControlBase('file:///tmp/x'), ControlRequestError)
})

test('timeout covers a stalled response body, not just headers', async () => {
  const server = createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.write('{"ok":true,')
    // Never finish the body. The client must abort on its own timeout.
  })
  const port = await listen(server)
  const client = createControlClient({
    controlUrl: `http://127.0.0.1:${port}/control/send`,
    controlToken: 'c'.repeat(24),
    controlTimeoutMs: 2000,
  })
  const started = Date.now()
  try {
    await assert.rejects(
      () => client.request('/control/read', {}),
      (error) => error instanceof ControlRequestError && /超时/.test(error.message),
    )
  } finally {
    server.closeAllConnections?.()
    server.close()
  }
  assert.ok(Date.now() - started < 6000, 'timeout should not hang')
})

test('controlTimeoutMs accepts a configured value instead of the default', async () => {
  const server = createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end(JSON.stringify({ ok: true }))
  })
  const port = await listen(server)
  try {
    const client = createControlClient({
      controlUrl: `http://127.0.0.1:${port}/control/send`,
      controlToken: 'c'.repeat(24),
      controlTimeoutMs: 500,
    })
    assert.equal((await client.request('/control/send')).httpStatus, 200)
  } finally {
    server.close()
  }
})

test('control payload is sanitized and token redacted', async () => {
  const token = 'c'.repeat(24)
  const server = createServer((_req, res) => {
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end(JSON.stringify({ ok: true, control_token: token, note: `bad ${token}` }))
  })
  const port = await listen(server)
  try {
    const client = createControlClient({
      controlUrl: `http://127.0.0.1:${port}/control/send`,
      controlToken: token,
      controlTimeoutMs: 3000,
    })
    const result = await client.request('/control/read', {})
    assert.equal(result.data.control_token, undefined)
    assert.equal(result.data.note, 'bad [redacted]')
  } finally {
    server.close()
  }
})

test('non-object and failed payloads are rejected', async () => {
  const server = createServer((req, res) => {
    res.writeHead(req.url === '/bad' ? 502 : 200, { 'content-type': 'application/json' })
    res.end(req.url === '/bad' ? '{"ok":false,"error":"down"}' : '"text"')
  })
  const port = await listen(server)
  try {
    const client = createControlClient({
      controlUrl: `http://127.0.0.1:${port}/control/send`,
      controlToken: 'c'.repeat(24),
      controlTimeoutMs: 3000,
    })
    await assert.rejects(() => client.request('/control/read'), ControlRequestError)
    await assert.rejects(() => client.request('/control/send'), ControlRequestError)
  } finally {
    server.close()
  }
})
