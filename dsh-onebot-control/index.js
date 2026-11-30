/**
 * Narrow control surface for the local onebot WeChat bot.
 *
 * Deliberately does NOT inject WeChat, touch Frida, or read chat storage. The
 * control tools only call the bot's own loopback HTTP API with its separate
 * bearer token. That keeps a compromised or confused model from doing anything
 * the user could not already do by running the bot themselves.
 */

import { execFile } from 'node:child_process'
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { isAbsolute, join, resolve } from 'node:path'
import { homedir } from 'node:os'
import { fileURLToPath } from 'node:url'
import Schema from '@deepseek-ai/schemastery'

import { registerAdminRoutes } from './admin.js'
import { createControlClient } from './control-client.js'
import { TaskService } from './tasks.js'
import * as clawbot from 'wechat-clawbot'

export { ControlRequestError, deriveControlBase } from './control-client.js'

/** Our tools plus everything the embedded ClawBot service injects. */
export const inject = [...new Set(['tools', ...clawbot.inject])]

const DEFAULT_HEALTH_URL = 'http://127.0.0.1:36060/health'
const DEFAULT_CONTROL_URL = 'http://127.0.0.1:36060/control/send'
const MAX_COMMAND_OUTPUT = 16_000
const PLUGIN_DIR = fileURLToPath(new URL('.', import.meta.url))
const ACCOUNT_FILE = /\.json$/
const INDEXED_ACCOUNT = /^[A-Za-z0-9._@-]+$/
const MAX_BUBBLES = 5
const MAX_AT = 5

const text = (value) => [{ type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value, null, 2) }]
const textOutput = (description) => ({
  schema: { type: 'string', description },
  render: (_args, value) => text(value),
})

function expandHome(path) {
  const value = String(path || '').trim()
  if (!value) return ''
  if (value === '~') return homedir()
  if (value.startsWith('~/')) return join(homedir(), value.slice(2))
  return value
}

function resolveProjectRoot(configured) {
  const root = resolve(expandHome(configured) || resolve(PLUGIN_DIR, '..'))
  if (!isAbsolute(root)) throw new Error('projectRoot 必须是绝对路径')
  return root
}

/**
 * The GUI writes to the bot's state directory. Keep the queue there too, so
 * both frontends always see one file instead of two independent task lists.
 */
function resolveTaskRoot(projectRoot, configured) {
  if (configured) {
    return isAbsolute(configured) ? configured : resolve(projectRoot, configured)
  }
  let state = ''
  try {
    const raw = JSON.parse(readFileSync(join(projectRoot, 'bot_config.json'), 'utf8'))
    state = String(raw?.state_dir || '').trim()
  } catch {
    state = ''
  }
  return join(state ? resolve(projectRoot, state) : projectRoot, '.wechatbot-tasks')
}

function assertSafeScript(root) {
  const script = join(root, 'wxbot.sh')
  if (!existsSync(script)) throw new Error(`找不到 wxbot.sh：${script}`)
  return script
}

function clampInt(value, fallback, low, high) {
  const parsed = Number.parseInt(value, 10)
  if (!Number.isFinite(parsed)) return fallback
  return Math.max(low, Math.min(high, parsed))
}

/** Unwrap a Loader volatile reference; plain values pass through. */
function liveValue(value) {
  return value !== null && typeof value === 'object' && typeof value.get === 'function'
    ? value.get()
    : value
}

/** Run a file directly with an argv array: no shell, so no injection surface. */
function run(file, args, timeoutSeconds, cwd) {
  return new Promise((resolvePromise) => {
    const timeout = Math.max(5, Math.min(180, Number(timeoutSeconds) || 45)) * 1000
    execFile(file, args, {
      cwd,
      timeout,
      maxBuffer: 4 * 1024 * 1024,
      encoding: 'utf8',
      env: { ...process.env, LC_ALL: 'C' },
    }, (error, stdout, stderr) => {
      const output = `${stdout || ''}${stderr || ''}`.trim()
      resolvePromise({
        ok: !error,
        code: error?.code ?? 0,
        signal: error?.signal ?? null,
        output: output.length > MAX_COMMAND_OUTPUT
          ? `${output.slice(0, MAX_COMMAND_OUTPUT)}\n…（输出已截断）`
          : output,
      })
    })
  })
}

