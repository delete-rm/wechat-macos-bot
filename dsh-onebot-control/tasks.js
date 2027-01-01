/**
 * Persistent background tasks for the local WeChat bot.
 *
 * The GUI and this plugin share one JSON queue under
 * <state_dir>/.wechatbot-tasks. The GUI only enqueues; this module owns the
 * single executor and drives a real DSH session through sessionController.
 * Nothing here opens a shell or reads the WeChat database.
 */

import { randomUUID } from 'node:crypto'
import {
  closeSync,
  constants,
  fstatSync,
  lstatSync,
  mkdirSync,
  openSync,
  readFileSync,
  readSync,
  readdirSync,
  realpathSync,
  renameSync,
  rmSync,
  statSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs'
import { dirname, join, relative, resolve, sep } from 'node:path'

const MAX_TITLE = 80
const MAX_INSTRUCTIONS = 24_000
const MAX_LOGS = 80
const MAX_PREVIEW_BYTES = 64 * 1024
const MAX_TASKS = 500
const MAX_ARTIFACTS = 200
const LOCK_STALE_MS = 15_000
const LOCK_WAIT_MS = 4_000
const LEASE_MS = 90_000
const WAIT_SLICE_MS = 20_000
const MAX_TASK_AGE_MS = 24 * 60 * 60 * 1000
const TASK_ID = /^[a-f0-9]{8}$/
const SAFE_OWNER = /^[A-Za-z0-9._:@-]{1,160}$/

const ACTIVE_STATES = new Set(['queued', 'starting', 'running', 'waiting_input'])
const FINAL_STATES = new Set(['completed', 'failed', 'cancelled', 'timed_out', 'unknown', 'not_started'])
const REFRESH_STATES = new Set(['waiting_input', 'timed_out', 'unknown', 'not_started'])

const delay = (ms) => new Promise((resolvePromise) => setTimeout(resolvePromise, ms))

function cleanLine(value, label, maxLength) {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) throw new Error(`${label} 不能为空`)
  if (/[\r\n]/.test(text)) throw new Error(`${label} 不能包含换行`)
  if (text.length > maxLength) throw new Error(`${label} 超过 ${maxLength} 字上限`)
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(text)) {
    throw new Error(`${label} 包含控制字符`)
  }
  return text
}

function cleanMultiline(value, label, maxLength) {
  const text = typeof value === 'string' ? value.trim() : ''
  if (!text) throw new Error(`${label} 不能为空`)
  if (text.length > maxLength) throw new Error(`${label} 超过 ${maxLength} 字上限`)
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(text)) {
    throw new Error(`${label} 包含控制字符`)
  }
  return text
}

function cleanOwner(owner) {
  const kind = String(owner?.kind || '').trim()
  const sessionId = String(owner?.sessionId || '').trim()
  if (kind !== 'dsh' && kind !== 'gui' && kind !== 'trigger') throw new Error('任务所有者无效')
  if (kind === 'dsh' && !SAFE_OWNER.test(sessionId)) throw new Error('DSH 会话无效')
  if (kind === 'gui' && sessionId && !SAFE_OWNER.test(sessionId)) throw new Error('GUI 会话无效')
  if (kind === 'trigger' && sessionId && !SAFE_OWNER.test(sessionId)) throw new Error('触发会话无效')
  const fallback = kind === 'trigger' ? 'wechat-trigger' : 'gui'
  return { kind, sessionId: kind === 'dsh' ? sessionId : (sessionId || fallback) }
}

function sameOwner(job, owner) {
  return job?.owner?.kind === owner.kind && job?.owner?.sessionId === owner.sessionId
}

function newId(rows) {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const id = randomUUID().replace(/-/g, '').slice(0, 8)
    if (!rows.some((row) => row.id === id)) return id
  }
  throw new Error('无法生成任务编号')
}

async function lockFile(path) {
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 })
  const deadline = Date.now() + LOCK_WAIT_MS
  for (;;) {
    try {
      const fd = openSync(path, 'wx', 0o600)
      try {
        writeFileSync(fd, JSON.stringify({ pid: process.pid, at: Date.now() }))
      } finally {
        closeSync(fd)
      }
      return
    } catch (error) {
      if (error?.code !== 'EEXIST') throw error
      try {
        const stat = statSync(path)
        if (Date.now() - stat.mtimeMs > LOCK_STALE_MS) {
          unlinkSync(path)
          continue
        }
      } catch {
        continue
      }
      if (Date.now() >= deadline) throw new Error('任务存储正在被另一个进程使用，请稍后重试')
      await delay(40)
    }
  }
}

