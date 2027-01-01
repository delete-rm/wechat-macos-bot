import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'

import { TaskArtifacts, TaskService, TaskStore } from './tasks.js'
import {
  CONTROL_PATHS,
  isLoopbackControlUrl,
  resolveLocalControlToken,
} from './control-client.js'

const OWNER = { kind: 'dsh', sessionId: 'session-owner-a' }
const OTHER = { kind: 'dsh', sessionId: 'session-owner-b' }

function deferred() {
  let resolve
  const promise = new Promise((settle) => { resolve = settle })
  return { promise, resolve }
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function waitFor(check, timeout = 3000) {
  const deadline = Date.now() + timeout
  let last
  while (Date.now() < deadline) {
    try {
      const value = await check()
      if (value) return value
      last = value
    } catch (error) {
      last = error
    }
    await delay(15)
  }
  throw new Error(`condition not met: ${last instanceof Error ? last.message : String(last)}`)
}

class FakeController {
  constructor({ createGate = null, autoComplete = true, failure = null } = {}) {
    this.createGate = createGate
    this.autoComplete = autoComplete
    this.failure = failure
    this.next = 0
    this.sessions = new Map()
    this.created = []
    this.prompts = []
    this.cancelled = []
  }

  async create(options) {
    this.created.push(options)
    if (this.createGate) await this.createGate.promise
    if (this.failure) throw this.failure
    const sessionId = `fake-${++this.next}`
    this.sessions.set(sessionId, { seq: 0, events: [], wake: null })
    return { sessionId }
  }

  async state({ sessionId }) {
    return { cursor: this.sessions.get(sessionId)?.seq ?? 0 }
  }

  async prompt({ sessionId, requestId }, signal) {
    if (signal?.aborted) throw new Error('任务已取消')
    const session = this.sessions.get(sessionId)
    const push = (type, data) => {
      session.seq += 1
      session.events.push({ seq: session.seq, type, data })
    }
    this.prompts.push({ sessionId, requestId })
    push('user/message', {
      source: { kind: 'rpc', rpcId: requestId },
      message: { content: [{ type: 'text', text: 'task' }] },
    })
    push('tool/call', { name: 'read', callId: 'call-1' })
    push('tool/result', {
      message: { content: [{ type: 'text', text: 'tool output' }] },
    })
    if (this.autoComplete) {
      push('assistant/message', {
        message: { content: [{ type: 'text', text: '任务完成' }] },
      })
      push('turn/end', { reason: { kind: 'completed' } })
      session.wake?.()
    }
  }

  async wait({ sessionId, afterSeq }, signal) {
    const session = this.sessions.get(sessionId)
    const finished = session.events.find(
      (event) => event.type === 'turn/end' && event.seq > afterSeq,
    )
    if (finished) return { reason: 'turn-end', state: { cursor: finished.seq } }
    if (signal?.aborted) throw new Error('任务已取消')
    return new Promise((resolve, reject) => {
      const abort = () => {
        session.wake = null
        reject(new Error('任务已取消'))
      }
      signal?.addEventListener('abort', abort, { once: true })
      session.wake = () => {
        signal?.removeEventListener('abort', abort)
        const end = session.events.find(
          (event) => event.type === 'turn/end' && event.seq > afterSeq,
        )
        resolve({ reason: 'turn-end', state: { cursor: end?.seq ?? session.seq } })
      }
    })
  }

  async cancel({ sessionId }) {
    this.cancelled.push(sessionId)
    const session = this.sessions.get(sessionId)
    if (session) {
      session.seq += 1
      session.events.push({
        seq: session.seq,
        type: 'turn/end',
        data: { reason: { kind: 'cancelled' } },
      })
      session.wake?.()
    }
  }

  async rename(options) {
    this.renamed = options
  }

  async events({ address, throughSeq, beforeSeq, maxMessages = 80 }) {
    const session = this.sessions.get(address.sessionId)
    if (!session) throw new Error('session not found')
    const cursor = session.seq
    const limit = Number.isSafeInteger(throughSeq) ? throughSeq : cursor
    const rows = session.events
      .filter((event) => event.seq <= limit)
      .filter((event) => beforeSeq === undefined || event.seq < beforeSeq)
      .slice(-maxMessages)
    return {
      records: rows.map((event) => ({ event })),
      cursor,
      hasMore: rows.length >= maxMessages,
    }
  }
}

function context(controller) {
  return {
    get(name) {
      return name === 'sessionController' ? controller : undefined
    },
  }
}

function makeRoot(t) {
  const root = mkdtempSync(join(tmpdir(), 'dsh-tasks-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  return root
}

function makeRow(id, owner, patch = {}) {
  const now = Date.now()
  return {
    id,
    title: `task ${id}`,
    instructions: 'do the work',
    state: 'queued',
    owner,
    createdAt: now,
    updatedAt: now,
    startedAt: 0,
    finishedAt: 0,
    sessionId: '',
    requestId: '',
    afterSeq: -1,
    result: '',
    error: '',
    logs: [],
    artifacts: [],
    cancelRequested: false,
    notifiedAt: 0,
    runnerPid: 0,
    leaseUntil: 0,
    ...patch,
  }
}

async function insert(service, id, owner, patch) {
  await service.store.mutate((rows) => rows.push(makeRow(id, owner, patch)))
}

test('dispatch runs a real DSH session and exposes result, logs and artifacts', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController()
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())

  const task = await service.dispatch(OWNER, '生成报告', '检查仓库并生成一份摘要')
  assert.equal(task.state, 'queued')
  const done = await waitFor(async () => {
    const row = await service.detail(OWNER, task.id)
    return row.state === 'completed' ? row : null
  })

  assert.equal(done.result, '任务完成')
  assert.equal(done.logCount, 2)
  assert.equal(done.logs[0].tool, 'read')
  assert.equal(controller.prompts.length, 1)
  assert.match(controller.created[0].cwd, /dsh-tasks-/)
  assert.equal(controller.created[0].agentPreset, 'standard')
})

test('owners only see their own tasks while admin sees all', async (t) => {
  const root = makeRoot(t)
  const service = new TaskService({
    ctx: context(new FakeController()),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())
  await insert(service, 'aaaaaaaa', OWNER)
  await insert(service, 'bbbbbbbb', OTHER, { state: 'completed', result: 'ok' })

  const own = await service.list(OWNER, true)
  assert.deepEqual(own.map((row) => row.id), ['aaaaaaaa'])
  assert.equal((await service.adminList(true)).length, 2)
  await assert.rejects(() => service.detail(OWNER, 'bbbbbbbb'), /找不到/)
  assert.equal((await service.adminDetail('bbbbbbbb')).result, 'ok')
})

test('cancel before prompt never submits task content', async (t) => {
  const root = makeRoot(t)
  const createGate = deferred()
  const controller = new FakeController({ createGate })
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())

  const task = await service.dispatch(OWNER, '取消测试', '不应发送给模型')
  await waitFor(async () => (await service.store.list()).find((row) => row.id === task.id)?.state === 'starting')
  await service.cancel(OWNER, task.id)
  createGate.resolve()
  const done = await waitFor(async () => {
    const row = await service.adminDetail(task.id)
    return row.state === 'cancelled' ? row : null
  })
  assert.equal(done.cancelRequested, true)
  assert.equal(controller.prompts.length, 0)
  assert.equal(controller.cancelled.length, 1)
})

test('cancelling a running task calls sessionController.cancel', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController({ autoComplete: false })
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())

  const task = await service.dispatch(OWNER, '运行中取消', '开始后取消')
  await waitFor(() => controller.prompts.length === 1)
  await service.cancel(OWNER, task.id)
  const done = await waitFor(async () => {
    const row = await service.adminDetail(task.id)
    return row.state === 'cancelled' ? row : null
  })
  assert.equal(done.error, '已取消')
  assert.equal(controller.cancelled.length >= 1, true)
})

