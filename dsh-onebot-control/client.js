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

    function BotSection({ status, busy, onStart, onStop, error }) {
      const health = status && status.health
      const alive = Boolean(status && status.ok && health)
      const inbound = health && health.inbound
      const outbox = health && health.outbox
      const windows = health && Array.isArray(health.windows) ? health.windows.length : 0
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

      ensureStyle()

      return h(
        'div',
        { className: 'onebot-card' },
        h('div', { className: 'onebot-body' },
          h(LoginSection, {
            clawbot: (status && status.clawbot) || (login && login.account),
            login, busy, error,
            onLogin, onCancel, onVerify,
          }),
          h(BotSection, { status, busy, onStart, onStop, error: '' }),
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
        input('控制令牌', 'controlToken', '与 bot_config.json 的 control_token 相同', 'password'),
        h('div', { className: 'onebot-row' },
          h('div', { className: 'onebot-row-main' },
            h('div', { className: 'onebot-title' }, '单条字数上限'),
            h('div', { className: 'onebot-sub' }, '1–2000'),
          ),
          h('input', {
            className: 'onebot-input', type: 'number', min: 1, max: 2000,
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