async function readHealth(url, timeoutSeconds = 8) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), Math.max(2, timeoutSeconds) * 1000)
  try {
    const response = await fetch(url, { signal: controller.signal, headers: { accept: 'application/json' } })
    const body = await response.text()
    if (!response.ok) throw new Error(`健康接口返回 HTTP ${response.status}: ${body.slice(0, 200)}`)
    try {
      return JSON.parse(body)
    } catch {
      throw new Error(`健康接口不是 JSON：${body.slice(0, 200)}`)
    }
  } finally {
    clearTimeout(timer)
  }
}

function clawbotStateDir() {
  const explicit = String(process.env.CLAWBOT_STATE_DIR || '').trim()
  if (explicit) return explicit
  const home = String(process.env.DSH_HOME || '').trim() || join(homedir(), '.dsh')
  return join(home, 'clawbot')
}

/**
 * Whether a ClawBot account is bound, and how many.
 *
 * Deliberately no ids, no token, no savedAt: the card only needs "is this
 * usable", and the model must not receive a WeChat user id just because it
 * asked for bot health. The account id would also identify the owner in logs.
 */
export function accountStatus() {
  const dir = join(clawbotStateDir(), 'accounts')
  let names
  try {
    names = readdirSync(dir)
  } catch {
    return { bound: false, count: 0 }
  }
  let count = 0
  for (const name of names) {
    if (!ACCOUNT_FILE.test(name) || name.endsWith('.sync.json') || name.endsWith('.context-tokens.json')) continue
    const id = name.slice(0, -'.json'.length)
    if (!INDEXED_ACCOUNT.test(id)) continue
    try {
      const data = JSON.parse(readFileSync(join(dir, name), 'utf-8'))
      if (typeof data.token === 'string' && data.token.length > 0) count += 1
    } catch {
      // An unreadable file is not a usable binding; leave it uncounted.
    }
  }
  return { bound: count > 0, count }
}

function failureJson(error) {
  return JSON.stringify({
    ok: false,
    error: String(error?.message || error || '控制接口调用失败'),
    httpStatus: Number.isInteger(error?.httpStatus) ? error.httpStatus : null,
  })
}

async function controlJson(client, path, body, extra = {}) {
  try {
    const result = await client.request(path, body)
    return JSON.stringify({ ...result.data, ...extra, httpStatus: result.httpStatus })
  } catch (error) {
    return failureJson(error)
  }
}

function cleanLine(value, label, maxLength) {
  const string = typeof value === 'string' ? value : ''
  if (!string.trim()) throw new Error(`${label} 不能为空`)
  if (/[\r\n]/.test(string)) throw new Error(`${label} 不能包含换行`)
  if (string.length > maxLength) throw new Error(`${label} 超过 ${maxLength} 字上限`)
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(string)) {
    throw new Error(`${label} 包含控制字符`)
  }
  return string.trim()
}

function cleanMultiline(value, label, maxLength) {
  const string = typeof value === 'string' ? value : ''
  if (!string.trim()) throw new Error(`${label} 不能为空`)
  if (string.length > maxLength) throw new Error(`${label} 超过 ${maxLength} 字上限`)
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(string)) {
    throw new Error(`${label} 包含控制字符`)
  }
  return string.trim()
}

function cleanTarget(value) {
  let target = String(value ?? '').trim()
  target = target.replace(/^(?:group|user):/, '').trim()
  if (!target) throw new Error('必须提供 target（wxid_... 或 ...@chatroom）')
  if (target.length > 128) throw new Error('target 超过 128 字上限')
  if (/\s/.test(target) || /[\u0000-\u001f\u007f]/.test(target)) {
    throw new Error('target 格式无效')
  }
  return target
}

function cleanAt(value, target) {
  if (value === undefined || value === null) return []
  if (!Array.isArray(value)) throw new Error('at 必须是 wxid 数组')
  if (value.length > MAX_AT) throw new Error(`一次最多 @ ${MAX_AT} 个人`)
  const output = []
  for (const item of value) {
    const wxid = String(item ?? '').trim()
    if (!wxid) continue
    if (wxid.length > 80 || /\s/.test(wxid) || /[\u0000-\u001f\u007f]/.test(wxid)) {
      throw new Error('at 里有无效 wxid')
    }
    if (!output.includes(wxid)) output.push(wxid)
  }
  if (output.length > 0 && !target.endsWith('@chatroom')) {
    throw new Error('at 只能用于群聊（target 以 @chatroom 结尾）')
  }
  return output
}

