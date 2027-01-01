/**
 * The unified 「微信机器人」 card on the Plugins page.
 *
 * One card, two halves of one deployment:
 *   1. the WeChat side: whether 微信ClawBot is bound, and the QR login when not;
 *   2. the bot side: onebot health, plus start/stop.
 *
 * The card owns no state that matters. Binding lives in ~/.dsh/clawbot, health
 * lives in bot.py, and both answers come from /plugins/onebot/*. This file only
 * polls and renders, so a reload loses nothing.
 */

window.__ModuleLoader__.load({
  id: 'dsh-onebot-control',
  factory: (require) => {
    const module = { exports: {} }
    const exports = module.exports
    Object.defineProperty(exports, Symbol.toStringTag, { value: 'Module' })

    const react = require('react')
    const h = react.createElement
    const { useEffect, useRef, useState } = react

    /** Loader entry id; also the id of the configuration form this bundle serves. */
    const NAMESPACE = 'dsh-onebot-control'
    const STATUS_URL = '/plugins/onebot/status'
    const LOGIN_URL = '/plugins/onebot/login'
    const LOGIN_STATUS_URL = '/plugins/onebot/login-status'
    const VERIFY_URL = '/plugins/onebot/login-verify'
    const CANCEL_URL = '/plugins/onebot/login-cancel'
    const START_URL = '/plugins/onebot/start'
    const STOP_URL = '/plugins/onebot/stop'
    const SCHEDULES_URL = '/plugins/onebot/schedules'
    const MEDIA_URL = '/plugins/onebot/media'
    const TASKS_URL = '/plugins/onebot/tasks'
    const COPILOT_URL = '/plugins/onebot/copilot'
    const TAKEOVER_URL = '/plugins/onebot/takeover'
    const INTEL_URL = '/plugins/onebot/intel'
    const OUTBOX_FLUSH_URL = '/plugins/onebot/outbox-flush'

    const pageStyle = `
.onebot-card { border: 1px solid var(--dsw-alias-border-l2);
  background: var(--dsw-alias-bg-layer-3); border-radius: 12px; list-style: none; }
.onebot-body { padding: 4px 16px 14px; }
.onebot-row { display: flex; align-items: center; gap: 10px;
  padding: 14px 0; border-top: 1px solid var(--dsw-alias-border-l2); }
.onebot-row:first-child { border-top: 0; }
.onebot-row-main { flex: 1; min-width: 0; }
.onebot-title { color: var(--dsw-alias-label-primary); font-size: 14px;
  font-weight: 600; line-height: 1.5; }
.onebot-sub { color: var(--dsw-alias-label-tertiary); font-size: 12px;
  line-height: 1.6; margin-top: 2px; word-break: break-word; }
.onebot-badge { flex: none; border-radius: 999px; padding: 1px 9px;
  font-size: 11px; line-height: 18px; background: var(--dsw-alias-bg-module-platform);
  color: var(--dsw-alias-label-secondary); }
.onebot-badge.good { color: var(--dsw-alias-state-success-primary, #1a7f45); }
.onebot-badge.bad { color: var(--dsw-alias-state-error-primary); }
.onebot-actions { display: flex; flex-wrap: wrap; gap: 8px; padding-top: 4px; }
.onebot-button { appearance: none; font: inherit; cursor: pointer;
  border: 1px solid var(--dsw-alias-border-l2); border-radius: 8px;
  padding: 5px 14px; font-size: 13px; line-height: 1.5;
  color: var(--dsw-alias-label-secondary); background: 0 0; }
.onebot-button:hover:not(:disabled) { color: var(--dsw-alias-label-primary);
  border-color: var(--dsw-alias-label-dimmed); }
.onebot-button.primary { color: var(--dsw-alias-brand-primary);
  border-color: var(--dsw-alias-brand-primary); }
.onebot-button:disabled { opacity: .45; cursor: default; }
.onebot-qr { display: flex; gap: 16px; align-items: flex-start;
  padding: 6px 0 14px; flex-wrap: wrap; }
.onebot-qr img { width: 176px; height: 176px; border-radius: 10px;
  background: #fff; padding: 8px; box-sizing: border-box; flex: none; }
.onebot-qr-side { flex: 1; min-width: 180px; }
.onebot-input { border: 1px solid var(--dsw-alias-border-l2);
  background: var(--dsw-alias-bg-layer-3); height: 32px; font: inherit;
  color: var(--dsw-alias-label-primary); border-radius: 8px; padding: 0 10px;
  font-size: 13px; width: 320px; max-width: 100%; box-sizing: border-box; }
.onebot-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px; padding: 2px 0 12px; }
.onebot-form .wide { grid-column: 1 / -1; }
.onebot-form .onebot-input { width: 100%; }
.onebot-list { border-top: 1px solid var(--dsw-alias-border-l2); }
.onebot-reminder { display: flex; align-items: flex-start; gap: 12px;
  padding: 10px 0; border-top: 1px dashed var(--dsw-alias-border-l2); }
.onebot-reminder:first-child { border-top: 0; }
.onebot-reminder-main { flex: 1; min-width: 0; }
.onebot-reminder-text { color: var(--dsw-alias-label-primary); font-size: 13px;
  line-height: 1.55; word-break: break-word; }
.onebot-reminder-meta { color: var(--dsw-alias-label-tertiary); font-size: 12px;
  line-height: 1.6; margin-top: 2px; word-break: break-word; }
.onebot-code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px; word-break: break-all; }
.onebot-empty { color: var(--dsw-alias-label-tertiary); font-size: 12px;
  line-height: 1.6; padding: 8px 0 12px; }
.onebot-switch { position: relative; width: 38px; height: 22px; padding: 0;
  border: 0; border-radius: 999px; cursor: pointer; flex: none;
  background: var(--dsw-alias-border-l2); transition: background .16s; }
.onebot-switch.on { background: var(--dsw-alias-brand-primary); }
.onebot-switch::after { content: ''; position: absolute; top: 3px; left: 3px;
  width: 16px; height: 16px; border-radius: 50%; background: #fff;
  transition: transform .16s; }
.onebot-switch.on::after { transform: translateX(16px); }
.onebot-switch:disabled { cursor: default; opacity: .5; }
.onebot-note { color: var(--dsw-alias-label-tertiary); font-size: 12px;
  line-height: 1.6; margin-top: 6px; }
.onebot-error { color: var(--dsw-alias-state-error-primary); font-size: 12px;
  line-height: 1.6; margin-top: 6px; }
.onebot-pills { display: flex; flex-wrap: wrap; gap: 6px; padding: 2px 0 8px; }
.onebot-pill { display: inline-flex; align-items: center; gap: 5px;
  border-radius: 999px; padding: 2px 10px; font-size: 11px; line-height: 18px;
  border: 1px solid var(--dsw-alias-border-l2);
  color: var(--dsw-alias-label-secondary);
  background: var(--dsw-alias-bg-module-platform); }
.onebot-pill.good { color: var(--dsw-alias-state-success-primary, #1a7f45);
  border-color: rgba(26, 127, 69, 0.35); }
.onebot-pill.warn { color: var(--dsw-alias-state-warning-primary, #b26a00); }
`

    let styleInjected = false
    function ensureStyle() {
      if (styleInjected || typeof document === 'undefined') return
      styleInjected = true
      const style = document.createElement('style')
      style.dataset.onebot = 'card'
      style.textContent = pageStyle
      document.head.appendChild(style)
    }

    async function getJson(url) {
      const response = await fetch(url, { headers: { accept: 'application/json' } })
      const data = await response.json().catch(() => null)
      if (!response.ok || !data || data.ok !== true) {
        throw new Error((data && (data.message || data.error)) || `HTTP ${response.status}`)
      }
      return data
    }

    async function postJson(url, body) {
      const response = await fetch(url, {
        method: 'POST',
        headers: { 'content-type': 'application/json', accept: 'application/json' },
        body: JSON.stringify(body || {}),
      })
      const data = await response.json().catch(() => null)
      if (!response.ok || !data || data.ok !== true) {
        throw new Error((data && (data.message || data.error)) || `HTTP ${response.status}`)
      }
      return data
    }

    function Badge({ tone, children }) {
      return h('span', { className: `onebot-badge ${tone || ''}` }, children)
    }

    function Row({ title, subtitle, tone, badge, children }) {
      return h(
        'div',
        { className: 'onebot-row' },
        h('div', { className: 'onebot-row-main' },
          h('div', { className: 'onebot-title' }, title),
          subtitle ? h('div', { className: 'onebot-sub' }, subtitle) : null,
        ),
        badge ? h(Badge, { tone }, badge) : null,
        children,
      )
    }

    function BotSection({ status, busy, onStart, onStop, onPushIntel, onFlushOutbox, notice, error }) {
      const health = status && status.health
      const alive = Boolean(status && status.ok && health)
      const inbound = health && health.inbound
      const outbox = health && health.outbox
      const caps = (health && health.capabilities) || {}
      const auth = (status && status.auth) || {}
      const windows = health && Array.isArray(health.windows) ? health.windows.length : 0
      const authLabel = auth.source === 'auto'
        ? '令牌自动免配'
        : (auth.source === 'config' ? '令牌已配置' : '未配控制令牌')
      const voiceOk = Boolean(caps.voice_pilk && caps.voice_ffmpeg)
      return h(
        'div',
        null,
        h(Row, {
          title: '本机 onebot',
          badge: alive ? '运行中' : '未运行',
          tone: alive ? 'good' : 'bad',
          subtitle: alive
            ? [
                health.model ? `模型 ${health.model}` : null,
                `${windows} 个会话窗口`,
                inbound ? `${inbound.total || 0} 条入站` : null,
                inbound && inbound.silent ? '⚠ 长时间没有新消息' : null,
                outbox && outbox.count ? `待补发 ${outbox.count} 条` : null,
              ].filter(Boolean).join(' · ')
            : (status && status.error) || '还没有读到 bot 状态',
        }),
        alive
          ? h('div', { className: 'onebot-pills' },
              h('span', { className: `onebot-pill ${caps.native_send ? 'good' : ''}` },
                caps.native_send ? '✓ 4.2.1 原生写库' : 'R3 通道'),
              h('span', { className: `onebot-pill ${voiceOk ? 'good' : 'warn'}` },
                voiceOk ? '✓ 语音 pilk+ffmpeg' : '⚠ 语音缺 pilk/ffmpeg'),
              h('span', { className: `onebot-pill ${caps.persona_trained ? 'good' : ''}` },
                caps.persona_trained ? '✓ 专属语感已就绪' : '语感库未训练'),
              h('span', { className: `onebot-pill ${auth.configured ? 'good' : 'warn'}` },
                auth.configured ? `✓ ${authLabel}` : `⚠ ${authLabel}`),
              caps.dsh_trigger_enabled
                ? h('span', { className: 'onebot-pill good' }, '✓ 事件自动唤醒开')
                : null,
            )
          : null,
        notice ? h('div', { className: 'onebot-note' }, notice) : null,
        error ? h('div', { className: 'onebot-error' }, error) : null,
        h('div', { className: 'onebot-actions' },
          h('button', {
            type: 'button', className: 'onebot-button primary',
            disabled: busy || alive, onClick: onStart,
          }, busy ? '启动中…' : '启动补丁版微信和 bot'),
          h('button', {
            type: 'button', className: 'onebot-button',
            disabled: busy || !alive, onClick: onStop,
          }, '停止'),
          h('button', {
            type: 'button', className: 'onebot-button',
            disabled: busy || !alive || !auth.configured, onClick: onPushIntel,
          }, '推今日情报'),
          h('button', {
            type: 'button', className: 'onebot-button',
            disabled: busy || !alive || !auth.configured, onClick: onFlushOutbox,
          }, '刷新补发队列'),
        ),
      )
    }

    function CopilotSection({ alive, configured, busy, run }) {
      const [items, setItems] = useState([])
      const [loaded, setLoaded] = useState(false)

      const fetchDrafts = () => getJson(COPILOT_URL)
        .then((data) => {
          setItems(Array.isArray(data.items) ? data.items : [])
          setLoaded(true)
        })
        .catch(() => { setLoaded(true) })

      useEffect(() => {
        if (!alive || !configured) {
          setItems([])
          return undefined
        }
        let stopped = false
        let timer = null
        const tick = () => {
          getJson(COPILOT_URL)
            .then((data) => {
              if (stopped) return
              setItems(Array.isArray(data.items) ? data.items : [])
              setLoaded(true)
            })
            .catch(() => { if (!stopped) setLoaded(true) })
            .finally(() => { if (!stopped) timer = setTimeout(tick, 10000) })
        }
        tick()
        return () => { stopped = true; if (timer !== null) clearTimeout(timer) }
      }, [alive, configured])

      if (!alive || !configured || (loaded && items.length === 0)) return null

      return h(
        'div',
        null,
        h(Row, {
          title: '影子副驾待审草稿',
          badge: `${items.length} 条待审`,
          tone: 'good',
          subtitle: 'bot 拟好的待发草稿，可直接在这里一键发出或忽略，也可以在微信 ClawBot 里审批',
        }),
        h('div', { className: 'onebot-list' },
          items.slice(0, 6).map((item) => h('div', { className: 'onebot-reminder', key: item.id },
            h('div', { className: 'onebot-reminder-main' },
              h('div', { className: 'onebot-reminder-text' },
                `${item.id || ''} · ${item.chat_name || item.target || '会话'}：${item.draft || item.text || ''}`),
              item.incoming
                ? h('div', { className: 'onebot-reminder-meta' }, `对方：${String(item.incoming).slice(0, 80)}`)
                : null,
            ),
            h('div', { className: 'onebot-actions', style: { paddingTop: 0 } },
              h('button', {
                type: 'button', className: 'onebot-button primary', disabled: busy,
                onClick: () => void run(async () => {
                  await postJson(COPILOT_URL, { action: 'approve', id: item.id })
                  await fetchDrafts()
                }),
              }, '发送'),
              h('button', {
                type: 'button', className: 'onebot-button', disabled: busy,
                onClick: () => void run(async () => {
                  await postJson(COPILOT_URL, { action: 'reject', id: item.id })
                  await fetchDrafts()
                }),
              }, '忽略'),
            ),
          )),
        ),
      )
    }

    function TakeoverSection({ alive, configured, busy, run }) {
      const [active, setActive] = useState([])

      const fetchTakeover = () => getJson(TAKEOVER_URL)
        .then((data) => setActive(Array.isArray(data.active) ? data.active : []))
        .catch(() => {})

      useEffect(() => {
        if (!alive || !configured) {
          setActive([])
          return undefined
        }
        let stopped = false
        let timer = null
        const tick = () => {
          getJson(TAKEOVER_URL)
            .then((data) => {
              if (!stopped) setActive(Array.isArray(data.active) ? data.active : [])
            })
            .catch(() => {})
            .finally(() => { if (!stopped) timer = setTimeout(tick, 10000) })
        }
        tick()
        return () => { stopped = true; if (timer !== null) clearTimeout(timer) }
      }, [alive, configured])

      if (!alive || !configured || active.length === 0) return null

      return h(
        'div',
        null,
        h(Row, {
          title: '人工接管中的会话',
          badge: `${active.length} 个`,
          tone: 'good',
          subtitle: '接管期间机器人不自动插话；随时可交还给机器人',
        },
        h('button', {
          type: 'button', className: 'onebot-button', disabled: busy,
          onClick: () => void run(async () => {
            await postJson(TAKEOVER_URL, { action: 'release_all' })
            await fetchTakeover()
          }),
        }, '全部交还')),
        h('div', { className: 'onebot-pills' },
          active.map((row) => h('span', { className: 'onebot-pill', key: row.chat },
            `${row.chat}（剩 ${Math.max(1, Math.ceil((row.remaining_seconds || 0) / 60))} 分钟）`,
            h('button', {
              type: 'button',
              style: { border: 0, background: 'none', color: 'inherit', cursor: 'pointer', padding: '0 2px' },
              disabled: busy,
              onClick: () => void run(async () => {
                await postJson(TAKEOVER_URL, { action: 'release', chat: row.chat })
                await fetchTakeover()
              }),
            }, '×'),
          )),
        ),
      )
    }

    function LoginSection({ clawbot, login, busy, error, onLogin, onCancel, onVerify }) {
      const [code, setCode] = useState('')
      const bound = clawbot && clawbot.bound === true
      const state = login && login.state ? login.state : 'idle'
      const waiting = state === 'waiting' || state === 'scanned' || state === 'need_verifycode'
      return h(
        'div',
        null,
        h(Row, {
          title: '微信 ClawBot 通道',
          badge: bound ? '已绑定' : '未绑定',
          tone: bound ? 'good' : '',
          subtitle: bound
            ? '在微信里找到「微信ClawBot」，发消息即可交给 DSH 处理'
            : '扫码后，微信里会出现「微信ClawBot」联系人',
        }),
        waiting
          ? h('div', { className: 'onebot-qr' },
              login.qrDataUrl ? h('img', { src: login.qrDataUrl, alt: '微信登录二维码' }) : null,
              h('div', { className: 'onebot-qr-side' },
                h('div', { className: 'onebot-title' }, login.message || '请扫码'),
                state === 'need_verifycode'
                  ? h('div', { style: { display: 'flex', gap: '8px', marginTop: '10px' } },
                      h('input', {
                        className: 'onebot-input', inputMode: 'numeric',
                        placeholder: '手机上的数字', value: code,
                        onChange: (event) => setCode(event.target.value),
                      }),
                      h('button', {
                        type: 'button', className: 'onebot-button primary',
                        disabled: busy || code.trim() === '',
                        onClick: () => { void onVerify(code.trim()).then(() => setCode('')) },
                      }, '提交'),
                    )
                  : h('div', { className: 'onebot-note' },
                      '扫码和确认都在手机微信里完成；电脑上不需要登录微信。'),
                h('div', { className: 'onebot-actions' },
                  h('button', {
                    type: 'button', className: 'onebot-button', disabled: busy,
                    onClick: onCancel,
                  }, '取消'),
                ),
              ),
            )
          : h('div', { className: 'onebot-actions' },
              h('button', {
                type: 'button', className: 'onebot-button primary',
                disabled: busy, onClick: onLogin,
              }, bound ? '重新扫码绑定' : '扫码绑定微信'),
            ),
        error ? h('div', { className: 'onebot-error' }, error) : null,
        login && login.error ? h('div', { className: 'onebot-error' }, login.error) : null,
      )
    }

    function formatDue(item) {
      if (item && typeof item.due_label === 'string' && item.due_label) return item.due_label
      if (item && Number.isFinite(Number(item.due))) {
        return new Date(Number(item.due) * 1000).toLocaleString('zh-CN', {
          month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
        })
      }
      return '时间未知'
    }

    function statusLabel(item) {
      const status = String((item && item.status) || '')
      return {
        pending: '待发送',
        claimed: '发送中',
        sent: '已发送',
        failed: '失败',
        cancelled: '已取消',
      }[status] || status || '未知'
    }

    function ReminderSection({ busy, run }) {
      const [items, setItems] = useState([])
      const [loaded, setLoaded] = useState(false)
      const [loadError, setLoadError] = useState('')
      const [target, setTarget] = useState('')
      const [when, setWhen] = useState('')
      const [text, setText] = useState('')
      const [showAll, setShowAll] = useState(false)

      useEffect(() => {
        let stopped = false
        let timer = null
        const tick = () => {
          getJson(`${SCHEDULES_URL}${showAll ? '?all=1' : ''}`)
            .then((data) => {
              if (stopped) return
              setItems(Array.isArray(data.items) ? data.items : [])
              setLoadError('')
              setLoaded(true)
            })
            .catch((failure) => {
              if (stopped) return
              setLoadError(failure.message)
              setLoaded(true)
            })
            .finally(() => {
              if (!stopped) timer = setTimeout(tick, 10000)
            })
        }
        tick()
        return () => {
          stopped = true
          if (timer !== null) clearTimeout(timer)
        }
      }, [showAll])

      const refresh = async () => {
        const data = await getJson(`${SCHEDULES_URL}${showAll ? '?all=1' : ''}`)
        setItems(Array.isArray(data.items) ? data.items : [])
        setLoadError('')
      }

      const add = () => void run(async () => {
        await postJson(SCHEDULES_URL, {
          action: 'add', target, text, when,
        })
        setText('')
        setWhen('')
        await refresh()
      })

      const cancel = (id) => void run(async () => {
        await postJson(SCHEDULES_URL, { action: 'cancel', id })
        await refresh()
      })

      return h(
        'div',
        null,
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '提醒'),
            h('div', { className: 'onebot-sub' },
              '由 bot 持久化并按时发送；时间填 HH:MM，或 2026-12-02 20:30。每 10 秒刷新，不会重置输入。'),
          ),
          h(Badge, { tone: items.some((item) => item.status === 'pending') ? 'good' : '' },
            `${items.filter((item) => item.status === 'pending').length} 条待发送`),
        ),
        h('div', { className: 'onebot-form' },
          h('input', {
            className: 'onebot-input wide', type: 'text',
            'aria-label': '提醒目标', placeholder: '目标 wxid_... 或 ...@chatroom',
            value: target, onChange: (event) => setTarget(event.target.value),
          }),
          h('input', {
            className: 'onebot-input', type: 'text',
            'aria-label': '提醒时间', placeholder: '20:30 或 2026-12-02 20:30',
            value: when, onChange: (event) => setWhen(event.target.value),
          }),
          h('input', {
            className: 'onebot-input', type: 'text',
            'aria-label': '提醒内容', placeholder: '要提醒的事',
            value: text, onChange: (event) => setText(event.target.value),
            onKeyDown: (event) => {
              if (event.key === 'Enter' && !busy && target.trim() && text.trim() && when.trim()) add()
            },
          }),
          h('div', { className: 'onebot-actions wide' },
            h('button', {
              type: 'button', className: 'onebot-button primary',
              disabled: busy || !target.trim() || !text.trim() || !when.trim(),
              onClick: add,
            }, '添加提醒'),
            h('button', {
              type: 'button', className: 'onebot-button',
              disabled: busy || !loaded,
              onClick: () => void run(refresh),
            }, '刷新'),
            h('button', {
              type: 'button', className: 'onebot-button',
              onClick: () => setShowAll((value) => !value),
            }, showAll ? '只看待发送' : '显示已完成'),
          ),
        ),
        loadError ? h('div', { className: 'onebot-error' }, loadError) : null,
        loaded && items.length === 0 && !loadError
          ? h('div', { className: 'onebot-empty' }, '暂无提醒。')
          : null,
        items.length > 0
          ? h('div', { className: 'onebot-list' },
              items.map((item) => h('div', { className: 'onebot-reminder', key: item.id || `${item.due}-${item.text}` },
                h('div', { className: 'onebot-reminder-main' },
                  h('div', { className: 'onebot-reminder-text' }, item.text || '(无内容)'),
                  h('div', { className: 'onebot-reminder-meta' },
                    `${formatDue(item)} · ${statusLabel(item)}`,
                    Array.isArray(item.targets) && item.targets.length
                      ? ` · ${item.targets.join(', ')}`
                      : '',
                  ),
                  item.error ? h('div', { className: 'onebot-error' }, item.error) : null,
                ),
                item.status === 'pending' || item.status === 'claimed'
                  ? h('button', {
                      type: 'button', className: 'onebot-button', disabled: busy,
                      onClick: () => cancel(item.id),
                    }, '取消')
                  : null,
              )),
            )
          : null,
      )
    }

    function MediaSection() {
      const [media, setMedia] = useState(null)
      const [mediaError, setMediaError] = useState('')

      useEffect(() => {
        let stopped = false
        let timer = null
        const tick = () => {
          getJson(MEDIA_URL)
            .then((data) => {
              if (stopped) return
              setMedia(data.control_media || null)
              setMediaError('')
            })
            .catch((failure) => {
              if (!stopped) {
                // A stale directory on the card is worse than a blank one:
                // after the bot stops, "已开放" must not outlive the service.
                setMedia(null)
                setMediaError(failure.message)
              }
            })
            .finally(() => {
              if (!stopped) timer = setTimeout(tick, 30000)
            })
        }
        tick()
        return () => {
          stopped = true
          if (timer !== null) clearTimeout(timer)
        }
      }, [])

      return h(Row, {
        title: '控制媒体目录',
        badge: media ? '已开放' : '不可用',
        tone: media ? 'good' : '',
        subtitle: media
          ? `${media.dir} · 图片 ≤ ${media.max_image_mb || 10}MB · 文件 ≤ ${media.max_file_mb || 25}MB`
          : mediaError || '正在读取 bot 的 control_media…',
      },
      h('div', { className: 'onebot-note', style: { maxWidth: '360px' } },
        '发送媒体时只能填这个目录内的相对路径；卡片不做任意文件上传。'),
      )
    }

    const TASK_LABELS = {
      queued: '排队中',
      starting: '正在派发',
      running: '运行中',
      waiting_input: '等待输入',
      completed: '已完成',
      failed: '失败',
      cancelled: '已取消',
      timed_out: '超时',
      unknown: '结果待确认',
      not_started: '未启动',
    }

    function taskTime(ts) {
      const value = Number(ts)
      if (!value) return ''
      return new Date(value).toLocaleString('zh-CN', {
        month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
      })
    }

    function TaskSection({ busy, run }) {
      const [items, setItems] = useState([])
      const [loaded, setLoaded] = useState(false)
      const [loadError, setLoadError] = useState('')
      const [title, setTitle] = useState('')
      const [instructions, setInstructions] = useState('')
      const [openId, setOpenId] = useState('')
      const [detail, setDetail] = useState(null)

      useEffect(() => {
        let stopped = false
        let timer = null
        const tick = () => {
          getJson(TASKS_URL)
            .then((data) => {
              if (stopped) return
              setItems(Array.isArray(data.tasks) ? data.tasks : [])
              setLoadError('')
              setLoaded(true)
            })
            .catch((failure) => {
              if (stopped) return
              setLoadError(failure.message)
              setLoaded(true)
            })
            .finally(() => {
              if (!stopped) timer = setTimeout(tick, 8000)
            })
        }
        tick()
        return () => {
          stopped = true
          if (timer !== null) clearTimeout(timer)
        }
      }, [])

      useEffect(() => {
        if (!openId) {
          setDetail(null)
          return undefined
        }
        let stopped = false
        const tick = () => {
          getJson(`${TASKS_URL}?id=${encodeURIComponent(openId)}`)
            .then((data) => { if (!stopped) setDetail(data.task || null) })
            .catch(() => { if (!stopped) setDetail(null) })
        }
        tick()
        const timer = setInterval(tick, 8000)
        return () => {
          stopped = true
          clearInterval(timer)
        }
      }, [openId])

      const refresh = async () => {
        const data = await getJson(TASKS_URL)
        setItems(Array.isArray(data.tasks) ? data.tasks : [])
        setLoadError('')
      }

      const dispatch = () => void run(async () => {
        await postJson(TASKS_URL, { action: 'dispatch', title, instructions })
        setTitle('')
        setInstructions('')
        await refresh()
      })

      const cancel = (id) => void run(async () => {
        await postJson(TASKS_URL, { action: 'cancel', id })
        await refresh()
        if (openId === id) setDetail(null)
      })

      return h(
        'div',
        null,
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '后台任务'),
            h('div', { className: 'onebot-sub' },
              '与本地管理界面共用一条队列。这里只入队，DSH 插件领取后在新会话执行，完成后通知管理员。'),
          ),
          h(Badge, { tone: items.some((item) => ['queued', 'starting', 'running'].includes(item.state)) ? 'good' : '' },
            `${items.filter((item) => ['queued', 'starting', 'running'].includes(item.state)).length} 个进行中`),
        ),
        h('div', { className: 'onebot-form' },
          h('input', {
            className: 'onebot-input wide', type: 'text', maxLength: 80,
            'aria-label': '任务标题', placeholder: '任务标题（最多 80 字）',
            value: title, onChange: (event) => setTitle(event.target.value),
          }),
          h('textarea', {
            className: 'onebot-input wide', rows: 4, maxLength: 24000,
            'aria-label': '任务要求', placeholder: '写清目标、范围、产物位置和约束（最多 24000 字）',
            style: { height: 'auto', padding: '8px 10px', resize: 'vertical' },
            value: instructions, onChange: (event) => setInstructions(event.target.value),
          }),
          h('div', { className: 'onebot-actions wide' },
            h('button', {
              type: 'button', className: 'onebot-button primary',
              disabled: busy || !title.trim() || !instructions.trim(),
              onClick: dispatch,
            }, '派发任务'),
            h('button', {
              type: 'button', className: 'onebot-button',
              disabled: !loaded, onClick: () => void run(refresh),
            }, '刷新'),
          ),
        ),
        loadError ? h('div', { className: 'onebot-error' }, loadError) : null,
        loaded && items.length === 0 && !loadError
          ? h('div', { className: 'onebot-empty' }, '暂无后台任务。')
          : null,
        items.length > 0
          ? h('div', { className: 'onebot-list' },
              items.slice(0, 20).map((item) => {
                const detailOpen = openId === item.id
                return h('div', { className: 'onebot-reminder', key: item.id },
                  h('div', { className: 'onebot-reminder-main' },
                    h('div', { className: 'onebot-reminder-text' },
                      `#${item.id} ${item.title}`),
                    h('div', { className: 'onebot-reminder-meta' },
                      `${TASK_LABELS[item.state] || item.state || '未知'}`
                      + ` · ${item.ownerKind === 'gui' ? '本地界面' : 'DSH'}`
                      + ` · 创建 ${taskTime(item.createdAt)}`
                      + (item.result ? ` · ${item.result.slice(0, 120)}` : '')),
                    item.error ? h('div', { className: 'onebot-error' }, item.error) : null,
                    detailOpen && detail
                      ? h('div', { style: { marginTop: '6px' } },
                          detail.instructions
                            ? h('details', {},
                                h('summary', {}, '任务要求'),
                                h('div', { className: 'onebot-reminder-meta', style: { whiteSpace: 'pre-wrap' } }, detail.instructions))
                            : null,
                          Array.isArray(detail.logs) && detail.logs.length
                            ? h('details', {},
                                h('summary', {}, `执行日志（${detail.logs.length}）`),
                                h('div', { className: 'onebot-reminder-meta', style: { whiteSpace: 'pre-wrap' } },
                                  detail.logs.map((row) => `${row.seq !== undefined ? `#${row.seq} ` : ''}${row.type || ''}${row.tool ? ` ${row.tool}` : ''}${row.output ? `\n${row.output}` : ''}`).join('\n\n')))
                            : null,
                          Array.isArray(detail.artifacts) && detail.artifacts.length
                            ? h('div', { className: 'onebot-reminder-meta' },
                                `产物：${detail.artifacts.map((file) => `${file.name} (${file.bytes} B)`).join('、')}`)
                            : null,
                        )
                      : null,
                  ),
                  h('div', { style: { display: 'flex', flexDirection: 'column', gap: '6px' } },
                    h('button', {
                      type: 'button', className: 'onebot-button',
                      onClick: () => setOpenId(detailOpen ? '' : item.id),
                    }, detailOpen ? '收起' : '详情'),
                    ['queued', 'starting', 'running', 'waiting_input'].includes(item.state)
                      ? h('button', {
                          type: 'button', className: 'onebot-button', disabled: busy,
                          onClick: () => cancel(item.id),
                        }, '取消')
                      : null,
                  ),
                )
              }),
            )
          : null,
      )
    }

    function Card() {
      const [status, setStatus] = useState(null)
      const [login, setLogin] = useState(null)
      const [busy, setBusy] = useState(false)
      const [error, setError] = useState('')
      const [advanced, setAdvanced] = useState(false)
      const [settings, setSettings] = useState({ value: {}, user: {}, writable: false })
      const alive = useRef(true)

      useEffect(() => {
        const hooks = Card.hooks
        if (!hooks || !hooks.scope) return undefined
        const scope = hooks.scope
        const project = () => {
          const snapshot = scope.getSnapshot()
          return {
            value: snapshot.value || {},
            user: snapshot.user || {},
            writable: snapshot.writable !== false,
          }
        }
        setSettings(project())
        return scope.subscribe(() => setSettings(project()))
      }, [])

      useEffect(() => {
        alive.current = true
        let timer = null
        const tick = () => {
          getJson(STATUS_URL)
            .then((data) => {
              if (!alive.current) return
              setStatus(data)
            })
            .catch((failure) => {
              if (!alive.current) return
              setStatus({ ok: false, error: failure.message })
            })
            .finally(() => {
              if (alive.current) timer = setTimeout(tick, 5000)
            })
        }
        tick()
        return () => {
          alive.current = false
          if (timer !== null) clearTimeout(timer)
        }
      }, [])

      useEffect(() => {
        let timer = null
        let stopped = false
        const tick = () => {
          getJson(LOGIN_STATUS_URL)
            .then((data) => {
              if (stopped) return
              setLogin(data)
              if (data.account) setStatus((current) => ({ ...(current || {}), clawbot: data.account }))
              const active = data.state === 'waiting' || data.state === 'scanned'
                || data.state === 'need_verifycode' || data.state === 'starting'
              timer = setTimeout(tick, active ? 1500 : 5000)
            })
            .catch(() => {
              if (!stopped) timer = setTimeout(tick, 8000)
            })
        }
        tick()
        return () => {
          stopped = true
          if (timer !== null) clearTimeout(timer)
        }
      }, [])

      const run = async (action) => {
        setBusy(true)
        setError('')
        try {
          return await action()
        } catch (failure) {
          setError(failure.message)
          return null
        } finally {
          setBusy(false)
        }
      }

      const onLogin = () => run(async () => {
        const data = await postJson(LOGIN_URL, {})
        setLogin(data)
      })
      const onCancel = () => run(async () => {
        const data = await postJson(CANCEL_URL, {})
        setLogin({ state: 'idle' })
        if (data.account) setStatus((current) => ({ ...(current || {}), clawbot: data.account }))
      })
      const onVerify = (code) => run(async () => {
        const data = await postJson(VERIFY_URL, { code })
        setLogin(data)
      })
      const onStart = () => run(async () => {
        const data = await postJson(START_URL, {})
        if (!data.ok) setError(data.output || data.error || '启动失败')
        const fresh = await getJson(STATUS_URL).catch(() => null)
        if (fresh) setStatus(fresh)
      })
      const onStop = () => run(async () => {
        const data = await postJson(STOP_URL, {})
        if (!data.ok) setError(data.output || data.error || '停止失败')
        const fresh = await getJson(STATUS_URL).catch(() => null)
        if (fresh) setStatus(fresh)
      })
      const [notice, setNotice] = useState('')
      const onPushIntel = () => run(async () => {
        setNotice('')
        const data = await postJson(INTEL_URL, {})
        setNotice(data.message || '已推送今日个人情报海报')
      })
      const onFlushOutbox = () => run(async () => {
        setNotice('')
        const data = await postJson(OUTBOX_FLUSH_URL, {})
        setNotice(`补发队列已刷新（成功 ${data.sent || 0}，剩余 ${data.remaining || 0}）`)
        const fresh = await getJson(STATUS_URL).catch(() => null)
        if (fresh) setStatus(fresh)
      })

      ensureStyle()

      const botAlive = Boolean(status && status.ok && status.health)
      const tokenReady = Boolean(status && status.auth && status.auth.configured)

      return h(
        'div',
        { className: 'onebot-card' },
        h('div', { className: 'onebot-body' },
          h(LoginSection, {
            clawbot: (status && status.clawbot) || (login && login.account),
            login, busy, error,
            onLogin, onCancel, onVerify,
          }),
          h(BotSection, {
            status, busy, onStart, onStop, onPushIntel, onFlushOutbox, notice, error: '',
          }),
          h(CopilotSection, { alive: botAlive, configured: tokenReady, busy, run }),
          h(TakeoverSection, { alive: botAlive, configured: tokenReady, busy, run }),
          h(TaskSection, { busy, run }),
          h(ReminderSection, { busy, run }),
          h(MediaSection),
          h('div', { className: 'onebot-row' },
            h('div', { className: 'onebot-row-main' },
              h('div', { className: 'onebot-title' }, '本机配置'),
              h('div', { className: 'onebot-sub' },
                advanced ? '保存后会立即重载插件；控制令牌只发给本机。' : '项目路径、健康接口和控制令牌'),
            ),
            h('button', {
              type: 'button', className: 'onebot-button',
              onClick: () => setAdvanced((value) => !value),
            }, advanced ? '收起' : '展开'),
          ),
          advanced ? h(SettingsForm, { settings, busy, onChanged: () => {
            const hooks = Card.hooks
            if (hooks && hooks.scope) {
              const snapshot = hooks.scope.getSnapshot()
              setSettings({
                value: snapshot.value || {},
                user: snapshot.user || {},
                writable: snapshot.writable !== false,
              })
            }
          } }) : null,
        ),
      )
    }

    function SettingsForm({ settings, onChanged }) {
      const value = settings.value || {}
      const writable = settings.writable !== false
      const save = (field, text) => {
        const hooks = Card.hooks
        if (!hooks || !hooks.scope || !writable) return
        const trimmed = String(text || '').trim()
        if (trimmed === '') hooks.scope.unset(field)
        else hooks.scope.set(field, trimmed)
        onChanged()
      }
      const numeric = (field, text) => {
        const parsed = Number(text)
        if (!Number.isFinite(parsed)) return
        const hooks = Card.hooks
        if (!hooks || !hooks.scope || !writable) return
        hooks.scope.set(field, parsed)
        onChanged()
      }
      const input = (label, field, placeholder, type) => h('div', { className: 'onebot-row' },
        h('div', { className: 'onebot-row-main' },
          h('div', { className: 'onebot-title' }, label),
          h('div', { className: 'onebot-sub' }, placeholder),
        ),
        h('input', {
          className: 'onebot-input',
          type: type || 'text',
          'aria-label': label,
          defaultValue: value[field] === undefined ? '' : value[field],
          disabled: !writable,
          placeholder: placeholder,
          onBlur: (event) => save(field, event.target.value),
        }),
      )

      const toggle = (label, field, hint) => h('div', { className: 'onebot-row' },
        h('div', { className: 'onebot-row-main' },
          h('div', { className: 'onebot-title' }, label),
          h('div', { className: 'onebot-sub' }, hint),
        ),
        h('button', {
          type: 'button',
          className: `onebot-switch${value[field] === true ? ' on' : ''}`,
          disabled: !writable,
          'aria-pressed': value[field] === true,
          'aria-label': `${label}：${value[field] === true ? '开' : '关'}`,
          onClick: () => {
            const hooks = Card.hooks
            if (!hooks || !hooks.scope || !writable) return
            hooks.scope.set(field, value[field] !== true)
            onChanged()
          },
        }),
      )

      const list = (label, field, hint) => h('div', { className: 'onebot-row' },
        h('div', { className: 'onebot-row-main' },
          h('div', { className: 'onebot-title' }, label),
          h('div', { className: 'onebot-sub' }, hint),
        ),
        h('input', {
          className: 'onebot-input',
          key: Array.isArray(value[field]) ? value[field].join(',') : '',
          'aria-label': label,
          defaultValue: Array.isArray(value[field]) ? value[field].join(', ') : '',
          disabled: !writable,
          placeholder: 'wxid_a, wxid_b',
          onBlur: (event) => {
            const hooks = Card.hooks
            if (!hooks || !hooks.scope || !writable) return
            const items = event.target.value.split(',').map((item) => item.trim()).filter(Boolean)
            if (items.length === 0) hooks.scope.unset(field)
            else hooks.scope.set(field, items)
            onChanged()
          },
        }),
      )

      return h('div', null,
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '微信侧'),
            h('div', { className: 'onebot-sub' },
              '固定微信会话的模型；留空则跟随全局默认。改完下一条消息生效。'),
          ),
        ),
        input('Provider', 'provider', '例如 magpie；留空跟随全局'),
        input('模型', 'model', '例如 group/vibe-deepseek；留空跟随全局'),
        input('思考等级', 'reasoningEffort', '例如 high、max；留空用模型默认'),
        list('允许的微信用户', 'allowFrom', '逗号分隔；留空仅扫码本人'),
        toggle('图片直接附给模型', 'attachImages', '关掉会退回视觉工具读路径，更慢'),
        toggle('自动记忆', 'autoMemory', '由当前模型判断哪些个人信息值得记住'),
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '本机 bot'),
            h('div', { className: 'onebot-sub' }, '用于启动、停止和受控发送'),
          ),
        ),
        input('bot 项目目录', 'projectRoot', '包含 wxbot.sh 和 bot.py 的绝对路径'),
        input('健康检查地址', 'healthUrl', 'http://127.0.0.1:36060/health'),
        input('控制令牌', 'controlToken', '留空且连接本机时默认自动从 bot_config.json 读取', 'password'),
        toggle('自动发现本机控制令牌', 'autoDiscoverToken', '仅本机 127.0.0.1 生效，绝不把令牌暴露给前端或模型'),
        toggle('注入 ClawBot 指挥官手册', 'commanderGuidance', '让微信里的「微信ClawBot」原生理解如何指挥本机 onebot'),
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '控制接口超时'),
            h('div', { className: 'onebot-sub' }, '毫秒，2000–120000；含读取响应时间'),
          ),
          h('input', {
            className: 'onebot-input', type: 'number', min: 2000, max: 120000,
            'aria-label': '控制接口超时',
            defaultValue: value.controlTimeoutMs === undefined ? 30000 : value.controlTimeoutMs,
            disabled: !writable,
            onBlur: (event) => numeric('controlTimeoutMs', event.target.value),
          }),
        ),
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '单条字数上限'),
              h('div', { className: 'onebot-sub' }, '1–500；后端每个气泡硬上限为 500'),
          ),
          h('input', {
            className: 'onebot-input', type: 'number', min: 1, max: 500,
            'aria-label': '单条字数上限',
            defaultValue: value.maxSendChars === undefined ? 500 : value.maxSendChars,
            disabled: !writable,
            onBlur: (event) => numeric('maxSendChars', event.target.value),
          }),
        ),
      )
    }

    const inject = ['slots', 'configForms']

    function apply(ctx) {
      const scope = ctx.configForms.get(NAMESPACE)
      Card.hooks = { scope }
      ctx.effect(() => ctx.configForms.whileServed([NAMESPACE], () =>
        ctx.slots.inject('plugins.bundle.config', () =>
        ctx.slots.register(
          {
            name: 'plugins.bundle.config',
            key: 'dsh-onebot-control',
            id: NAMESPACE,
            order: 50,
          },
          Card,
        ),
        ),
      ), 'onebot: settings card')
    }

    exports.apply = apply
    exports.inject = inject
    exports.name = 'dsh-onebot-control-client'
    return module.exports
  },
})