function unlockFile(path) {
  try {
    unlinkSync(path)
  } catch {
    // Another process may have removed a stale lock after our write finished.
  }
}

function readQueue(path) {
  let parsed
  try {
    parsed = JSON.parse(readFileSync(path, 'utf8'))
  } catch (error) {
    if (error?.code === 'ENOENT') return []
    throw new Error(`任务队列读取失败：${error.message}`)
  }
  const rows = Array.isArray(parsed) ? parsed : parsed?.items
  if (!Array.isArray(rows)) throw new Error('任务队列格式无效')
  return rows.filter((row) => row && typeof row === 'object' && TASK_ID.test(String(row.id || '')))
}

function writeQueue(path, rows) {
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 })
  const tmp = `${path}.${process.pid}.${randomUUID()}.tmp`
  try {
    writeFileSync(tmp, JSON.stringify({ version: 1, items: rows }, null, 1), { mode: 0o600 })
    renameSync(tmp, path)
  } finally {
    rmSync(tmp, { force: true })
  }
}

export class TaskStore {
  constructor(root) {
    this.root = resolve(String(root || ''))
    this.path = join(this.root, 'tasks.json')
    this.lockPath = join(this.root, 'tasks.lock')
  }

  async list() {
    return readQueue(this.path)
  }

  async mutate(change) {
    await lockFile(this.lockPath)
    try {
      const rows = readQueue(this.path)
      const result = await change(rows)
      writeQueue(this.path, rows.slice(-MAX_TASKS))
      return result
    } finally {
      unlockFile(this.lockPath)
    }
  }
}

export class TaskArtifacts {
  constructor(root) {
    this.root = resolve(String(root || ''))
  }

  directory(id, create = false) {
    if (!TASK_ID.test(String(id || ''))) throw new Error('任务编号无效')
    if (create) mkdirSync(this.root, { recursive: true, mode: 0o700 })
    let root
    try {
      root = realpathSync(this.root)
    } catch {
      return null
    }
    const dir = join(root, id)
    if (create) mkdirSync(dir, { recursive: true, mode: 0o700 })
    let stat
    try {
      stat = lstatSync(dir)
    } catch {
      return null
    }
    if (!stat.isDirectory() || stat.isSymbolicLink()) throw new Error('任务产物目录必须是普通目录')
    const real = realpathSync(dir)
    if (real !== dir || !real.startsWith(root + sep)) throw new Error('任务产物目录越界')
    return real
  }

  ensure(id) {
    return this.directory(id, true)
  }

  files(id) {
    let root
    try {
      root = this.directory(id)
    } catch {
      return []
    }
    if (!root) return []
    const items = []
    const walk = (dir, prefix, depth) => {
      if (depth > 8 || items.length >= MAX_ARTIFACTS) return
      let entries
      try {
        entries = readdirSync(dir, { withFileTypes: true })
      } catch {
        return
      }
      for (const entry of entries) {
        if (items.length >= MAX_ARTIFACTS) return
        const path = join(dir, entry.name)
        const name = prefix ? `${prefix}/${entry.name}` : entry.name
        let stat
        try {
          stat = lstatSync(path)
        } catch {
          continue
        }
        if (stat.isSymbolicLink()) continue
        if (stat.isDirectory()) {
          walk(path, name, depth + 1)
        } else if (stat.isFile() && stat.nlink === 1) {
          items.push({ name, bytes: stat.size, path })
        }
      }
    }
    walk(root, '', 0)
    return items
  }

  preview(file) {
    if (!file || !Number.isInteger(file.bytes) || file.bytes > MAX_PREVIEW_BYTES) {
      throw new Error('产物超过 64 KiB，无法在聊天中预览')
    }
    if (realpathSync(file.path) !== file.path) throw new Error('产物路径已变化')
    const fd = openSync(file.path, constants.O_RDONLY | (constants.O_NOFOLLOW || 0))
    try {
      const stat = fstatSync(fd)
      if (!stat.isFile() || stat.nlink !== 1) throw new Error('产物路径已变化')
      const data = Buffer.alloc(MAX_PREVIEW_BYTES + 1)
      const length = readSync(fd, data, 0, data.length, 0)
      if (length > MAX_PREVIEW_BYTES || data.subarray(0, length).includes(0)) {
        throw new Error('此产物不适合在聊天中预览')
      }
      return new TextDecoder('utf-8', { fatal: true }).decode(data.subarray(0, length))
    } finally {
      closeSync(fd)
    }
  }
}

