/**
 * Local HTTP surface for the unified settings card.
 *
 * The card is a browser page: it cannot mint a QR code, cannot start a bot, and
 * cannot see whether onebot is alive. Those facts live here (or in a child
 * process), so the card asks this module.
 *
 * Login is delegated to wechat-clawbot's own `clawbot login` CLI rather than
 * re-implemented: that process already owns the polling state machine, the
 * "already bound" redirect, the expired-QR refresh, and the verify-code retry,
 * and it is the same code path the package documents. We only read its output:
 * the QR payload is the line it prints as a fallback link, and a verify-code
 * prompt becomes an input on the card. Credentials it writes are picked up by
 * the running plugin through its own state-directory watcher.
 */

import { spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'

const MAX_BODY_BYTES = 8 * 1024
const LOGIN_TIMEOUT_MS = 8 * 60_000
const QR_WAIT_MS = 45_000
/** One login at a time: a second QR would invalidate the one already scanned. */
let login = null

function send(res, status, body) {
  const text = JSON.stringify(body)
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
  })
  res.end(text)
}

async function readJsonBody(req) {
  const chunks = []
  let size = 0
  for await (const chunk of req) {
    size += chunk.length
    if (size > MAX_BODY_BYTES) throw new Error(`body larger than ${MAX_BODY_BYTES} bytes`)
    chunks.push(chunk)
  }
  if (size === 0) return {}
  const parsed = JSON.parse(Buffer.concat(chunks).toString('utf-8'))
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error('body must be a JSON object')
  }
  return parsed
}

function loopbackHost(host) {
  if (host === undefined) return false
  try {
    const { hostname } = new URL(`http://${host}`)
    return hostname === 'localhost' || hostname === '[::1]' || /^127(?:\.\d{1,3}){3}$/.test(hostname)
  } catch {
    return false
  }
}

function localRequest(req) {
  return loopbackHost(req.headers.host) && req.headers['sec-fetch-site'] !== 'cross-site'
}

function cardRequest(req) {
  if (!localRequest(req)) return false
  const type = String(req.headers['content-type'] || '')
  const origin = req.headers.origin
  const host = req.headers.host
  const sameSite = origin === undefined || origin === `http://${host}` || origin === `https://${host}`
  return type.startsWith('application/json') && sameSite
}