test('cancelling a waiting_input task settles as cancelled', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController({
    createGate: null,
    autoComplete: false,
  })
  controller.sessions.set('waiting-session', { seq: 0, events: [], wake: null })
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())
  await insert(service, 'abababab', OWNER, {
    state: 'waiting_input',
    sessionId: 'waiting-session',
    leaseUntil: 0,
  })

  const cancelled = await service.cancel(OWNER, 'abababab')
  assert.equal(cancelled.state, 'cancelled')
  assert.equal(cancelled.error, '已取消')
  assert.equal(controller.cancelled.includes('waiting-session'), true)
})

test('artifact traversal skips symlinks and only previews regular files', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController()
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())
  await insert(service, 'cccccccc', OWNER, { state: 'completed', finishedAt: Date.now() })

  const artifacts = new TaskArtifacts(join(root, 'artifacts'))
  const directory = artifacts.ensure('cccccccc')
  writeFileSync(join(directory, 'note.txt'), 'hello')
  const outside = join(root, 'outside.txt')
  writeFileSync(outside, 'secret')
  symlinkSync(outside, join(directory, 'escape.txt'))
  mkdirSync(join(directory, 'nested'))
  writeFileSync(join(directory, 'nested', 'inner.md'), 'inside')
  symlinkSync(root, join(directory, 'escape-dir'))

  const files = artifacts.files('cccccccc')
  assert.deepEqual(files.map((file) => file.name).sort(), ['nested/inner.md', 'note.txt'])
  await assert.rejects(
    () => service.artifact(OWNER, 'cccccccc', 'escape.txt'),
    /没有这份任务产物/,
  )
  const preview = await service.artifact(OWNER, 'cccccccc', 'note.txt')
  assert.equal(preview.content, 'hello')
})

test('restart marks an interrupted task unknown instead of replaying it', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController()
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())
  await insert(service, 'dddddddd', OWNER, {
    state: 'running',
    startedAt: Date.now() - 60_000,
    leaseUntil: 0,
  })

  await service.recover()
  const row = await service.adminDetail('dddddddd')
  assert.equal(row.state, 'unknown')
  assert.match(row.error, /没有自动重跑/)
  assert.equal(controller.created.length, 0)
})

