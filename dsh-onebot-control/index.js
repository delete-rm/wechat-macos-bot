/**
 * Narrow control surface for the local onebot WeChat bot.
 *
 * Deliberately does NOT inject WeChat, touch Frida, or read chat storage. The
 * only two capabilities are the bot's own HTTP health endpoint and wxbot.sh.
 * That keeps a compromised or confused model from doing anything the user
 * could not already do by running the script themselves.
 */

import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { isAbsolute, join, resolve } from 'node:path'
import { homedir } from 'node:os'
import { fileURLToPath } from 'node:url'
import Schema from '@deepseek-ai/schemastery'

export const inject = ['tools']

const DEFAULT_HEALTH_URL = 'http://127.0.0.1:36060/health'
const DEFAULT_CONTROL_URL = 'http://127.0.0.1:36060/control/send'
const MAX_COMMAND_OUTPUT = 16_000
const PLUGIN_DIR = fileURLToPath(new URL('.', import.meta.url))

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

export const Config = Schema.object({
  projectRoot: Schema.string()
    .description('包含 wxbot.sh 和 bot.py 的目录。留空时自动使用插件上一级目录。')
    .default(''),
  healthUrl: Schema.string()
    .description('bot 健康接口。默认 http://127.0.0.1:36060/health')
    .default(DEFAULT_HEALTH_URL),
  controlUrl: Schema.string()
    .description('受控发送接口。默认 http://127.0.0.1:36060/control/send')
    .default(DEFAULT_CONTROL_URL),
  controlToken: Schema.string()
    .description('与 bot_config.json 的 control_token 相同。留空则只能查看状态，不能发送。')
    .default(''),
  maxSendChars: Schema.number()
    .description('单条发送的最大字数。')
    .min(1).max(2000)
    .default(500),
  commandTimeoutSeconds: Schema.number()
    .description('启动或停止命令的超时时间（秒）。')
    .min(5).max(180)
    .default(45),
})

export function apply(ctx, config = {}) {
  const settings = {
    projectRoot: resolveProjectRoot(config.projectRoot),
    healthUrl: String(config.healthUrl || DEFAULT_HEALTH_URL),
    controlUrl: String(config.controlUrl || DEFAULT_CONTROL_URL),
    controlToken: String(config.controlToken || '').trim(),
    maxSendChars: clampInt(config.maxSendChars, 500, 1, 2000),
    commandTimeoutSeconds: clampInt(config.commandTimeoutSeconds, 45, 5, 180),
  }

  const register = (definition) => {
    ctx.effect(() => ctx.tools.register(definition), `dsh-onebot-control: ${definition.name}`)
  }

  register({
    name: 'onebot_status',
    description:
      'Read whether the local onebot WeChat bot is alive, how long since its last inbound '
      + 'event, what conversation windows are open, and whether its send outbox is backed up. '
      + 'This is read-only and never starts or stops WeChat.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: textOutput('Bot health and queue status.'),
    async execute() {
      try {
        const health = await readHealth(settings.healthUrl)
        return JSON.stringify({ ok: true, health })
      } catch (error) {
        return JSON.stringify({
          ok: false,
          error: `bot 健康接口不可用：${error.message}`,
          hint: '运行 onebot_start 启动补丁版微信和 bot，或确认 bot.py 是否监听 36060。',
        })
      }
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
      try {
        const script = assertSafeScript(settings.projectRoot)
        const result = await run(script, ['start'], settings.commandTimeoutSeconds, settings.projectRoot)
        return JSON.stringify({ ok: result.ok, step: 'start', ...result })
      } catch (error) {
        return JSON.stringify({ ok: false, error: error.message })
      }
    },
  })

  register({
    name: 'onebot_stop',
    description:
      'Stop only the patched bot instance via wxbot.sh stop. The normal WeChat app is left '
      + 'running and is never killed by name.',
    parameters: { type: 'object', properties: {}, additionalProperties: false },
    output: textOutput('Stop result and remaining component checks.'),
    async execute() {
      try {
        const script = assertSafeScript(settings.projectRoot)
        const result = await run(script, ['stop'], settings.commandTimeoutSeconds, settings.projectRoot)
        return JSON.stringify({ ok: result.ok, step: 'stop', ...result })
      } catch (error) {
        return JSON.stringify({ ok: false, error: error.message })
      }
    },
  })

  register({
    name: 'onebot_send',
    description:
      'Send one text message to a specific WeChat chat through the bot\'s own transport. '
      + 'Requires an explicit target (wxid or group@chatroom) and does not accept media or @mentions.',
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
        const target = String(args.target || '').trim()
        const message = String(args.text || '').trim()
        if (!target) throw new Error('必须提供 target（wxid 或 group@chatroom）')
        if (!message) throw new Error('text 不能为空')
        if (message.length > settings.maxSendChars) {
          throw new Error(`text 超过 ${settings.maxSendChars} 字上限`)
        }
        if (/[\r\n]/.test(message)) throw new Error('一次只发一条，text 不能包含换行')
        if (!settings.controlToken) {
          throw new Error('未配置 controlToken；先在 bot_config.json 生成 control_token，并填入插件设置')
        }
        const response = await fetch(settings.controlUrl, {
          method: 'POST',
          headers: {
            'content-type': 'application/json',
            authorization: `Bearer ${settings.controlToken}`,
          },
          body: JSON.stringify({ target, text: message }),
        })
        const body = await response.text()
        let payload
        try {
          payload = JSON.parse(body)
        } catch {
          throw new Error(`发送接口返回非 JSON（HTTP ${response.status}）：${body.slice(0, 200)}`)
        }
        return JSON.stringify({
          ...payload,
          httpStatus: response.status,
          target,
          chars: message.length,
        })
      } catch (error) {
        return JSON.stringify({ ok: false, error: error.message })
      }
    },
  })
}