/** Strip the ANSI escapes qrcode-terminal emits, so matching stays simple. */
function plain(text) {
  return text.replace(/\x1b\[[0-9;]*m/g, '')
}

/**
 * Resolve the CLI entry of our wechat-clawbot dependency.
 *
 * The package's own `bin` map points at `lib/cli.js`; resolving the package
 * entry and walking to that file keeps working whether pnpm hoisted it as a
 * sibling (`profile/node_modules/wechat-clawbot`) or nested it under us.
 */
function clawbotCliPath() {
  const require = createRequire(import.meta.url)
  const entry = require.resolve('wechat-clawbot')
  return join(dirname(entry), 'cli.js')
}

/**
 * Spawn `clawbot login`.
 *
 * `process.execPath` is the Electron binary under DSH Desktop; the launcher
 * runs it with ELECTRON_RUN_AS_NODE=1, so the child needs the same flag to be a
 * plain Node process instead of a second GUI app. Under `dsh web` this is the
 * normal node binary and the flag is harmless.
 */
function spawnLogin() {
  const cli = clawbotCliPath()
  const child = spawn(process.execPath, [cli, 'login'], {
    env: {
      ...process.env,
      ELECTRON_RUN_AS_NODE: '1',
      CLAWBOT_LOG_LEVEL: process.env.CLAWBOT_LOG_LEVEL || 'warn',
    },
    stdio: ['pipe', 'pipe', 'pipe'],
  })
  const state = {
    child,
    state: 'starting',
    message: '正在向微信服务器申请二维码…',
    qrPayload: '',
    qrDataUrl: '',
    startedAt: Date.now(),
    error: '',
    timer: null,
    settled: false,
  }
  login = state
  state.timer = setTimeout(() => {
    if (state.settled) return
    state.error = '登录超时，请重试'
    state.state = 'failed'
    state.settled = true
    try { child.kill() } catch { /* already gone */ }
  }, LOGIN_TIMEOUT_MS)
  state.timer.unref?.()

  let buffer = ''
  const onData = (chunk) => {
    buffer += plain(chunk.toString('utf-8'))
    if (buffer.length > 64 * 1024) buffer = buffer.slice(-32 * 1024)
    observe(state, buffer)
  }
  child.stdout.on('data', onData)
  child.stderr.on('data', onData)
  child.on('error', (error) => {
    state.error = `启动 clawbot login 失败：${error.message}`
    state.state = 'failed'
  })
  child.on('exit', (code) => {
    if (state.timer !== null) clearTimeout(state.timer)
    if (state.state === 'confirmed') {
      state.settled = true
      return
    }
    if (state.state === 'failed') {
      state.settled = true
      return
    }
    // A clean exit after the CLI printed success; the plugin's watcher does the
    // rest. Anything else is a failure the card should show.
    if (code === 0 && /已将此 OpenClaw 连接到微信|现在打开微信/.test(buffer)) {
      state.state = 'confirmed'
      state.message = '已连接微信，可以给「微信ClawBot」发消息了'
    } else {
      state.state = 'failed'
      state.error = state.error || lastErrorLine(buffer) || `clawbot login 退出（${code}）`
    }
    state.settled = true
  })
  return state
}

function lastErrorLine(text) {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
  for (let i = lines.length - 1; i >= 0; i--) {
    if (/登录失败|失效|超时|错误|error|failed/i.test(lines[i])) return lines[i].slice(0, 240)
  }
  return ''
}

function observe(state, text) {
  if (state.state === 'failed' || state.state === 'confirmed') return
  // The QR payload is what qrcode-terminal was asked to encode. The CLI prints
  // it as a fallback link; taking it here avoids re-parsing block art.
  const link = /^(https?:\/\/\S+)$/m.exec(text)
  if (link !== null && state.qrPayload !== link[1]) {
    state.qrPayload = link[1]
    // A refreshed QR is a different payload. Drop the rendered PNG so the next
    // status poll redraws it; keeping the old data URL would leave the card
    // showing a QR the server has already retired.
    state.qrDataUrl = ''
    state.state = 'waiting'
    state.message = '用手机微信「扫一扫」扫描二维码'
  }
  if (/正在验证/.test(text)) {
    state.state = 'scanned'
    state.message = '已扫码，正在等待手机确认…'
  }
  if (/输入手机微信显示的数字/.test(text)) {
    state.state = 'need_verifycode'
    state.message = '手机微信显示了一组数字，请在下面填入'
  }
  if (/二维码(已过期|已更新)/.test(text)) {
    state.state = 'waiting'
    state.message = '二维码已刷新，请重新扫描'
  }
  if (/已将此 OpenClaw 连接到微信|现在打开微信/.test(text)) {
    state.state = 'confirmed'
    state.message = '已连接微信，可以给「微信ClawBot」发消息了'
  }
  if (/登录失败|多次输入错误|连接流程已停止/.test(text)) {
    state.state = 'failed'
    state.error = lastErrorLine(text) || '登录失败'
  }
}

/** Render the payload as a PNG data URL; the card only needs an <img>. */
async function renderQr(payload) {
  const require = createRequire(import.meta.url)
  let QRCode
  try {
    QRCode = require('qrcode')
  } catch (error) {
    throw new Error(`找不到 qrcode（应由本插件依赖安装）：${error.message}`)
  }
  return QRCode.toDataURL(payload, { errorCorrectionLevel: 'M', margin: 2, width: 320 })
}

function publicLogin(state, account) {
  if (state === null) return { state: 'idle', account }
  return {
    state: state.state,
    message: state.message,
    error: state.error,
    qrDataUrl: state.qrDataUrl,
    startedAt: state.startedAt,
    account,
  }
}

async function postLogin(card) {
  if (login !== null && (login.state === 'waiting' || login.state === 'scanned' || login.state === 'need_verifycode')) {
    return publicLogin(login, card.accountStatus())
  }
  if (login !== null && !login.settled && login.state === 'starting') {
    return publicLogin(login, card.accountStatus())
  }
  const state = spawnLogin()
  // Wait for the QR (or an early failure) before answering, so the card's first
  // poll already has an image instead of flashing an empty box.
  const deadline = Date.now() + QR_WAIT_MS
  while (Date.now() < deadline && state.state === 'starting') {
    await new Promise((resolve) => setTimeout(resolve, 200))
  }
  if (state.state === 'failed') return publicLogin(state, card.accountStatus())
  if (state.qrPayload) state.qrDataUrl = await renderQr(state.qrPayload)
  return publicLogin(state, card.accountStatus())
}

function cancelLogin() {
  if (login === null) return
  if (login.timer !== null) clearTimeout(login.timer)
  try { login.child.stdin.end() } catch { /* not open */ }
  try { login.child.kill() } catch { /* already gone */ }
  login = null
}

export function registerAdminRoutes(ctx, deps) {
  ctx.effect(() => () => cancelLogin(), 'dsh-onebot-control: login child cleanup')

  const register = (path, handler) => {
    ctx.inject(['webServer'], (scoped) => {
      scoped.effect(() => scoped.webServer.register({
        kind: 'exact',
        path,
        async handler(req, res) {
          if (!localRequest(req)) {
            send(res, 403, { ok: false, message: '只接受运行 DSH 这台电脑上的页面请求' })
            return
          }
          try {
            await handler(req, res)
          } catch (error) {
            send(res, 500, { ok: false, message: String(error?.message ?? error).slice(0, 300) })
          }
        },
      }), `dsh-onebot-control: ${path}`)
    })
  }

  /** GET: everything the card's top half shows, in one call. */
  register('/plugins/onebot/status', async (_req, res) => {
    send(res, 200, { ok: true, ...await deps.status(), clawbot: deps.accountStatus() })
  })

  register('/plugins/onebot/login', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    send(res, 200, { ok: true, ...await postLogin(deps) })
  })

  register('/plugins/onebot/login-status', async (_req, res) => {
    if (login !== null && login.qrPayload && !login.qrDataUrl && login.state !== 'failed') {
      login.qrDataUrl = await renderQr(login.qrPayload)
    }
    send(res, 200, { ok: true, ...publicLogin(login, deps.accountStatus()) })
  })

  register('/plugins/onebot/login-verify', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    const body = await readJsonBody(req)
    const code = String(body.code || '').trim()
    if (!/^\d{1,8}$/.test(code)) return send(res, 400, { ok: false, message: '验证码应为手机微信上显示的数字' })
    if (login === null || login.state !== 'need_verifycode') {
      return send(res, 409, { ok: false, message: '当前没有在等验证码' })
    }
    try {
      login.child.stdin.write(`${code}\n`)
      login.state = 'scanned'
      login.message = '已提交验证码，正在等待手机确认…'
    } catch (error) {
      return send(res, 500, { ok: false, message: `提交失败：${error.message}` })
    }
    send(res, 200, { ok: true, ...publicLogin(login, deps.accountStatus()) })
  })

  register('/plugins/onebot/login-cancel', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    cancelLogin()
    send(res, 200, { ok: true, state: 'idle', account: deps.accountStatus() })
  })

  register('/plugins/onebot/start', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    send(res, 200, await deps.start())
  })

  register('/plugins/onebot/stop', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    send(res, 200, await deps.stop())
  })
}
