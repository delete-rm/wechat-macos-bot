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
const MAX_SCHEDULE_BODY_BYTES = 16 * 1024
const LOGIN_TIMEOUT_MS = 8 * 60_000
const QR_WAIT_MS = 45_000
/** One login at a time: a second QR would invalidate the one already scanned. */
let login = null

// Exported for the contract tests. Keeping the rules in one place matters:
// every new /plugins/onebot route must go through the same host/origin check.
export { loopbackHost, localRequest, sameOriginRequest, cardRequest }

function send(res, status, body) {
  const text = JSON.stringify(body)
  res.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'no-store',
  })
  res.end(text)
}

async function readJsonBody(req, maxBytes = MAX_BODY_BYTES) {
  const chunks = []
  let size = 0
  for await (const chunk of req) {
    size += chunk.length
    if (size > maxBytes) {
      const error = new Error(`body larger than ${maxBytes} bytes`)
      error.status = 413
      throw error
    }
    chunks.push(chunk)
  }
  if (size === 0) return {}
  let parsed
  try {
    parsed = JSON.parse(Buffer.concat(chunks).toString('utf-8'))
  } catch {
    const error = new Error('body is not valid JSON')
    error.status = 400
    throw error
  }
  if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
    const error = new Error('body must be a JSON object')
    error.status = 400
    throw error
  }
  return parsed
}

function loopbackHost(host) {
  if (host === undefined) return false
  try {
    const { hostname } = new URL(`http://${host}`)
    // Do not treat the whole 127.0.0.0/8 block as localhost. A malicious DNS
    // name can resolve to 127.0.0.2 and still reach this server; only the
    // canonical loopback names are accepted so DNS rebinding cannot borrow
    // "it's a 127 address" as authorization.
    return hostname === 'localhost' || hostname === '[::1]' || hostname === '127.0.0.1'
  } catch {
    return false
  }
}

function localRequest(req, { allowMissingSite = false } = {}) {
  if (!loopbackHost(req.headers.host)) return false
  const site = req.headers['sec-fetch-site']
  if (site === 'same-origin' || site === 'none') return true
  // A browser always sends Sec-Fetch-Site on fetch. Missing means a native
  // client (curl, tests); only the routes that must support that opt in.
  return allowMissingSite && site === undefined
}

function sameOriginRequest(req) {
  const host = req.headers.host
  if (!loopbackHost(host)) return false
  const site = req.headers['sec-fetch-site']
  if (site !== undefined && site !== 'same-origin' && site !== 'none') return false
  const origin = req.headers.origin
  if (typeof origin !== 'string' || !origin) {
    // Non-browser clients have no Origin; a browser same-origin fetch does.
    // Read routes still require the Sec-Fetch-Site signal above, so a page
    // cannot use a missing Origin as a cross-site bypass.
    return site === 'same-origin' || site === 'none'
  }
  try {
    const parsed = new URL(origin)
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:')
      && parsed.host === host
      && loopbackHost(parsed.host)
  } catch {
    return false
  }
}