function assistantText(events) {
  let latest = ''
  let latestSeq = -Infinity
  for (const event of events) {
    if (event?.type !== 'assistant/message' || event.data?.interrupted === true) continue
    const seq = Number.isSafeInteger(event.seq) ? event.seq : 0
    if (seq <= latestSeq) continue
    const blocks = event?.data?.message?.content ?? event?.data?.content ?? []
    const value = blocks.filter((block) => block.type === 'text').map((block) => block.text).join('\n').trim()
    if (value) {
      latest = value
      latestSeq = seq
    }
  }
  return latest
}

function publicTask(job, detail = false) {
  const base = {
    id: job.id,
    title: job.title,
    state: job.state,
    ownerKind: job.owner?.kind || '',
    createdAt: job.createdAt || 0,
    updatedAt: job.updatedAt || 0,
    startedAt: job.startedAt || 0,
    finishedAt: job.finishedAt || 0,
    result: String(job.result || '').slice(0, 4000),
    error: String(job.error || '').slice(0, 1600),
    cancelRequested: job.cancelRequested === true,
    trigger: job.trigger && typeof job.trigger === 'object' ? {
      chatKey: String(job.trigger.chatKey || ''),
      sender: String(job.trigger.sender || ''),
      reason: String(job.trigger.reason || ''),
    } : null,
    artifactCount: Array.isArray(job.artifacts) ? job.artifacts.length : 0,
    logCount: Array.isArray(job.logs) ? job.logs.length : 0,
  }
  if (!detail) return base
  return {
    ...base,
    instructions: String(job.instructions || ''),
    logs: Array.isArray(job.logs) ? job.logs.slice(-MAX_LOGS) : [],
    artifacts: Array.isArray(job.artifacts)
      ? job.artifacts.slice(0, MAX_ARTIFACTS).map((item) => ({ name: item.name, bytes: item.bytes }))
      : [],
  }
}

export class TaskService {
  constructor(options = {}) {
    const taskRoot = resolve(String(options.taskRoot || ''))
    if (!options.taskRoot) throw new Error('任务目录不能为空')
    this.ctx = options.ctx
    this.projectRoot = resolve(String(options.projectRoot || ''))
    this.agentPreset = String(options.agentPreset || 'standard')
    this.control = options.control || null
    this.maxConcurrent = Math.max(1, Math.min(2, Number(options.maxConcurrent) || 1))
    this.pollMs = Math.max(1000, Math.min(60_000, Number(options.pollMs) || 3000))
    this.store = new TaskStore(taskRoot)
    this.artifacts = new TaskArtifacts(join(taskRoot, 'artifacts'))
    this.active = new Map()
    this.ticking = false
    this.disposed = false
    this.timer = null
    this.lastError = ''
    this.log = typeof options.log === 'function' ? options.log : () => {}
  }

  start() {
    if (this.timer || this.disposed) return
    this.timer = setInterval(() => {
      void this.tick().catch((error) => {
        this.lastError = error.message
        this.log(`task tick: ${error.message}`)
      })
    }, this.pollMs)
    this.timer.unref?.()
    void this.tick().catch((error) => {
      this.lastError = error.message
      this.log(`task tick: ${error.message}`)
    })
  }

  dispose() {
    this.disposed = true
    if (this.timer !== null) clearInterval(this.timer)
    this.timer = null
    for (const entry of this.active.values()) entry.abort.abort(new Error('插件正在卸载'))
  }

  async tick() {
    if (this.disposed || this.ticking) return
    this.ticking = true
    try {
      await this.recover()
      while (!this.disposed && this.active.size < this.maxConcurrent) {
        const claimed = await this.claimNext()
        if (!claimed) break
        // run() installs its active entry before its first await, so this still
        // reserves a concurrency slot while allowing queue claims to proceed.
        void this.run(claimed).catch((error) => {
          this.lastError = error.message
          this.log(`task run: ${error.message}`)
        })
      }
    } finally {
      this.ticking = false
    }
  }