function cleanMediaPath(value) {
  const path = String(value ?? '').trim()
  if (!path) throw new Error('path 不能为空')
  if (path.length > 512) throw new Error('path 超过 512 字上限')
  if (/[\r\n\u0000]/.test(path)) throw new Error('path 格式无效')
  const normalized = path.replace(/\\/g, '/')
  if (normalized.startsWith('/') || /^[A-Za-z]:\//.test(normalized)) {
    throw new Error('path 必须是 control_media_dir 内的相对路径，不接受绝对路径')
  }
  if (normalized.split('/').includes('..')) {
    throw new Error('path 不能包含 ..')
  }
  return normalized
}

function cleanFileName(value) {
  if (value === undefined || value === null || String(value).trim() === '') return ''
  const name = cleanLine(value, 'file_name', 96)
  if (name.includes('/') || name.includes('\\')) throw new Error('file_name 不能包含路径分隔符')
  return name
}

function integerInRange(value, label, low, high, fallback) {
  if (value === undefined || value === null || value === '') return fallback
  const parsed = Number(value)
  if (!Number.isInteger(parsed) || parsed < low || parsed > high) {
    throw new Error(`${label} 必须是 ${low}-${high} 的整数`)
  }
  return parsed
}

function cleanChatKey(value) {
  const chat = String(value ?? '').trim()
  if (chat.length > 128) throw new Error('chat 超过 128 字上限')
  if (
    !/^group:[A-Za-z0-9_-]+@chatroom$/.test(chat)
    && !/^user:(?:wxid_[A-Za-z0-9_-]{1,60}|\d{5,20})$/.test(chat)
  ) {
    throw new Error('chat 必须是 group:<id>@chatroom 或 user:<wxid>')
  }
  return chat
}

function textSendBody(args, maxChars) {
  const target = cleanTarget(args.target)
  const at = cleanAt(args.at, target)
  const hasText = args.text !== undefined
  const hasBubbles = args.bubbles !== undefined
  if (hasText && hasBubbles) throw new Error('text 和 bubbles 每次只能选一种')
  const body = { target }
  if (hasBubbles) {
    if (!Array.isArray(args.bubbles)) throw new Error('bubbles 必须是字符串数组')
    if (args.bubbles.length > MAX_BUBBLES) throw new Error(`一次最多 ${MAX_BUBBLES} 个气泡`)
    const bubbles = []
    for (const item of args.bubbles) {
      const bubble = typeof item === 'string' ? item : ''
      if (!bubble.trim()) continue
      if (/[\r\n]/.test(bubble)) throw new Error('每个气泡不能包含换行')
      if (bubble.length > maxChars) throw new Error(`每个气泡不能超过 ${maxChars} 字`)
      bubbles.push(bubble.trim())
    }
    if (bubbles.length === 0) throw new Error('bubbles 不能全为空')
    body.bubbles = bubbles
  } else {
    body.text = cleanLine(args.text, 'text', maxChars)
  }
  if (at.length > 0) body.at = at
  return {
    body,
    target,
    chars: body.text
      ? body.text.length
      : body.bubbles.reduce((sum, item) => sum + item.length, 0),
  }
}

function mediaBody(args) {
  const target = cleanTarget(args.target)
  const at = cleanAt(args.at, target)
  const body = { target }
  if (at.length > 0) body.at = at
  return { body, target }
}

function scheduleTargets(value) {
  let raw = value
  if (typeof raw === 'string') raw = [raw]
  if (!Array.isArray(raw)) throw new Error('targets 必须是数组，或提供 target 字符串')
  if (raw.length > 5) throw new Error('一次最多发给 5 个目标')
  const output = []
  for (const item of raw) {
    const target = cleanTarget(item)
    if (!output.includes(target)) output.push(target)
  }
  if (output.length === 0) throw new Error('至少需要一个提醒目标')
  return output
}

function readBody(args) {
  const body = {}
  if (args.chat !== undefined) {
    body.chat = cleanChatKey(args.chat)
    body.limit = integerInRange(args.limit, 'limit', 1, 200, 50)
  } else if (args.limit !== undefined) {
    throw new Error('列出会话时不需要 limit；指定 chat 后再用 limit')
  }
  if (args.query !== undefined) {
    const query = String(args.query ?? '').trim()
    if (query.length > 200) throw new Error('query 超过 200 字上限')
    body.query = query
  }
  return body
}

function memoryBody(args) {
  const body = {}
  if (args.query !== undefined) body.query = cleanLine(args.query, 'query', 200)
  if (args.person !== undefined) body.person = cleanLine(args.person, 'person', 128)
  body.limit = integerInRange(args.limit, 'limit', 1, 20, 8)
  return body
}

