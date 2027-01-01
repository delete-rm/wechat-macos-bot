/**
 * Host-independent client for the bot's loopback /control/* API.
 *
 * Kept outside index.js so contract tests can import it without the DSH
 * runtime, and so every tool call shares one timeout, redaction and response
 * validation path.
 */

import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const CONTROL_TIMEOUT_MS = 30_000
export const CONTROL_PATHS = new Set([
  '/control/send',
  '/control/read',
  '/control/memory',
  '/control/schedule',
  '/control/notify',
  '/control/voices',
  '/control/card',
  '/control/copilot',
  '/control/crm',
  '/control/intel',
  '/control/remote',
  '/control/channels',
  '/control/draft',
  '/control/takeover',
  '/control/outbox/flush',
  '/control/triggers',
  '/control/mcp',
  '/control/offsets',
])
const SECRET_KEY = /^(?:control_?token|token|authorization|api_?key|secret|password)$/i

export class ControlRequestError extends Error {
  constructor(message, httpStatus = null) {
    super(message)
    this.name = 'ControlRequestError'
    this.httpStatus = Number.isInteger(httpStatus) ? httpStatus : null
  }
}

function clampInt(value, fallback, low, high) {
  const parsed = Number.parseInt(value, 10)
  if (!Number.isFinite(parsed)) return fallback
  return Math.max(low, Math.min(high, parsed))
}

function redactSecret(value, secret) {
  let output = String(value ?? '')
  if (secret) output = output.split(secret).join('[redacted]')
  return output.replace(/Bearer\s+[^\s"'`]+/gi, 'Bearer [redacted]')
}

/** The control API never returns the bearer token, but scrub it defensively. */
function sanitizeControlData(value, secret, depth = 0) {
  if (depth > 20) return null
  if (typeof value === 'string') return redactSecret(value, secret)
  if (value === null || typeof value !== 'object') return value
  if (Array.isArray(value)) return value.map((item) => sanitizeControlData(item, secret, depth + 1))
  const output = {}
  for (const [key, item] of Object.entries(value)) {
    if (SECRET_KEY.test(key)) continue
    output[key] = sanitizeControlData(item, secret, depth + 1)
  }
  return output
}

function payloadError(payload) {
  if (!payload || typeof payload !== 'object') return ''
  const candidate = payload.error ?? payload.message ?? payload.detail
  return typeof candidate === 'string' ? candidate : ''
}

/**
 * controlUrl points at POST /control/send. The other endpoints live beside it,
 * so callers configure one URL and this derives the rest.
 */
export function deriveControlBase(controlUrl) {
  const raw = String(controlUrl || '').trim()
  if (!raw) throw new ControlRequestError('controlUrl 未配置')
  let url
  try {
    url = new URL(raw)
  } catch {
    throw new ControlRequestError('controlUrl 必须是有效的 http(s) 地址')
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new ControlRequestError('controlUrl 只支持 http 或 https')
  }
  if (url.username || url.password) {
    throw new ControlRequestError('controlUrl 不应包含用户名或密码')
  }
  let pathname = url.pathname.replace(/\/+$/, '')
  if (pathname.endsWith('/control/send')) pathname = pathname.slice(0, -'/control/send'.length)
  return `${url.origin}${pathname}`
}

/** Only loopback targets are allowed to auto-discover bot_config.json's token. */
export function isLoopbackControlUrl(controlUrl) {
  try {
    const { hostname } = new URL(deriveControlBase(controlUrl))
    return hostname === '127.0.0.1' || hostname === 'localhost' || hostname === '[::1]'
  } catch {
    return false
  }
}

/**
 * Server-side local token auto-discovery: if controlToken is omitted and
 * controlUrl points to loopback, read control_token from <projectRoot>/bot_config.json.
 * Never returns the token to browser UI or model outputs.
 */
export function resolveLocalControlToken(settings = {}) {
  const explicit = String(settings.controlToken || '').trim()
  if (explicit) return { token: explicit, source: 'config' }
  if (settings.autoDiscoverToken === false) return { token: '', source: 'none' }
  const root = String(settings.projectRoot || '').trim()
  if (!root || !isLoopbackControlUrl(settings.controlUrl)) return { token: '', source: 'none' }
  try {
    const raw = JSON.parse(readFileSync(join(root, 'bot_config.json'), 'utf8'))
    const found = String(raw?.control_token || '').trim()
    if (found) return { token: found, source: 'auto' }
  } catch {
    // Missing or unreadable bot_config.json is normal before first setup.
  }
  return { token: '', source: 'none' }
}

export function createControlClient(settings) {
  const timeoutMs = clampInt(settings.controlTimeoutMs, CONTROL_TIMEOUT_MS, 2_000, 120_000)

  const currentAuth = () => resolveLocalControlToken(settings)

  async function request(path, body = {}) {
    if (!CONTROL_PATHS.has(path)) throw new ControlRequestError('不支持的控制接口')
    const { token } = currentAuth()
    if (!token) {
      throw new ControlRequestError(
        '未配置 controlToken；请先在 bot_config.json 生成 control_token（本机默认自动发现），或在插件设置里手动填入',
      )
    }
    const endpoint = `${deriveControlBase(settings.controlUrl)}${path}`
    const controller = new AbortController()
    // One timer covers both response headers and reading the body. A server
    // that sends headers then stalls must not pin a tool call forever.
    const timer = setTimeout(() => controller.abort(), timeoutMs)
    let response
    let payload = null
    try {
      response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          accept: 'application/json',
          'content-type': 'application/json',
          authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(body ?? {}),
        signal: controller.signal,
      })
      const raw = await response.text()
      if (raw.trim()) {
        try {
          payload = JSON.parse(raw)
        } catch {
          if (!response.ok) {
            throw new ControlRequestError(`控制接口返回 HTTP ${response.status}`, response.status)
          }
          throw new ControlRequestError('控制接口返回的不是 JSON 对象', response.status)
        }
      }
    } catch (error) {
      if (error instanceof ControlRequestError) throw error
      const message = controller.signal.aborted
        ? `控制接口超时（${Math.round(timeoutMs / 1000)} 秒）`
        : `无法连接 bot 控制接口：${redactSecret(error?.message || error, token)}`
      throw new ControlRequestError(message)
    } finally {
      clearTimeout(timer)
    }

    if (!response.ok) {
      const message = payloadError(payload) || `控制接口返回 HTTP ${response.status}`
      throw new ControlRequestError(redactSecret(message, token), response.status)
    }
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
      throw new ControlRequestError('控制接口返回的不是 JSON 对象', response.status)
    }
    if (payload.ok === false) {
      const message = payloadError(payload) || '控制接口拒绝了请求'
      throw new ControlRequestError(redactSecret(message, token), response.status >= 400 ? response.status : 502)
    }
    return {
      data: sanitizeControlData(payload, token),
      httpStatus: response.status,
    }
  }

  return {
    request,
    get hasToken() {
      return currentAuth().token.length > 0
    },
    get tokenSource() {
      return currentAuth().source
    },
  }
}