  async dispatch(owner, title, instructions) {
    const clean = cleanOwner(owner)
    const cleanTitle = cleanLine(title, '标题', MAX_TITLE)
    const body = cleanMultiline(instructions, '任务要求', MAX_INSTRUCTIONS)
    const job = await this.store.mutate((rows) => {
      const now = Date.now()
      const row = {
        id: newId(rows),
        title: cleanTitle,
        instructions: body,
        state: 'queued',
        owner: clean,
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
      }
      rows.push(row)
      return row
    })
    setImmediate(() => {
      void this.tick().catch((error) => {
        this.lastError = error.message
        this.log(`task dispatch: ${error.message}`)
      })
    })
    return publicTask(job)
  }

  async list(owner, includeAll = false) {
    const clean = cleanOwner(owner)
    const rows = await this.store.list()
    return this.select(rows.filter((row) => sameOwner(row, clean)), includeAll, 100)
  }

  /** Local admin view: every owner's tasks, including finished ones. */
  async adminList(includeAll = true) {
    return this.select(await this.store.list(), includeAll, 100)
  }

  select(rows, includeAll, limit) {
    return rows
      .filter((row) => includeAll || ACTIVE_STATES.has(row.state) || row.cancelRequested)
      .sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0))
      .slice(0, limit)
      .map((row) => publicTask(row))
  }

  async detail(owner, id) {
    const clean = cleanOwner(owner)
    return this.taskDetail(id, clean)
  }

  /** Local admin detail has no owner filter; the DSH tool still uses detail(). */
  async adminDetail(id) {
    return this.taskDetail(id, null)
  }

  async taskDetail(id, owner) {
    const wanted = String(id || '').replace(/^#/, '')
    if (!TASK_ID.test(wanted)) throw new Error('任务编号无效')
    let job = (await this.store.list()).find((row) => row.id === wanted)
    if (!job || (owner && !sameOwner(job, owner))) throw new Error('找不到这项任务')
    await this.refreshStale(job)
    job = (await this.store.list()).find((row) => row.id === wanted)
    if (!job || (owner && !sameOwner(job, owner))) throw new Error('找不到这项任务')
    const files = this.artifacts.files(job.id)
    if (files.length !== (job.artifacts || []).length) {
      await this.store.mutate((rows) => {
        const row = rows.find((item) => item.id === wanted)
        if (row) row.artifacts = files.map(({ name, bytes }) => ({ name, bytes }))
      })
      job.artifacts = files.map(({ name, bytes }) => ({ name, bytes }))
    }
    return publicTask(job, true)
  }

  /**
   * Refresh a task that once waited for input but may have finished later.
   * Compare state and request id before writing, so a concurrent executor
   * cannot have its newer outcome overwritten by this older read.
   */
  async refreshStale(job) {
    if (!REFRESH_STATES.has(job.state) || !job.sessionId || !job.requestId) return
    if (this.active.has(job.id)) return
    try {
      const outcome = await this.inspectReply(job.sessionId, job)
      const current = (await this.store.list()).find((row) => row.id === job.id)
      if (!current || current.state !== job.state || current.requestId !== job.requestId) return
      if (['completed', 'failed', 'cancelled'].includes(outcome.state)) {
        await this.settle(job.id, outcome)
      }
    } catch {
      // The saved detail is still useful when its old DSH session is gone.
    }
  }

  async artifact(owner, id, name) {
    const detail = await this.detail(owner, id)
    const wanted = String(name || '').trim()
    if (!wanted) throw new Error('请提供产物名称')
    const files = this.artifacts.files(String(id || '').replace(/^#/, ''))
    const file = files.find((item) => item.name === wanted)
    if (!file) throw new Error('没有这份任务产物')
    return {
      taskId: detail.id,
      name: file.name,
      bytes: file.bytes,
      content: this.artifacts.preview(file),
    }
  }

  async cancel(owner, id) {
    const clean = cleanOwner(owner)
    return this.cancelTask(id, clean)
  }

  async adminCancel(id) {
    return this.cancelTask(id, null)
  }

  async cancelTask(id, owner) {
    const wanted = String(id || '').replace(/^#/, '')
    if (!TASK_ID.test(wanted)) throw new Error('任务编号无效')
    const existing = (await this.store.list()).find((row) => row.id === wanted)
    if (!existing || (owner && !sameOwner(existing, owner))) throw new Error('找不到这项任务')
    if (FINAL_STATES.has(existing.state)) throw new Error('这项任务已经结束')
    const active = this.active.get(wanted)
    const sessionId = active?.sessionId || active?.job?.sessionId || existing.sessionId
    if (sessionId) {
      try {
        await this.ctx.get('sessionController')?.cancel?.({ sessionId })
      } catch {
        // The flag below is still authoritative for the local waiter.
      }
    }
    active?.abort.abort(new Error('任务已取消'))
    const job = await this.store.mutate((rows) => {
      const row = rows.find((item) => item.id === wanted)
      if (!row) throw new Error('找不到这项任务')
      if (FINAL_STATES.has(row.state)) return row
      row.cancelRequested = true
      row.updatedAt = Date.now()
      if (row.state === 'queued' || row.state === 'waiting_input') {
        row.state = 'cancelled'
        row.finishedAt = row.updatedAt
        row.error = '已取消'
      }
      return row
    })
    return publicTask(job)
  }

  async claimNext() {
    return this.store.mutate((rows) => {
      const now = Date.now()
      const job = rows
        .filter((row) => row.state === 'queued')
        .sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0))[0]
      if (!job) return null
      job.state = 'starting'
      job.startedAt = job.startedAt || now
      job.updatedAt = now
      job.runnerPid = process.pid
      job.leaseUntil = now + LEASE_MS
      return { ...job }
    })
  }

  async update(id, patch) {
    return this.store.mutate((rows) => {
      const row = rows.find((item) => item.id === id)
      if (!row) throw new Error('任务记录已不存在')
      Object.assign(row, patch, { updatedAt: Date.now() })
      return { ...row }
    })
  }

  async recover() {
    const now = Date.now()
    const rows = await this.store.list()
    for (const job of rows) {
      if (!['starting', 'running'].includes(job.state) || this.active.has(job.id)) continue
      if (Number(job.leaseUntil || 0) > now) continue
      if (job.sessionId && job.requestId) {
        try {
          const outcome = await this.inspectReply(job.sessionId, job)
          if (outcome.state === 'completed' || outcome.state === 'failed' || outcome.state === 'cancelled') {
            await this.settle(job.id, outcome)
            continue
          }
        } catch {
          // Fall through to unknown: never replay a task that may have run.
        }
      }
      await this.settle(job.id, {
        state: 'unknown',
        result: String(job.result || ''),
        error: 'DSH 插件重启后无法确认原会话；为避免重复副作用，任务没有自动重跑。',
        logs: Array.isArray(job.logs) ? job.logs : [],
      })
    }
  }

  async inspectReply(sessionId, job, throughSeq, signal = new AbortController().signal) {
    const controller = this.ctx.get('sessionController')
    if (!controller?.events || !job.requestId) return { state: 'unknown', result: '', logs: [] }
    const sourceOf = (event) => event.data?.source ?? event.data?.message?.source
    const ownPrompt = (event) => event.type === 'user/message' && sourceOf(event)?.rpcId === job.requestId
    const afterSeq = Number.isSafeInteger(job.afterSeq) ? job.afterSeq : -1
    const events = new Map()
    let beforeSeq
    let truncated = false
    if (Number.isSafeInteger(throughSeq) && throughSeq <= afterSeq) {
      return { state: 'not_started', result: '', logs: [] }
    }
    for (let pageIndex = 0; pageIndex < 12; pageIndex += 1) {
      const page = await controller.events({
        address: { kind: 'session', sessionId },
        ...(Number.isSafeInteger(throughSeq) ? { throughSeq } : {}),
        ...(beforeSeq === undefined ? {} : { beforeSeq }),
        maxMessages: 80,
      }, signal)
      if (!Number.isSafeInteger(throughSeq)) throughSeq = page.cursor
      const records = (page.records || []).map((item) => item.event ?? item)
      let oldest = Infinity
      for (const event of records) {
        if (!Number.isSafeInteger(event.seq)) continue
        oldest = Math.min(oldest, event.seq)
        if (event.seq > afterSeq && (!Number.isSafeInteger(throughSeq) || event.seq <= throughSeq)) {
          events.set(event.seq, event)
        }
      }
      if (records.some(ownPrompt) || oldest <= afterSeq + 1 || !page.hasMore) {
        truncated = false
        break
      }
      truncated = true
      if (!Number.isSafeInteger(oldest) || oldest >= (beforeSeq ?? Infinity)) break
      beforeSeq = oldest
    }
    const sorted = [...events.values()].sort((a, b) => a.seq - b.seq)
    const at = sorted.findIndex(ownPrompt)
    if (at < 0) return { state: truncated ? 'unknown' : 'not_started', result: '', logs: [] }
    const following = sorted.slice(at + 1)
    const boundary = following.findIndex((event) => event.type === 'turn/end' || event.type === 'turn/start'
      || (event.type === 'user/message' && (sourceOf(event)?.kind === 'user' || sourceOf(event)?.rpcId)))
    const records = boundary < 0 ? following : following.slice(0, boundary)
    const end = following[boundary]
    const reason = end?.type === 'turn/end' ? end.data?.reason : null
    const result = assistantText(records).slice(0, 48_000)
    const logs = records
      .filter((event) => ['tool/call', 'tool/result', 'approval/asked', 'approval/decided'].includes(event.type))
      .slice(-MAX_LOGS)
      .map((event) => {
        const data = event.data || {}
        const message = data.message || {}
        const content = Array.isArray(message.content)
          ? message.content.filter((block) => block.type === 'text').map((block) => block.text).join('\n')
          : ''
        return {
          seq: event.seq,
          type: event.type,
          ...(data.name ? { tool: data.name } : {}),
          ...(data.callId || message.toolCallId ? { callId: data.callId || message.toolCallId } : {}),
          ...(content ? { output: content.slice(0, 1000) } : {}),
          ...(message.isError ? { error: true } : {}),
        }
      })
    const state = reason?.kind === 'completed'
      ? 'completed'
      : reason && ['error', 'blocked'].includes(reason.kind)
        ? 'failed'
        : reason && ['aborted', 'cancelled'].includes(reason.kind)
          ? 'cancelled'
          : 'unknown'
    return {
      state,
      result,
      logs,
      settled: Boolean(reason),
      ...(state === 'failed'
        ? { error: String(reason.error?.message || 'DSH 执行失败').slice(0, 1200) }
        : {}),
    }
  }

  async settle(id, outcome) {
    const files = this.artifacts.files(id).map(({ name, bytes }) => ({ name, bytes }))
    const state = FINAL_STATES.has(outcome.state) ? outcome.state : 'unknown'
    const job = await this.update(id, {
      state,
      result: String(outcome.result || '').slice(0, 48_000),
      error: String(outcome.error || '').slice(0, 1600),
      logs: Array.isArray(outcome.logs) ? outcome.logs.slice(-MAX_LOGS) : [],
      artifacts: files,
      finishedAt: Date.now(),
      leaseUntil: 0,
    })
    await this.notify(job)
    return job
  }

  async notify(job) {
    if (!this.control || job.notifiedAt || !['completed', 'failed', 'cancelled', 'timed_out'].includes(job.state)) return
    if (job.trigger && job.trigger.notifyAdmin === false) return
    const label = {
      completed: '完成',
      failed: '失败',
      cancelled: '已取消',
      timed_out: '超时',
    }[job.state]
    const prefix = job.owner?.kind === 'trigger' ? '微信触发任务' : '微信任务'
    const text = `${prefix} #${job.id} ${label}：${job.title}`.slice(0, 500)
    try {
      await this.control.request('/control/notify', { text })
      await this.update(job.id, { notifiedAt: Date.now() })
    } catch (error) {
      this.log(`task notify: ${error.message}`)
    }
  }

  async run(job) {
    const abort = new AbortController()
    const entry = { job, abort, admitted: false }
    this.active.set(job.id, entry)
    const controller = this.ctx.get('sessionController')
    try {
      if (!controller) throw new Error('sessionController 不可用：当前 DSH profile 无法创建后台会话')
      const outputDir = this.artifacts.ensure(job.id)
      const created = await controller.create({ cwd: this.projectRoot, agentPreset: this.agentPreset })
      if (!created?.sessionId) throw new Error('DSH 没有返回会话 id')
      const sessionId = String(created.sessionId)
      const afterCreate = (await this.store.list()).find((row) => row.id === job.id)
      if (afterCreate?.cancelRequested || this.disposed) {
        await controller.cancel?.({ sessionId }).catch(() => {})
        await this.settle(job.id, {
          state: 'cancelled',
          result: '',
          error: '已取消',
          logs: [],
        })
        return
      }
      const state = await controller.state?.({ sessionId }, abort.signal)
      const afterSeq = Number.isSafeInteger(state?.cursor) ? state.cursor : -1
      const requestId = randomUUID()
      entry.sessionId = sessionId
      await this.update(job.id, {
        state: 'running',
        sessionId,
        requestId,
        afterSeq,
        leaseUntil: Date.now() + LEASE_MS,
      })
      const beforePrompt = (await this.store.list()).find((row) => row.id === job.id)
      if (beforePrompt?.cancelRequested || this.disposed) {
        await controller.cancel?.({ sessionId }).catch(() => {})
        await this.settle(job.id, {
          state: 'cancelled',
          result: '',
          error: '已取消',
          logs: [],
        })
        return
      }
      const header = job.owner?.kind === 'trigger' ? '# 微信事件自动唤醒任务' : '# 微信后台任务'
      const prompt = `${header}\n\n${job.instructions}\n\n`
        + `# 任务产物\n\n把报告、临时文件和下载放到这个目录：${outputDir}\n`
        + '不要修改 WeChat 数据库或写入 control_token。完成后给出简明结论和产物名称。'
      await controller.prompt({
        sessionId,
        mode: 'queue',
        requestId,
        content: [{ type: 'text', text: prompt }],
      }, abort.signal)
      entry.admitted = true
      try {
        await controller.rename?.({ sessionId, title: `微信任务 · ${job.title}` })
      } catch {
        // Renaming is cosmetic; a failed rename must not fail the task.
      }
      const deadline = Date.now() + MAX_TASK_AGE_MS
      let observed
      for (;;) {
        const current = (await this.store.list()).find((row) => row.id === job.id)
        if (current?.cancelRequested || this.disposed) {
          abort.abort(new Error('任务已取消'))
          await controller.cancel?.({ sessionId }).catch(() => {})
        }
        const remaining = deadline - Date.now()
        if (remaining <= 0) {
          observed = { reason: 'timeout', state: { cursor: -1 } }
          break
        }
        observed = await controller.wait({
          sessionId,
          timeoutMs: Math.min(WAIT_SLICE_MS, remaining),
          maxMessages: 40,
          afterSeq,
        }, abort.signal)
        await this.update(job.id, { leaseUntil: Date.now() + LEASE_MS })
        if (observed.reason !== 'timeout') break
      }
      if (observed.reason === 'input-required') {
        await this.update(job.id, {
          state: 'waiting_input',
          error: 'DSH 正在等待输入；请在对应会话里回复或取消任务。',
          leaseUntil: 0,
        })
        return
      }
      const outcome = await this.inspectReply(
        sessionId,
        { ...job, requestId, afterSeq },
        observed.state?.cursor,
        abort.signal,
      )
      if (outcome.state === 'unknown' && observed.reason === 'timeout') {
        outcome.state = 'timed_out'
        outcome.error = '任务超过 24 小时仍未完成'
      }
      if (outcome.state === 'cancelled' || abort.signal.aborted) {
        outcome.state = 'cancelled'
        outcome.error = '已取消'
      }
      await this.settle(job.id, outcome)
    } catch (error) {
      const current = (await this.store.list()).find((row) => row.id === job.id)
      const cancelled = current?.cancelRequested === true || /取消/.test(String(error?.message || ''))
      await this.settle(job.id, {
        state: cancelled ? 'cancelled' : (entry.admitted ? 'failed' : 'not_started'),
        result: '',
        error: String(error?.message || error).slice(0, 1200),
        logs: [],
      })
    } finally {
      this.active.delete(job.id)
    }
  }
}

export const taskConstants = {
  MAX_TITLE,
  MAX_INSTRUCTIONS,
  MAX_PREVIEW_BYTES,
  MAX_TASKS,
  MAX_ARTIFACTS,
}

export function taskRelative(root, path) {
  return relative(resolve(root), resolve(path))
}