function scheduleBody(args) {
  const action = String(args.action ?? '').trim().toLowerCase()
  if (action === 'list') {
    return { action: 'list', ...(args.all === true ? { all: true } : {}) }
  }
  if (action === 'add') {
    return {
      action: 'add',
      targets: scheduleTargets(args.targets ?? args.target),
      text: cleanMultiline(args.text, 'text', 2000),
      when: cleanLine(args.when, 'when', 64),
    }
  }
  if (action === 'cancel') {
    const id = cleanLine(args.id, 'id', 64)
    if (!/^[A-Za-z0-9_-]+$/.test(id)) throw new Error('id 格式无效')
    return { action: 'cancel', id }
  }
  throw new Error('action 只能是 list、add 或 cancel')
}

function taskAction(args) {
  const action = String(args.action ?? '').trim().toLowerCase()
  if (!['dispatch', 'status', 'logs', 'artifact', 'cancel'].includes(action)) {
    throw new Error('action 只能是 dispatch、status、logs、artifact 或 cancel')
  }
  const id = String(args.id ?? '').replace(/^#/, '').trim()
  if (action !== 'dispatch' && action !== 'status') {
    if (!id) throw new Error(`${action} 需要任务 id`)
    if (!/^[a-f0-9]{8}$/.test(id)) throw new Error('任务 id 格式无效')
  }
  if (action === 'status' && id && !/^[a-f0-9]{8}$/.test(id)) throw new Error('任务 id 格式无效')
  if (action === 'dispatch') {
    return {
      action,
      title: cleanLine(args.title, 'title', 80),
      instructions: cleanMultiline(args.instructions, 'instructions', 24_000),
    }
  }
  if (action === 'artifact') {
    const name = String(args.name ?? '').trim()
    if (!name) throw new Error('artifact 需要产物名称')
    if (name.length > 240 || /[\u0000-\u001f\u007f]/.test(name)) throw new Error('产物名称无效')
    return { action, id, name }
  }
  if (action === 'logs') {
    const beforeSeq = args.beforeSeq === undefined ? undefined : Number(args.beforeSeq)
    if (beforeSeq !== undefined && !Number.isSafeInteger(beforeSeq)) throw new Error('beforeSeq 必须是整数')
    return { action, id, ...(beforeSeq === undefined ? {} : { beforeSeq }) }
  }
  return { action, id: id || '' }
}

const OnebotConfig = Schema.object({
  projectRoot: Schema.string()
    .description('包含 wxbot.sh 和 bot.py 的目录。留空时自动使用插件上一级目录。')
    .default(''),
  healthUrl: Schema.string()
    .description('bot 健康接口。默认 http://127.0.0.1:36060/health')
    .default(DEFAULT_HEALTH_URL),
  controlUrl: Schema.string()
    .description('受控发送接口。其他控制路由从该地址去掉 /control/send 后推导。默认 http://127.0.0.1:36060/control/send')
    .default(DEFAULT_CONTROL_URL),
  controlToken: Schema.string()
    .description('与 bot_config.json 的 control_token 相同。控制工具和卡片代理都用它；留空则只能查看状态。')
    .default(''),
  controlTimeoutMs: Schema.number()
    .description('调用本机 bot 控制接口的超时时间（毫秒）。')
    .min(2000).max(120000)
    .default(30000),
  maxSendChars: Schema.number()
    .description('单个文本气泡的最大字数；bot 端硬上限为 500。')
    .min(1).max(500)
    .default(500),
  commandTimeoutSeconds: Schema.number()
    .description('启动或停止命令的超时时间（秒）。')
    .min(5).max(180)
    .default(45),
  agentPreset: Schema.string()
    .description('后台任务使用的 DSH agent preset。默认 standard。')
    .default('standard'),
  taskRoot: Schema.string()
    .description('任务队列目录。留空 = bot 的 <state_dir>/.wechatbot-tasks；相对路径相对 projectRoot。')
    .default(''),
  taskPollSeconds: Schema.number()
    .description('后台任务队列巡检间隔（秒）。')
    .min(1).max(60)
    .default(3),
  taskMaxConcurrent: Schema.number()
    .description('同时运行的后台任务数，最多 2 个。')
    .min(1).max(2)
    .default(1),
})

/**
 * One schema for both halves.
 *
 * ClawBot's own fields are spread in verbatim so their `.volatile()` markers
 * survive: the host only lets the card edit live fields, and re-declaring them
 * here would silently turn model/allowlist edits into cold restarts. Its
 * defaults stay its own — `clawbot.apply` already normalises whatever it is
 * handed, and this schema is for the form, not for the service row.
 */
export const Config = Schema.object({
  ...clawbot.Config.dict,
  ...OnebotConfig.dict,
})

export function apply(ctx, config = {}) {
  // Mount the ClawBot service from this row instead of a second Loader row.
  //
  // WeChat ClawBot ships its own browser half and unconditionally registers a
  // `plugins.bundle.config` card keyed by its package name. A separate
  // `wechat-clawbot` row would therefore paint a second card next to ours, and
  // there is no supported switch to suppress it. Calling its `apply` here keeps
  // the whole service (login watcher, tools, guidance) while the only client
  // bundle remains this package's — one product, one card.
  const disposeClawbot = clawbot.apply(ctx, config)

  const settings = {
    projectRoot: resolveProjectRoot(liveValue(config.projectRoot)),
    healthUrl: String(liveValue(config.healthUrl) || DEFAULT_HEALTH_URL),
    controlUrl: String(liveValue(config.controlUrl) || DEFAULT_CONTROL_URL),
    controlToken: String(liveValue(config.controlToken) || '').trim(),
    controlTimeoutMs: clampInt(liveValue(config.controlTimeoutMs), 30_000, 2_000, 120_000),
    maxSendChars: clampInt(liveValue(config.maxSendChars), 500, 1, 500),
    commandTimeoutSeconds: clampInt(liveValue(config.commandTimeoutSeconds), 45, 5, 180),
    agentPreset: String(liveValue(config.agentPreset) || 'standard').trim() || 'standard',
    taskRoot: String(liveValue(config.taskRoot) || '').trim(),
    taskPollSeconds: clampInt(liveValue(config.taskPollSeconds), 3, 1, 60),
    taskMaxConcurrent: clampInt(liveValue(config.taskMaxConcurrent), 1, 1, 2),
  }
  const control = createControlClient(settings)
  const tasks = new TaskService({
    ctx,
    taskRoot: resolveTaskRoot(settings.projectRoot, settings.taskRoot),
    projectRoot: settings.projectRoot,
    agentPreset: settings.agentPreset,
    control,
    pollMs: settings.taskPollSeconds * 1000,
    maxConcurrent: settings.taskMaxConcurrent,
    log: (message) => console.warn(`[dsh-onebot-control] ${message}`),
  })
  ctx.effect(() => {
    tasks.start()
    return () => tasks.dispose()
  }, 'dsh-onebot-control: background tasks')

  const register = (definition) => {
    ctx.effect(() => ctx.tools.register(definition), `dsh-onebot-control: ${definition.name}`)
  }

  /** Health plus the ClawBot binding state, without ids or tokens. */
  const snapshot = async () => {
    const binding = accountStatus()
    try {
      return { ok: true, clawbot: binding, health: await readHealth(settings.healthUrl) }
    } catch (error) {
      return {
        ok: false,
        clawbot: binding,
        error: `bot 健康接口不可用：${error.message}`,
        hint: '运行 onebot_start 启动补丁版微信和 bot，或确认 bot.py 是否监听 36060。',
      }
    }
  }

  const startBot = async () => {
    try {
      const script = assertSafeScript(settings.projectRoot)
      const result = await run(script, ['start'], settings.commandTimeoutSeconds, settings.projectRoot)
      return { ok: result.ok, step: 'start', ...result }
    } catch (error) {
      return { ok: false, step: 'start', error: error.message }
    }
  }

  const stopBot = async () => {
    try {
      const script = assertSafeScript(settings.projectRoot)
      const result = await run(script, ['stop'], settings.commandTimeoutSeconds, settings.projectRoot)
      return { ok: result.ok, step: 'stop', ...result }
    } catch (error) {
      return { ok: false, step: 'stop', error: error.message }
    }
  }

  registerAdminRoutes(ctx, {
    status: snapshot,
    start: startBot,
    stop: stopBot,
    accountStatus,
    controlRequest: control.request,
    tasks,
  })

  register({
    name: 'onebot_status',
    description:
      'Read whether the local onebot WeChat bot is alive, how long since its last inbound '
      + 'event, what conversation windows are open, and whether its send outbox is backed up. '
      + 'This is read-only and never starts or stops WeChat.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: textOutput('Bot health and queue status.'),
    async execute() {
      return JSON.stringify(await snapshot())
    },
  })

  register({
    name: 'onebot_start',
    description:
      'Start the patched WeChat client and the onebot bridge via wxbot.sh start. '
      + 'Does not touch the user\'s normal /Applications/WeChat.app.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: textOutput('Start result and component checks.'),
    async execute() {
      return JSON.stringify(await startBot())
    },
  })

  register({
    name: 'onebot_stop',
    description:
      'Stop only the patched bot instance via wxbot.sh stop. The normal WeChat app is left '
      + 'running and is never killed by name.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: textOutput('Stop result and component checks.'),
    async execute() {
      return JSON.stringify(await stopBot())
    },
  })

  register({
    name: 'wechat_read',
    description:
      'Read-only view of the bot\'s own transcript: list known chats, or read the tail of one '
      + 'chat. chat must be "group:<id>@chatroom" or "user:<wxid>"; limit is 1-200. '
      + 'This never opens WeChat storage or the WeChat database. Messages returned here enter '
      + 'the model context, so request only the conversation you need.',
    parameters: {
      type: 'object',
      properties: {
        chat: {
          type: 'string',
          description: 'Chat key, group:<id>@chatroom or user:<wxid>. Omit to list known chats.',
        },
        query: {
          type: 'string',
          description: 'When listing, filter chat name/key/last text (max 200 chars).',
        },
        limit: {
          type: 'integer',
          minimum: 1,
          maximum: 200,
          description: 'Number of tail messages when chat is set. Default 50.',
        },
      },
      additionalProperties: false,
    },
    output: textOutput('Transcript chat list or message tail as JSON.'),
    async execute(args = {}) {
      try {
        return await controlJson(control, '/control/read', readBody(args))
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_send',
    description:
      'Send one line of text, or up to 5 bubbles, to an existing WeChat chat through the bot. '
      + 'target is a raw wxid_... or ...@chatroom id. at is group-only and accepts at most 5 wxids. '
      + 'Each bubble must be one line and no longer than the configured limit (500 max). '
      + 'Cannot mix text with image, file, or sticker; use wechat_send_image, '
      + 'wechat_send_file, or wechat_send_sticker for those. Requires controlToken.',
    parameters: {
      type: 'object',
      properties: {
        target: {
          type: 'string',
          description: 'Exact wxid for a private chat, or group id ending in @chatroom.',
        },
        text: {
          type: 'string',
          description: 'One-line plain text. Mutually exclusive with bubbles.',
        },
        bubbles: {
          type: 'array',
          items: { type: 'string' },
          maxItems: 5,
          description: 'Up to 5 separate text messages. Each must be one line.',
        },
        at: {
          type: 'array',
          items: { type: 'string' },
          maxItems: 5,
          description: 'Wxids to @mention. Group chats only.',
        },
      },
      required: ['target'],
      additionalProperties: false,
    },
    output: textOutput('Send result as JSON.'),
    async execute(args = {}) {
      try {
        const prepared = textSendBody(args, settings.maxSendChars)
        return await controlJson(control, '/control/send', prepared.body, {
          target: prepared.target,
          chars: prepared.chars,
        })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_send_image',
    description:
      'Send an image through the bot. path must be a relative path inside the bot\'s '
      + 'control_media_dir, never an absolute path; the backend also checks the real path, '
      + 'extension, and size (10 MB default). at is group-only, max 5. '
      + 'This tool does not accept text, files, or native WeChat favorite stickers.',
    parameters: {
      type: 'object',
      properties: {
        target: { type: 'string', description: 'Raw wxid or ...@chatroom id.' },
        path: {
          type: 'string',
          description: 'Relative path inside control_media_dir. Absolute paths and .. are rejected.',
        },
        at: {
          type: 'array',
          items: { type: 'string' },
          maxItems: 5,
          description: 'Wxids to @mention. Group chats only.',
        },
      },
      required: ['target', 'path'],
      additionalProperties: false,
    },
    output: textOutput('Image send result as JSON.'),
    async execute(args = {}) {
      try {
        const prepared = mediaBody(args)
        prepared.body.image = cleanMediaPath(args.path)
        return await controlJson(control, '/control/send', prepared.body, { target: prepared.target })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_send_file',
    description:
      'Send a file through the bot. path must be a relative path inside control_media_dir; '
      + 'absolute paths and .. are rejected. The backend checks extension and size (25 MB default). '
      + 'file_name is optional display text. at is group-only, max 5. Cannot mix with text or images.',
    parameters: {
      type: 'object',
      properties: {
        target: { type: 'string', description: 'Raw wxid or ...@chatroom id.' },
        path: {
          type: 'string',
          description: 'Relative path inside control_media_dir. Absolute paths and .. are rejected.',
        },
        file_name: {
          type: 'string',
          description: 'Optional display file name, no path separators, max 96 chars.',
        },
        at: {
          type: 'array',
          items: { type: 'string' },
          maxItems: 5,
          description: 'Wxids to @mention. Group chats only.',
        },
      },
      required: ['target', 'path'],
      additionalProperties: false,
    },
    output: textOutput('File send result as JSON.'),
    async execute(args = {}) {
      try {
        const prepared = mediaBody(args)
        prepared.body.file = cleanMediaPath(args.path)
        const fileName = cleanFileName(args.file_name)
        if (fileName) prepared.body.file_name = fileName
        return await controlJson(control, '/control/send', prepared.body, { target: prepared.target })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_send_sticker',
    description:
      'Send one sticker already learned by the bot, selected by its local StickerBook key or name. '
      + 'This sends an image file from the bot state directory and works without a native sendemoji '
      + 'seed. It cannot list stickers. at is group-only, max 5. Use wechat_send_native_sticker for '
      + 'WeChat favorite stickers. Requires controlToken.',
    parameters: {
      type: 'object',
      properties: {
        target: { type: 'string', description: 'Raw wxid or ...@chatroom id.' },
        query: {
          type: 'string',
          description: 'Exact sticker key, or a name/description the bot has learned.',
        },
        at: {
          type: 'array',
          items: { type: 'string' },
          maxItems: 5,
          description: 'Wxids to @mention. Group chats only.',
        },
      },
      required: ['target', 'query'],
      additionalProperties: false,
    },
    output: textOutput('Sticker send result as JSON.'),
    async execute(args = {}) {
      try {
        const prepared = mediaBody(args)
        prepared.body.sticker = cleanLine(args.query, 'query', 160)
        return await controlJson(control, '/control/send', prepared.body, { target: prepared.target })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_send_native_sticker',
    description:
      'Send one native WeChat favorite sticker via the patched onebot sendemoji path. query must be '
      + 'a learned StickerBook md5:<32 hex> key or a learned sticker name. The first send requires '
      + 'the patched client to have observed a manual text/sticker send so a seed and envelope exist. '
      + 'A successful result means the sticker task was submitted; WeChat does not provide a text echo '
      + 'for native stickers. Cannot mix with text, media, or @. Requires controlToken.',
    parameters: {
      type: 'object',
      properties: {
        target: { type: 'string', description: 'Raw wxid or ...@chatroom id.' },
        query: {
          type: 'string',
          description: 'Exact md5:<32 hex> key, or a sticker name the bot has learned.',
        },
      },
      required: ['target', 'query'],
      additionalProperties: false,
    },
    output: textOutput('Native sticker submission result as JSON.'),
    async execute(args = {}) {
      try {
        const target = cleanTarget(args.target)
        const query = cleanLine(args.query, 'query', 160)
        return await controlJson(control, '/control/send', {
          target,
          native_sticker: query,
        }, { target })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_memory',
    description:
      'Read-only query of the bot\'s MEMORY.md and optional person profile. This only returns '
      + 'memory entries and learned profile statements; it does not read the WeChat database or '
      + 'send anything. limit is 1-20.',
    parameters: {
      type: 'object',
      properties: {
        query: { type: 'string', description: 'Filter memory entries by text or timestamp (max 200).' },
        limit: { type: 'integer', minimum: 1, maximum: 20, description: 'Maximum entries. Default 8.' },
        person: {
          type: 'string',
          description: 'Optional display name or wxid whose learned profile should be included.',
        },
      },
      additionalProperties: false,
    },
    output: textOutput('Memory digest and entries as JSON.'),
    async execute(args = {}) {
      try {
        return await controlJson(control, '/control/memory', memoryBody(args))
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_schedule',
    description:
      'List, add, or cancel persistent one-off WeChat reminders owned by the bot process. '
      + 'add accepts target or targets (max 5), text, and when as HH:MM or '
      + 'YYYY-MM-DD HH:MM / ISO time. cancel needs id. This is for reminders only; use '
      + 'wechat_task to run a longer background task in DSH.',
    parameters: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['list', 'add', 'cancel'] },
        target: { type: 'string', description: 'Single wxid or ...@chatroom for add.' },
        targets: {
          type: 'array',
          items: { type: 'string' },
          maxItems: 5,
          description: 'Up to 5 reminder targets for add.',
        },
        text: { type: 'string', description: 'Reminder text for add, max 2000 chars.' },
        when: {
          type: 'string',
          description: 'HH:MM (next occurrence) or YYYY-MM-DD HH:MM / ISO time.',
        },
        id: { type: 'string', description: 'Reminder id for cancel.' },
        all: { type: 'boolean', description: 'When listing, include completed/cancelled rows.' },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: textOutput('Reminder list/add/cancel result as JSON.'),
    async execute(args = {}) {
      try {
        return await controlJson(control, '/control/schedule', scheduleBody(args))
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_task',
    description:
      'Dispatch a persistent background task to a fresh DSH session, or inspect/cancel your own '
      + 'tasks. dispatch needs title (max 80 chars) and instructions (max 24000 chars). status '
      + 'without id lists recent tasks; logs returns paginated tool events; artifact previews a '
      + 'text artifact up to 64 KiB. Tasks produced by the local GUI are visible in its task panel '
      + 'but are not owned by this DSH session. The task runs with the configured agent preset and '
      + 'can use DSH tools; it does not bypass DSH approvals or read WeChat storage.',
    parameters: {
      type: 'object',
      properties: {
        action: {
          type: 'string',
          enum: ['dispatch', 'status', 'logs', 'artifact', 'cancel'],
          description: 'Operation to perform.',
        },
        title: { type: 'string', description: 'Short task title for dispatch (max 80 chars).' },
        instructions: {
          type: 'string',
          description: 'Task requirements and constraints for dispatch (max 24000 chars).',
        },
        id: { type: 'string', description: 'Task id, with or without a leading #.' },
        name: { type: 'string', description: 'Artifact name for action=artifact.' },
        beforeSeq: {
          type: 'integer',
          description: 'Return only log rows older than this event sequence.',
        },
      },
      required: ['action'],
      additionalProperties: false,
    },
    output: textOutput('Task list, task detail, artifact preview, or cancellation result as JSON.'),
    async execute(args = {}, exec = {}) {
      try {
        const request = taskAction(args)
        const sessionId = String(exec?.agent?.id || '').trim()
        if (!sessionId) throw new Error('无法确定当前 DSH 会话（缺少 exec.agent.id）')
        const owner = { kind: 'dsh', sessionId }
        if (request.action === 'dispatch') {
          return JSON.stringify({
            ok: true,
            task: await tasks.dispatch(owner, request.title, request.instructions),
          })
        }
        if (!request.id && request.action === 'status') {
          return JSON.stringify({ ok: true, tasks: await tasks.list(owner, true) })
        }
        if (request.action === 'status') {
          return JSON.stringify({ ok: true, task: await tasks.detail(owner, request.id) })
        }
        if (request.action === 'logs') {
          const task = await tasks.detail(owner, request.id)
          const rows = task.logs || []
          const page = rows
            .filter((row) => request.beforeSeq === undefined || Number(row.seq) < request.beforeSeq)
            .slice(-20)
          return JSON.stringify({ ok: true, taskId: task.id, state: task.state, logs: page })
        }
        if (request.action === 'artifact') {
          return JSON.stringify({
            ok: true,
            ...await tasks.artifact(owner, request.id, request.name),
          })
        }
        return JSON.stringify({ ok: true, task: await tasks.cancel(owner, request.id) })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'wechat_notify_admin',
    description:
      'Send one line of text to the bot administrator. The recipient comes only from admin_target '
      + 'in bot_config.json; this tool has no target parameter and cannot choose a chat. '
      + 'Requires admin_target to be configured. Text must be one line, max 500 chars.',
    parameters: {
      type: 'object',
      properties: {
        text: { type: 'string', description: 'One-line notification text.' },
      },
      required: ['text'],
      additionalProperties: false,
    },
    output: textOutput('Admin notification result as JSON.'),
    async execute(args = {}) {
      try {
        return await controlJson(control, '/control/notify', {
          text: cleanLine(args.text, 'text', 500),
        })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  register({
    name: 'onebot_send',
    description:
      'Compatibility alias for wechat_send text-only calls. Sends one line of plain text to an '
      + 'explicit wxid or ...@chatroom target. It rejects newlines and media; use wechat_send for '
      + 'bubbles/@mentions, or the dedicated image/file/sticker tools.',
    parameters: {
      type: 'object',
      properties: {
        target: {
          type: 'string',
          description: 'Exact wxid for a private chat, or group id ending in @chatroom.',
        },
        text: {
          type: 'string',
          description: 'Plain text to send. No Markdown conversion is performed.',
        },
      },
      required: ['target', 'text'],
      additionalProperties: false,
    },
    output: textOutput('Send result.'),
    async execute(args = {}) {
      try {
        const prepared = textSendBody({ target: args.target, text: args.text }, settings.maxSendChars)
        return await controlJson(control, '/control/send', prepared.body, {
          target: prepared.target,
          chars: prepared.chars,
        })
      } catch (error) {
        return failureJson(error)
      }
    },
  })

  return disposeClawbot
}