function cardRequest(req) {
  if (!localRequest(req, { allowMissingSite: true })) return false
  const type = String(req.headers['content-type'] || '')
  const origin = req.headers.origin
  const host = req.headers.host
  if (typeof origin !== 'string' || !origin) return false
  let parsed
  try {
    parsed = new URL(origin)
  } catch {
    return false
  }
  const sameSite = (parsed.protocol === 'http:' || parsed.protocol === 'https:')
    && parsed.host === host
    && loopbackHost(parsed.host)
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
          if (!sameOriginRequest(req)) {
            send(res, 403, { ok: false, message: '只接受运行 DSH 这台电脑上的页面请求' })
            return
          }
          try {
            await handler(req, res)
          } catch (error) {
            const status = Number.isInteger(error?.status) ? error.status : 500
            send(res, status, { ok: false, message: String(error?.message ?? error).slice(0, 300) })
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

  /**
   * Reminder routes. Reads use the same plugin-side bearer token as the tools;
   * writes additionally require a JSON same-origin loopback card request.
   */
  register('/plugins/onebot/schedules', async (req, res) => {
    const method = req.method || 'GET'
    if (method === 'GET') {
      try {
        const url = new URL(req.url || '/', 'http://127.0.0.1')
        const all = url.searchParams.get('all') === '1'
        const result = await deps.controlRequest('/control/schedule', { action: 'list', ...(all ? { all: true } : {}) })
        send(res, 200, { ok: true, items: Array.isArray(result.data.items) ? result.data.items : [] })
      } catch (error) {
        sendControlFailure(res, error, '提醒列表暂时不可用')
      }
      return
    }
    if (method !== 'POST') return send(res, 405, { ok: false, message: 'use GET or POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    const body = await readJsonBody(req, MAX_SCHEDULE_BODY_BYTES)
    const action = String(body.action || '').trim().toLowerCase()
    if (action !== 'add' && action !== 'cancel') {
      return send(res, 400, { ok: false, message: 'action 只能是 add 或 cancel' })
    }
    let payload
    try {
      payload = schedulePayload(body, action)
    } catch (error) {
      return send(res, 400, { ok: false, message: error.message })
    }
    try {
      const result = await deps.controlRequest('/control/schedule', payload)
      send(res, 200, result.data)
    } catch (error) {
      if (action === 'cancel' && String(error?.message || '').includes('没有找到可取消的提醒')) {
        return send(res, 404, { ok: false, message: '没有找到可取消的提醒' })
      }
      sendControlFailure(res, error, action === 'add' ? '提醒添加失败' : '提醒取消失败')
    }
  })

  /** Expose only the configured media directory and limits, never the token. */
  register('/plugins/onebot/media', async (req, res) => {
    if ((req.method || 'GET') !== 'GET') return send(res, 405, { ok: false, message: 'use GET' })
    try {
      const status = await deps.status()
      if (!status.ok) {
        return send(res, 503, {
          ok: false,
          message: status.error || 'bot 状态不可用，无法读取控制媒体目录',
        })
      }
      const media = (status.health && status.health.control_media) || null
      if (!media || typeof media !== 'object') {
        return send(res, 502, {
          ok: false,
          message: 'bot 没有返回 control_media；请更新 bot.py 或检查配置',
        })
      }
      send(res, 200, {
        ok: true,
        control_media: {
          dir: typeof media.dir === 'string' ? media.dir : '',
          max_image_mb: Number(media.max_image_mb) || 0,
          max_file_mb: Number(media.max_file_mb) || 0,
        },
      })
    } catch (error) {
      send(res, 502, {
        ok: false,
        message: `控制媒体目录读取失败：${String(error?.message ?? error).slice(0, 240)}`,
      })
    }
  })

  register('/plugins/onebot/memory', async (req, res) => {
    const method = req.method || 'GET'
    if (method !== 'GET') return send(res, 405, { ok: false, message: 'use GET' })
    const url = new URL(req.url || '/', 'http://127.0.0.1')
    const query = String(url.searchParams.get('query') || '').trim()
    if (query.length > 200) return send(res, 400, { ok: false, message: 'query 超过 200 字上限' })
    const rawLimit = url.searchParams.get('limit')
    const limit = rawLimit === null || rawLimit === '' ? 8 : Number(rawLimit)
    if (!Number.isInteger(limit) || limit < 1 || limit > 20) {
      return send(res, 400, { ok: false, message: 'limit 必须是 1-20 的整数' })
    }
    const payload = { limit }
    if (query) payload.query = query
    try {
      const result = await deps.controlRequest('/control/memory', payload)
      send(res, 200, {
        ok: true,
        digest: typeof result.data.digest === 'string' ? result.data.digest : '',
        entries: Array.isArray(result.data.entries) ? result.data.entries : [],
        count: Number(result.data.count) || 0,
        query,
      })
    } catch (error) {
      sendControlFailure(res, error, '记忆查询失败')
    }
  })

  /**
   * Shared background-task panel used by the DSH card and the local GUI.
   * Reads are loopback-only; writes additionally require a same-origin JSON
   * card request. The executor is the plugin, never this HTTP route.
   */
  register('/plugins/onebot/tasks', async (req, res) => {
    if (!deps.tasks) return send(res, 503, { ok: false, message: '任务服务未启用' })
    const method = req.method || 'GET'
    if (method === 'GET') {
      const url = new URL(req.url || '/', 'http://127.0.0.1')
      const id = String(url.searchParams.get('id') || '').trim()
      try {
        if (id) {
          return send(res, 200, { ok: true, task: await deps.tasks.adminDetail(id) })
        }
        return send(res, 200, { ok: true, tasks: await deps.tasks.adminList(true) })
      } catch (error) {
        return send(res, 404, { ok: false, message: String(error?.message || error).slice(0, 300) })
      }
    }
    if (method !== 'POST') return send(res, 405, { ok: false, message: 'use GET or POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    const body = await readJsonBody(req, 32 * 1024)
    const action = String(body.action || '').trim().toLowerCase()
    try {
      if (action === 'dispatch') return send(res, 200, {
        ok: true,
        task: await deps.tasks.dispatch(
          { kind: 'gui', sessionId: 'gui' },
          String(body.title || ''),
          String(body.instructions || ''),
        ),
      })
      if (action === 'cancel') return send(res, 200, {
        ok: true,
        task: await deps.tasks.adminCancel(String(body.id || '')),
      })
      return send(res, 400, { ok: false, message: 'action 只能是 dispatch 或 cancel' })
    } catch (error) {
      return send(res, 400, { ok: false, message: String(error?.message || error).slice(0, 300) })
    }
  })

  /** Shadow Copilot draft inbox: read pending drafts, or approve/reject from the card. */
  register('/plugins/onebot/copilot', async (req, res) => {
    const method = req.method || 'GET'
    if (method === 'GET') {
      try {
        const result = await deps.controlRequest('/control/copilot', { action: 'list', status: 'pending', limit: 20 })
        send(res, 200, { ok: true, items: Array.isArray(result.data.items) ? result.data.items : [] })
      } catch (error) {
        sendControlFailure(res, error, '待审草稿读取失败')
      }
      return
    }
    if (method !== 'POST') return send(res, 405, { ok: false, message: 'use GET or POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    const body = await readJsonBody(req, MAX_SCHEDULE_BODY_BYTES)
    const action = String(body.action || '').trim().toLowerCase()
    if (action !== 'approve' && action !== 'reject') {
      return send(res, 400, { ok: false, message: 'action 只能是 approve 或 reject' })
    }
    const id = String(body.id || '').trim()
    if (!id || id.length > 40) return send(res, 400, { ok: false, message: '草稿 id 无效' })
    const payload = { action, id }
    if (action === 'approve' && typeof body.text === 'string' && body.text.trim()) {
      payload.text = body.text.trim().slice(0, 500)
    }
    try {
      const result = await deps.controlRequest('/control/copilot', payload)
      send(res, 200, result.data)
    } catch (error) {
      sendControlFailure(res, error, action === 'approve' ? '草稿发送失败' : '草稿忽略失败')
    }
  })

  /** Human takeover status & release controls on the card. */
  register('/plugins/onebot/takeover', async (req, res) => {
    const method = req.method || 'GET'
    if (method === 'GET') {
      try {
        const result = await deps.controlRequest('/control/takeover', { action: 'list' })
        send(res, 200, {
          ok: true,
          active: Array.isArray(result.data.active) ? result.data.active : [],
          count: Number(result.data.count) || 0,
        })
      } catch (error) {
        sendControlFailure(res, error, '人工接管状态读取失败')
      }
      return
    }
    if (method !== 'POST') return send(res, 405, { ok: false, message: 'use GET or POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    const body = await readJsonBody(req)
    const action = String(body.action || '').trim().toLowerCase()
    if (!['take', 'release', 'release_all'].includes(action)) {
      return send(res, 400, { ok: false, message: 'action 只能是 take、release 或 release_all' })
    }
    const payload = { action }
    if (action === 'take' || action === 'release') {
      const chat = String(body.chat || '').trim()
      if (!chat || chat.length > 128) return send(res, 400, { ok: false, message: 'chat 参数无效' })
      payload.chat = chat
      if (action === 'take') {
        const mins = Number.parseInt(body.minutes, 10)
        payload.minutes = Number.isFinite(mins) ? Math.max(1, Math.min(1440, mins)) : 30
      }
    }
    try {
      const result = await deps.controlRequest('/control/takeover', payload)
      send(res, 200, result.data)
    } catch (error) {
      sendControlFailure(res, error, '人工接管操作失败')
    }
  })

  /** One-click Daily Personal Intel Poster push from the card. */
  register('/plugins/onebot/intel', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    try {
      const result = await deps.controlRequest('/control/intel', { action: 'send', theme: 'dark' })
      send(res, 200, result.data)
    } catch (error) {
      sendControlFailure(res, error, '今日情报推送失败')
    }
  })

  /** One-click Outbox flush from the card. */
  register('/plugins/onebot/outbox-flush', async (req, res) => {
    if ((req.method || 'GET') !== 'POST') return send(res, 405, { ok: false, message: 'use POST' })
    if (!cardRequest(req)) return send(res, 403, { ok: false, message: '只接受设置卡片发来的请求' })
    try {
      const result = await deps.controlRequest('/control/outbox/flush', {})
      send(res, 200, result.data)
    } catch (error) {
      sendControlFailure(res, error, '补发队列刷新失败')
    }
  })
}

function sendControlFailure(res, error, fallback) {
  const status = error?.httpStatus === 404 || error?.httpStatus === 409 ? 503 : 502
  const message = String(error?.message || fallback).slice(0, 300)
  const hint = status === 503
    ? '请检查 bot 是否启动，以及 bot_config.json 的 control_token、admin_target 和媒体上限。'
    : '请确认 bot.py 正在监听 36060，且插件里的 controlToken 与 bot_config.json 一致。'
  send(res, status, { ok: false, message: `${fallback}：${message}`, hint })
}

function scheduleTarget(value) {
  let target = String(value || '').trim()
  target = target.replace(/^(?:group|user):/, '').trim()
  if (!target) throw new Error('提醒目标不能为空')
  if (target.length > 128 || /\s/.test(target) || /[\u0000-\u001f\u007f]/.test(target)) {
    throw new Error('提醒目标格式无效')
  }
  return target
}

function schedulePayload(body, action) {
  if (action === 'cancel') {
    const id = String(body.id || '').trim()
    if (!/^[A-Za-z0-9_-]{1,64}$/.test(id)) throw new Error('提醒 id 格式无效')
    return { action: 'cancel', id }
  }
  const text = String(body.text || '').trim()
  if (!text) throw new Error('提醒内容不能为空')
  if (text.length > 2000) throw new Error('提醒内容超过 2000 字上限')
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(text)) {
    throw new Error('提醒内容包含控制字符')
  }
  const when = String(body.when || '').trim()
  if (!when || when.length > 64) throw new Error('请填写提醒时间（HH:MM 或完整日期时间）')
  const clock = /^(\d{1,2}):(\d{2})$/.exec(when)
  if (clock) {
    const hour = Number(clock[1])
    const minute = Number(clock[2])
    if (hour > 23 || minute > 59) throw new Error('提醒时间应为 00:00–23:59')
  } else if (!/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?$/.test(when)) {
    throw new Error('提醒时间应为 HH:MM 或 YYYY-MM-DD HH:MM')
  }
  const rawTargets = body.targets ?? body.target
  const list = Array.isArray(rawTargets) ? rawTargets : [rawTargets]
  if (list.length === 0 || list.length > 5) throw new Error('提醒目标需要 1-5 个')
  const targets = [...new Set(list.map(scheduleTarget))]
  return { action: 'add', targets, text, when }
}