test('waiting_input task is refreshed from its saved session', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController()
  controller.sessions.set('old-session', {
    seq: 12,
    events: [
      {
        seq: 10,
        type: 'user/message',
        data: {
          source: { kind: 'rpc', rpcId: 'old-request' },
          message: { content: [{ type: 'text', text: 'old task' }] },
        },
      },
      {
        seq: 11,
        type: 'assistant/message',
        data: { message: { content: [{ type: 'text', text: '后来完成了' }] } },
      },
      { seq: 12, type: 'turn/end', data: { reason: { kind: 'completed' } } },
    ],
  })
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())
  await insert(service, 'eeeeeeee', OWNER, {
    state: 'waiting_input',
    sessionId: 'old-session',
    requestId: 'old-request',
    afterSeq: 9,
  })

  const row = await service.detail(OWNER, 'eeeeeeee')
  assert.equal(row.state, 'completed')
  assert.equal(row.result, '后来完成了')
})

test('dispatch validates title, instructions and owner', async (t) => {
  const root = makeRoot(t)
  const service = new TaskService({
    ctx: context(new FakeController()),
    taskRoot: root,
    projectRoot: root,
    pollMs: 1000,
  })
  t.after(() => service.dispose())
  await assert.rejects(() => service.dispatch(OWNER, '', 'body'), /标题/)
  await assert.rejects(() => service.dispatch(OWNER, 'x'.repeat(81), 'body'), /80/)
  await assert.rejects(() => service.dispatch(OWNER, 'title', 'x'.repeat(24_001)), /24000/)
  await assert.rejects(
    () => service.dispatch({ kind: 'gui', sessionId: '../escape' }, 'title', 'body'),
    /GUI 会话无效/,
  )
  assert.deepEqual(await service.store.list(), [])
})

test('store keeps queue readable through concurrent mutations', async (t) => {
  const root = makeRoot(t)
  const store = new TaskStore(root)
  await Promise.all([1, 2, 3, 4].map((index) => store.mutate((rows) => {
    rows.push(makeRow(`0000000${index}`, OWNER))
  })))
  assert.equal((await store.list()).length, 4)
})

test('trigger-owned tasks execute cleanly and notify admin with trigger prefix', async (t) => {
  const root = makeRoot(t)
  const controller = new FakeController()
  const notified = []
  const control = {
    async request(path, body) {
      notified.push({ path, body })
      return { data: { ok: true }, httpStatus: 200 }
    },
  }
  const service = new TaskService({
    ctx: context(controller),
    taskRoot: root,
    projectRoot: root,
    control,
    pollMs: 1000,
  })
  t.after(() => service.dispose())

  await insert(service, 'f00df00d', { kind: 'trigger', sessionId: 'wechat-trigger' }, {
    title: '微信触发：VIP 群（关键词命中）',
    instructions: '分析最新消息并拟回复',
    trigger: { chatKey: 'group:123@chatroom', sender: 'VIP', reason: '关键词命中', notifyAdmin: true },
  })
  await service.tick()
  const done = await waitFor(async () => {
    const row = await service.adminDetail('f00df00d')
    return row.state === 'completed' ? row : null
  })
  assert.equal(done.ownerKind, 'trigger')
  assert.equal(done.trigger?.chatKey, 'group:123@chatroom')
  assert.equal(notified.length, 1)
  assert.equal(notified[0].path, '/control/notify')
  assert.match(notified[0].body.text, /^微信触发任务 #f00df00d 完成/)
})

test('control-client exposes all v2 paths and only auto-discovers token on loopback', (t) => {
  for (const path of [
    '/control/send', '/control/read', '/control/memory', '/control/schedule', '/control/notify',
    '/control/voices', '/control/card', '/control/copilot', '/control/crm', '/control/intel',
    '/control/remote', '/control/channels', '/control/draft', '/control/takeover',
    '/control/outbox/flush', '/control/triggers', '/control/mcp', '/control/offsets',
  ]) {
    assert.ok(CONTROL_PATHS.has(path), `missing path ${path}`)
  }

  const root = makeRoot(t)
  writeFileSync(join(root, 'bot_config.json'), JSON.stringify({ control_token: 'local_auto_tok_123456' }))

  assert.equal(isLoopbackControlUrl('http://127.0.0.1:36060/control/send'), true)
  assert.equal(isLoopbackControlUrl('https://remote.example.com/control/send'), false)

  const auto = resolveLocalControlToken({
    projectRoot: root,
    controlUrl: 'http://127.0.0.1:36060/control/send',
    controlToken: '',
  })
  assert.equal(auto.token, 'local_auto_tok_123456')
  assert.equal(auto.source, 'auto')

  const remote = resolveLocalControlToken({
    projectRoot: root,
    controlUrl: 'https://remote.example.com/control/send',
    controlToken: '',
  })
  assert.equal(remote.token, '')
  assert.equal(remote.source, 'none')

  const explicit = resolveLocalControlToken({
    projectRoot: root,
    controlUrl: 'http://127.0.0.1:36060/control/send',
    controlToken: 'manual_tok',
  })
  assert.equal(explicit.token, 'manual_tok')
  assert.equal(explicit.source, 'config')
})
