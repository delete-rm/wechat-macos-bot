/* Console shell: navigation, overview page, theme and search.
 *
 * The legacy page still renders all 40+ sections; this file only decides
 * which ones are visible and gives the user a way to find them. Keeping the
 * routing here means the old per-panel setup code never has to know about it.
 */
(() => {
  "use strict";

  const NAV = [
    {
      group: "控制台",
      items: [
        { id: "overview", label: "总览", icon: "grid", titles: [] },
      ],
    },
    {
      group: "运行",
      items: [
        { id: "ops", label: "运行控制", icon: "power", titles: ["运行控制", "实例概览", "连通测试"] },
        { id: "chats", label: "会话", icon: "chat", titles: ["会话", "待补发"] },
        { id: "memory", label: "记忆大脑", icon: "brain", titles: ["记忆大脑", "图片仓库", "文档理解", "撤回拦截"] },
        { id: "timeline", label: "时间轴", icon: "clock", titles: ["会话时间轴", "撤回前后文", "错过回放"] },
      ],
    },
    {
      group: "群聊",
      items: [
        { id: "digest", label: "日报与简报", icon: "sun", titles: ["每日摘要", "晨间简报", "群周报", "每日归档"] },
        { id: "triage", label: "待处理", icon: "inbox", titles: ["重要消息", "未回复", "话题跟进", "提醒"] },
        { id: "insights", label: "群内洞察", icon: "spark", titles: ["群内洞察", "人物速查", "群内关系", "话题脉络", "上下文透视"] },
        { id: "groups", label: "群务", icon: "users", titles: ["投票与报名", "投票与接龙", "群聊纪要", "周会准备", "公告草稿", "新人指南"] },
        { id: "knowledge", label: "知识库", icon: "book", titles: ["群知识库", "事实卡", "重复问题", "群内黑话", "链接仓库"] },
      ],
    },
    {
      group: "语音与表情",
      items: [
        { id: "voice", label: "语音", icon: "mic", titles: ["声纹", "分群组音色", "语音周报"] },
        { id: "stickers", label: "表情包", icon: "smile", titles: ["表情包词典"] },
      ],
    },
    {
      group: "配置",
      items: [
        { id: "settings", label: "全部设置", icon: "sliders", titles: ["__forms__"] },
        { id: "identity", label: "身份与模型", icon: "key", titles: ["身份与模型"], form: true },
        { id: "trigger", label: "触发与限流", icon: "zap", titles: ["触发规则", "限流"], form: true },
        { id: "memorycfg", label: "记忆与主动能力", icon: "brain", titles: ["会话与记忆", "记忆大脑", "主动能力"], form: true },
        { id: "visioncfg", label: "图片与表情包", icon: "image", titles: ["图片与表情包"], form: true },
        { id: "searchcfg", label: "联网与时效", icon: "globe", titles: ["联网与时效"], form: true },
        { id: "voicecfg", label: "语音条", icon: "mic", titles: ["语音条（bot 说话）"], form: true },
        { id: "sendcfg", label: "发送与通道", icon: "send", titles: ["发送与通道"], form: true },
        { id: "advancedcfg", label: "高级", icon: "tool", titles: ["高级"], form: true },
        { id: "health", label: "配置体检", icon: "check", titles: ["配置体检", "配置备份"] },
        { id: "prompts", label: "分群提示词", icon: "quote", titles: ["分群组提示词"] },
        { id: "misc", label: "订阅与导出", icon: "download", titles: ["关键词订阅", "脱敏导出", "控制媒体", "后台任务", "你了解的人", "谁是谁", "记忆", "晚安定时", "表情包词典"] },
        { id: "deploy", label: "部署与升级", icon: "box", titles: ["本地部署", "版本升级"] },
        { id: "logs", label: "日志", icon: "terminal", titles: ["日志"] },
      ],
    },
  ];

  const ICONS = {
    grid: '<rect x="4" y="4" width="7" height="7" rx="1.6"/><rect x="13" y="4" width="7" height="7" rx="1.6"/><rect x="4" y="13" width="7" height="7" rx="1.6"/><rect x="13" y="13" width="7" height="7" rx="1.6"/>',
    power: '<path d="M12 4v8"/><path d="M7.5 7.5a6 6 0 1 0 9 0"/>',
    chat: '<path d="M4.5 7.5a3 3 0 0 1 3-3h9a3 3 0 0 1 3 3v6a3 3 0 0 1-3 3h-6l-4 3v-3a3 3 0 0 1-2-2.8z"/>',
    brain: '<path d="M9 5.5a2.5 2.5 0 0 0-2.5 2.5 2.5 2.5 0 0 0-1 4.6A2.6 2.6 0 0 0 8 17h1v1.5h6V17h1a2.6 2.6 0 0 0 2.5-4.4 2.5 2.5 0 0 0-1-4.6A2.5 2.5 0 0 0 15 5.5"/><path d="M12 5v13"/>',
    clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.4l3 1.8"/>',
    sun: '<circle cx="12" cy="12" r="3.6"/><path d="M12 3.5v2M12 18.5v2M3.5 12h2M18.5 12h2M6 6l1.4 1.4M16.6 16.6 18 18M18 6l-1.4 1.4M7.4 16.6 6 18"/>',
    inbox: '<path d="M4 13h4l1.4 2h5.2L16 13h4"/><path d="M5.5 5.5h13L20 13v4.5a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5V13z"/>',
    spark: '<path d="M12 4l1.7 5.3L19 11l-5.3 1.7L12 18l-1.7-5.3L5 11l5.3-1.7z"/>',
    users: '<circle cx="9" cy="9" r="3"/><path d="M4 19a5 5 0 0 1 10 0"/><path d="M15.5 6.6a3 3 0 0 1 0 5.6"/><path d="M17 14.4a5 5 0 0 1 3 4.6"/>',
    book: '<path d="M5 5.5A1.5 1.5 0 0 1 6.5 4H19v16H6.5A1.5 1.5 0 0 1 5 18.5z"/><path d="M9 4v16"/>',
    mic: '<rect x="9" y="4" width="6" height="10" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V20"/>',
    smile: '<circle cx="12" cy="12" r="8"/><path d="M9 10h.01M15 10h.01M8.6 14.2a4.2 4.2 0 0 0 6.8 0"/>',
    sliders: '<path d="M5 7h8M17 7h2M5 12h3M12 12h7M5 17h9M18 17h1"/><circle cx="15" cy="7" r="2"/><circle cx="11" cy="12" r="2"/><circle cx="16" cy="17" r="2"/>',
    key: '<circle cx="8.5" cy="15.5" r="4"/><path d="M11.4 12.6 20 4M17 7l2.5 2.5M14.5 9.5 17 12"/>',
    zap: '<path d="M13 3 5.5 13.5H12l-1 7.5 8-11H13z"/>',
    image: '<rect x="4" y="5" width="16" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="m5 17 4.5-4.5L13 16l2.5-2.5L20 18"/>',
    globe: '<circle cx="12" cy="12" r="8"/><path d="M4.4 9.5h15.2M4.4 14.5h15.2"/><path d="M12 4c2.2 2.4 3.2 5 3.2 8S14.2 17.6 12 20c-2.2-2.4-3.2-5-3.2-8S9.8 6.4 12 4z"/>',
    send: '<path d="M20 4 4 11l6 2.5L13 20z"/><path d="m10 13.5 4.5-4.5"/>',
    tool: '<path d="M14.5 5.5a4 4 0 0 0 5 5L10 20a2.5 2.5 0 0 1-3.5-3.5z"/>',
    check: '<circle cx="12" cy="12" r="8"/><path d="m8.5 12.2 2.4 2.4 4.6-4.8"/>',
    quote: '<path d="M7 7h4v5a4 4 0 0 1-4 4M14 7h4v5a4 4 0 0 1-4 4"/>',
    download: '<path d="M12 5v9"/><path d="m8.5 10.5 3.5 3.5 3.5-3.5"/><path d="M5 18.5h14"/>',
    box: '<path d="m12 4 8 4v8l-8 4-8-4V8z"/><path d="m4 8 8 4 8-4M12 12v8"/>',
    terminal: '<rect x="4" y="5" width="16" height="14" rx="2"/><path d="m8 10 2.5 2L8 14M13 14h3"/>',
  };

  const PAGE_META = {
    overview: { title: "总览", eyebrow: "Console", desc: "链路、花费和最近动态，一屏看完。" },
    ops: { title: "运行控制", eyebrow: "Runtime", desc: "启动、停止、重启整条链路，以及通道连通性。" },
    chats: { title: "会话", eyebrow: "Conversation", desc: "bot 在微信里说的话，本机单独留一份。" },
    memory: { title: "记忆大脑", eyebrow: "Memory", desc: "本地档案：原话、图片、语音和撤回前的内容。" },
    timeline: { title: "时间轴", eyebrow: "Archive", desc: "按消息 id 在整段本地档案里来回看。" },
    digest: { title: "日报与简报", eyebrow: "Digest", desc: "每天、每周自动压成一段可读的总结。" },
    triage: { title: "待处理", eyebrow: "Inbox", desc: "重要消息、未回复和到期话题。" },
    insights: { title: "群内洞察", eyebrow: "Insights", desc: "热词、活跃度和人物关系，纯本地聚合。" },
    groups: { title: "群务", eyebrow: "Groups", desc: "投票、接龙、纪要和公告草稿。" },
    knowledge: { title: "知识库", eyebrow: "Knowledge", desc: "群里反复出现的答案、黑话和链接。" },
    voice: { title: "语音", eyebrow: "Voice", desc: "声纹、分群音色与语音周报。" },
    stickers: { title: "表情包", eyebrow: "Stickers", desc: "bot 学到的表情及其含义。" },
    settings: { title: "全部设置", eyebrow: "Settings", desc: "所有配置项按分组铺开，改完记得保存。" },
    health: { title: "配置体检", eyebrow: "Diagnostics", desc: "发消息之前先把明显的坑指出来。" },
    prompts: { title: "分群提示词", eyebrow: "Prompts", desc: "不同群用不同人格和规则。" },
    misc: { title: "订阅与导出", eyebrow: "Tools", desc: "关键词订阅、脱敏导出和后台任务。" },
    deploy: { title: "部署与升级", eyebrow: "Deploy", desc: "准备补丁版微信、打包分享或安全升级。" },
    logs: { title: "日志", eyebrow: "Logs", desc: "最近运行日志，可按关键词或异常过滤。" },
  };

  const state = {
    page: "overview",
    sections: [],
    groups: [],
    platform: "macos",
    overview: null,
    // 每页记住自己的滚动位置：从日志切走再回来时，不该又回到顶部。
    scroll: new Map(),
  };

  const $ = (id) => document.getElementById(id);

  function icon(name, cls = "ico") {
    const body = ICONS[name] || ICONS.grid;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.7");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("class", cls);
    svg.innerHTML = body;
    return svg;
  }

  function titleOf(section) {
    const h2 = section.querySelector(":scope > h2");
    if (!h2) return "";
    const clone = h2.cloneNode(true);
    clone.querySelectorAll(".status-line").forEach((n) => n.remove());
    return (clone.textContent || "").replace(/[—–-]\s*$/, "").trim();
  }

  function classify() {
    const main = $("app-main");
    if (!main) return;
    const sections = Array.from(main.querySelectorAll("section"));
    state.sections = sections.map((node) => ({ node, title: titleOf(node) }));
    state.groups = NAV.map((group) => ({
      ...group,
      items: group.items.map((item) => ({
        ...item,
        titles: item.titles || [],
        nodes: state.sections
          .filter((sec) => {
            const titles = item.titles || [];
            // 「全部设置」匹配的是表单容器里的分组，不是页面上的某个按钮。
            if (titles.includes("__forms__")) return node_inside_forms(sec.node) && sec.title;
            return titles.includes(sec.title);
          })
          .map((sec) => sec.node),
      })),
    }));
  }

  function node_inside_forms(node) {
    return Boolean(node.closest("#forms"));
  }

  function goto(page, { scroll = true, historyMode = "push" } = {}) {
    if (!PAGE_META[page] && !state.groups.some((g) => g.items.some((i) => i.id === page))) {
      page = "overview";
    }
    if (scroll && state.page && state.page !== page) {
      state.scroll.set(state.page, window.scrollY || 0);
    }
    state.page = page;
    const main = $("app-main");
    main.dataset.page = page === "overview" ? "overview" : "page";
    main.dataset.layout = page === "settings" ? "settings" : "grid";

    // 这几个容器在旧样式里有自己的 display 规则，单靠 hidden 会被盖掉。
    $("overview-page").style.display = page === "overview" ? "" : "none";
    $("page-head").style.display = page === "overview" ? "none" : "flex";
    document.getElementById("config-banner").classList.toggle("is-overview", page === "overview");
    document.getElementById("update-banner").classList.toggle("is-overview", page === "overview");
    // 表单和右侧面板在总览里不参与排版；切走时再把它们放出来。
    const isOverview = page === "overview";
    const formsWrap = document.getElementById("forms");
    const rightWrap = document.querySelector("#app-main > .right");
    if (formsWrap) formsWrap.style.display = isOverview ? "none" : "";
    if (rightWrap) rightWrap.style.display = isOverview ? "none" : "";

    const visible = new Set();
    if (page !== "overview") {
      const item = state.groups.flatMap((g) => g.items).find((i) => i.id === page);
      if (item) item.nodes.forEach((n) => visible.add(n));
      // 「全部设置」只在设置分组里显示表单本身，不叠加各分组。
      if (page === "settings") {
        state.groups
          .flatMap((g) => g.items)
          .filter((i) => i.form)
          .forEach((i) => i.nodes.forEach((n) => visible.add(n)));
      }
    }

    for (const sec of state.sections) {
      sec.node.hidden = page === "overview" ? true : !visible.has(sec.node);
    }

    // 栏数交给内容决定：只有右栏的页面占满整行，只有表单的页面
    // 不被空的右栏挤窄。
    if (page === "overview") {
      main.dataset.rail = "none";
    } else {
      const inRight = (node) => Boolean(node.closest(".right"));
      const anyLeft = [...visible].some((node) => !inRight(node));
      const anyRight = [...visible].some((node) => inRight(node));
      main.dataset.rail = anyLeft && anyRight ? "both" : anyLeft ? "left" : anyRight ? "right" : "none";
    }

    // 顶栏标题
    const item = state.groups.flatMap((g) => g.items).find((i) => i.id === page);
    const meta = PAGE_META[page] || {
      title: (item && item.label) || page,
      eyebrow: (item && item.form) ? "Settings" : "",
      desc: "",
    };
    $("page-title").childNodes[0].nodeValue = meta.title;
    $("page-heading").textContent = meta.title;
    $("page-eyebrow").textContent = meta.eyebrow || "";
    $("page-desc").textContent = meta.desc || "";

    // 导航选中态
    document.querySelectorAll("#nav-groups .nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.page === page);
    });

    if (page === "overview") renderOverview();
    primePanel(page);
    if (scroll) {
      const remembered = state.scroll.get(page) || 0;
      window.scrollTo({ top: remembered, behavior: "auto" });
    }
    closeNav();
    if (location.hash !== "#" + page) {
      // 导航和搜索都进历史栈，浏览器前进/后退才有可回放的页面。
      if (historyMode === "push") history.pushState(null, "", "#" + page);
      else if (historyMode === "replace") history.replaceState(null, "", "#" + page);
    }
  }

  function renderNav() {
    const box = $("nav-groups");
    if (!box) return;
    box.replaceChildren();
    const fragment = document.createDocumentFragment();
    for (const group of state.groups) {
      const label = document.createElement("div");
      label.className = "nav-group";
      label.textContent = group.group;
      fragment.append(label);
      for (const item of group.items) {
        // 总览没有对应区块，但它是首页入口，必须常驻。
        if (item.id !== "overview" && !item.nodes.length && !item.form) continue;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "nav-item";
        btn.dataset.page = item.id;
        btn.append(icon(item.icon));
        const span = document.createElement("span");
        span.className = "label";
        span.textContent = item.label;
        btn.append(span);
        btn.onclick = () => goto(item.id);
        fragment.append(btn);
      }
    }
    box.append(fragment);
  }

  function refreshBadges(overview) {
    if (!overview) return;
    const set = (page, value, kind) => {
      const btn = document.querySelector(`#nav-groups .nav-item[data-page="${page}"]`);
      if (!btn) return;
      let badge = btn.querySelector(".nav-badge");
      if (!value) { if (badge) badge.remove(); return; }
      if (!badge) {
        badge = document.createElement("span");
        badge.className = "nav-badge";
        btn.append(badge);
      }
      badge.textContent = value;
      badge.classList.toggle("hot", kind === "hot");
      badge.classList.toggle("warn", kind === "warn");
    };
    const bot = (overview.components || {}).bot || {};
    set("ops", bot.running ? "" : "离线", "warn");
    const outbox = ((bot.outbox || {}).count) || 0;
    set("chats", outbox ? String(outbox) : "", "warn");
    const recalled = ((overview.brain || {}).recalled) || 0;
    set("memory", recalled > 0 ? String(recalled) : "", "hot");
  }

  // ── Overview ────────────────────────────────────────────────

  function fmtNum(value) {
    const n = Number(value) || 0;
    if (n >= 1e8) return (n / 1e8).toFixed(1) + "亿";
    if (n >= 1e4) return (n / 1e4).toFixed(1) + "万";
    return n.toLocaleString("zh-CN");
  }

  function fmtBytes(value) {
    const n = Number(value) || 0;
    if (n >= 1 << 30) return (n / (1 << 30)).toFixed(1) + " GB";
    if (n >= 1 << 20) return (n / (1 << 20)).toFixed(1) + " MB";
    if (n >= 1024) return (n / 1024).toFixed(0) + " KB";
    return n + " B";
  }

  function fmtMoney(value) {
    const n = Number(value) || 0;
    if (!n) return "¥0";
    return "¥" + n.toFixed(n < 1 ? 3 : 2);
  }

  function fmtAgo(ts) {
    const t = Number(ts) || 0;
    if (!t) return "";
    const diff = Math.max(0, Date.now() / 1000 - t);
    if (diff < 60) return "刚刚";
    if (diff < 3600) return Math.floor(diff / 60) + " 分钟前";
    if (diff < 86400) return Math.floor(diff / 3600) + " 小时前";
    return Math.floor(diff / 86400) + " 天前";
  }

  function greeting() {
    const h = new Date().getHours();
    if (h < 6) return "夜深了";
    if (h < 11) return "早上好";
    if (h < 14) return "中午好";
    if (h < 18) return "下午好";
    return "晚上好";
  }

  function kpi({ label, value, sub, iconName, accent }) {
    const card = document.createElement("div");
    card.className = "kpi" + (accent ? " accent" : "");
    card.innerHTML = `
      <div class="k-label">${label}</div>
      <div class="k-value">${value}</div>
      <div class="k-sub">${sub || ""}</div>
    `;
    if (iconName) {
      const spark = document.createElement("div");
      spark.className = "k-spark";
      spark.append(icon(iconName, ""));
      card.prepend(spark);
    }
    return card;
  }

  function renderOverview() {
    const box = $("overview-page");
    if (!box) return;
    const ov = state.overview;
    if (!ov) {
      box.innerHTML = '<div class="ov-hero"><div class="ov-greet"><h2>正在读取状态…</h2><p>首次打开会探一次本地链路。</p></div></div>';
      return;
    }
    const bot = (ov.components || {}).bot || {};
    const wechat = (ov.components || {}).wechat || {};
    const send = (ov.components || {}).send || {};
    const health = ov.health || {};
    const usage = ov.usage || {};
    const brain = ov.brain || {};
    const ident = (health.instance || {});
    const running = Boolean(bot.running);
    // 进程在、健康接口还没起来（刚点启动或正在崩溃重启）时，不能宣称
    // “事件流正常”；否则用户会以为一切就绪，实际一条消息都收不到。
    const botHealth = bot.health || null;
    const starting = running && !botHealth;
    const streamOk = Boolean(botHealth) && !bot.silent;
    const outbox = ((bot.outbox || {}).count) || 0;
    const budget = Number(usage.budget) || 0;
    const spent = Number(usage.today_cost) || 0;
    const ratio = budget > 0 ? Math.min(1, spent / budget) : 0;

    box.replaceChildren();

    const hero = document.createElement("div");
    hero.className = "ov-hero";
    const heroTitle = !running ? "bot 已停止" : starting ? "bot 正在启动" : "bot 正在运行";
    const heroNote = !running
      ? "点下面的启动按钮，或到「运行控制」看整条链路。"
      : starting
        ? `进程已拉起，健康接口还没响应。微信 ${wechat.running ? (wechat.degraded ? "开着但没注入 Gadget" : "在线") : "未连上"}，稍等几秒或到「运行控制」看日志。`
        : `微信 ${wechat.running ? (wechat.degraded ? "在线（未注入 Gadget）" : "在线") : "未连上"} · 发送通道 ${send.running ? "就绪" : (send.degraded ? "待恢复" : "未知")} · 事件流 ${streamOk ? "正常" : "已静默"}`;
    hero.innerHTML = `
      <div class="ov-orbit"></div>
      <div class="ov-greet">
        <div class="kicker">${greeting()} · ${ov.platform === "windows" ? "Windows" : "macOS"}</div>
        <h2>${heroTitle}</h2>
        <p>${heroNote}</p>
        <div class="ov-actions"></div>
      </div>
    `;
    hero.querySelector(".ov-orbit").append(icon("chat", ""));
    const acts = hero.querySelector(".ov-actions");

    const quick = (label, cls, onClick) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = cls;
      b.textContent = label;
      b.onclick = onClick;
      acts.append(b);
      return b;
    };

    const toggle = quick(running ? "重启 bot" : "启动 bot", running ? "" : "primary", async () => {
      toggle.disabled = true;
      const action = running ? "restart" : "start";
      const res = await fetch("/api/control", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action }),
      }).then((r) => r.json()).catch(() => null);
      toggle.disabled = false;
      window.toast && window.toast(res && res.ok ? "已提交" : ((res && (res.detail || res.error)) || "操作失败"), !(res && res.ok));
      setTimeout(loadOverview, 900);
    });
    quick("打开会话", "", () => goto("chats"));
    quick("记忆大脑", "", () => goto("memory"));

    const kpis = document.createElement("div");
    kpis.className = "ov-kpis";
    kpis.append(
      kpi({
        label: "今日花费",
        value: usage.priced ? fmtMoney(spent) : "未配单价",
        sub: budget > 0
          ? `预算 ${fmtMoney(budget)} · 已用 ${Math.round(ratio * 100)}%`
          : "设每日预算后这里会显示额度",
        iconName: "zap",
        accent: true,
      }),
      kpi({
        label: "今日调用",
        value: fmtNum(usage.today_calls),
        sub: `tokens ${fmtNum(usage.today_tokens)} · 失败 ${fmtNum(usage.failed)}`,
        iconName: "spark",
      }),
      kpi({
        label: "本地档案",
        value: fmtNum(brain.total),
        sub: `图片 ${fmtNum(brain.images)} · 语音 ${fmtNum(brain.voices)} · ${fmtBytes(brain.bytes)}`,
        iconName: "brain",
      }),
      kpi({
        label: "撤回存档",
        value: fmtNum(brain.recalled),
        sub: outbox ? `${outbox} 条待补发` : "发送队列空闲",
        iconName: "clock",
      }),
    );

    const cols = document.createElement("div");
    cols.className = "ov-cols";

    // 链路
    const linkPanel = document.createElement("div");
    linkPanel.className = "ov-panel";
    linkPanel.innerHTML = '<h3>链路状态<button class="go" type="button">运行控制 ›</button></h3><div class="ov-body"></div>';
    linkPanel.querySelector(".go").onclick = () => goto("ops");
    const linkBody = linkPanel.querySelector(".ov-body");
    const order = [
      ["wechat", "微信"],
      ["gadget", "Gadget"],
      ["onebot", "OneBot"],
      ["bot", "bot"],
      ["send", "发送通道"],
      ["model", "模型"],
    ];
    for (const [key, fallback] of order) {
      const comp = (ov.components || {})[key];
      if (!comp) continue;
      if (comp.optional && !comp.running && !comp.degraded) continue;
      const row = document.createElement("div");
      row.className = "svc-row";
      const dot = document.createElement("span");
      dot.className = "dot " + (comp.running ? (comp.degraded ? "warn" : "on") : "off");
      const name = document.createElement("span");
      name.className = "svc-name";
      name.textContent = comp.label || fallback;
      const detail = document.createElement("span");
      detail.className = "svc-detail";
      detail.textContent = comp.detail || "";
      detail.title = comp.detail || "";
      row.append(dot, name, detail);
      linkBody.append(row);
    }

    // 最近会话
    const chatPanel = document.createElement("div");
    chatPanel.className = "ov-panel";
    chatPanel.innerHTML = '<h3>最近会话<button class="go" type="button">全部 ›</button></h3><div class="ov-body"></div>';
    chatPanel.querySelector(".go").onclick = () => goto("chats");
    const chatBody = chatPanel.querySelector(".ov-body");
    const chats = ov.chats || [];
    if (!chats.length) {
      chatBody.innerHTML = '<div class="empty">还没有会话记录。</div>';
    } else {
      for (const item of chats.slice(0, 6)) {
        const row = document.createElement("div");
        row.className = "link-row";
        const dot = document.createElement("span");
        dot.className = "dot " + (item.chat_type === "group" ? "on" : "");
        const name = document.createElement("span");
        name.className = "lname";
        name.textContent = item.name || item.key;
        const meta = document.createElement("span");
        meta.className = "lmeta";
        meta.textContent = fmtAgo(item.last_ts);
        row.append(dot, name, meta);
        row.onclick = () => {
          goto("chats");
          setTimeout(() => {
            if (typeof window.__openChat === "function") window.__openChat(item.key);
          }, 60);
        };
        chatBody.append(row);
      }
    }

    cols.append(linkPanel, chatPanel);

    const note = document.createElement("div");
    note.className = "ov-note";
    note.innerHTML = ov.platform === "windows"
      ? '<span>◍</span><div>Windows 走 <b>wcferry</b> 桥，不需要 seed；发送通道未就绪时先看桥是否登录、事件是否收到。</div>'
      : '<span>◍</span><div>补丁版微信重启后 <b>发送 seed</b> 会失效。在微信里手动发一条文本即可恢复；没发出去的回复会进待补发队列，最长等 10 分钟。</div>';

    box.append(hero, kpis, cols, note);
    refreshBadges(ov);
    markTruncated(box);
  }

  // 长群名和长 wxid 会被省略号截断，但截断后没有任何地方能看到全称。
  // 只在真的溢出时挂 title，避免给每一行都加一个多余的悬浮提示。
  function markTruncated(root) {
    // .lname 是 flex 项（flex:1 1 0%; min-width:0），它自己的
    // scrollWidth 被钳到 clientWidth，量不出真实文本宽度。用一个
    // 脱离文档流的克隆体（white-space:nowrap、宽度 auto）来测。
    const probe = document.createElement("span");
    probe.style.cssText =
      "position:absolute;left:-9999px;top:0;visibility:hidden;white-space:nowrap;width:auto;";
    for (const el of root.querySelectorAll(".lname, .svc-detail, .ov-note div")) {
      el.removeAttribute("title");
      const text = (el.textContent || "").trim();
      if (!text) continue;
      if (el.scrollWidth > el.clientWidth + 1) {
        el.title = text;
        continue;
      }
      const cs = getComputedStyle(el);
      probe.style.font = cs.font;
      probe.style.letterSpacing = cs.letterSpacing;
      probe.textContent = text;
      document.body.append(probe);
      const textWidth = probe.getBoundingClientRect().width;
      probe.remove();
      if (textWidth > el.clientWidth + 1) el.title = text;
    }
  }

  async function loadOverview() {
    try {
      const res = await fetch("/overview", { headers: { Accept: "application/json" } });
      if (!res.ok) return;
      const data = await res.json();
      if (!data || !data.ok) return;
      state.overview = data;
      state.platform = data.platform || "macos";
      // "/overview" 不返回版本号；从 bot 健康摘要里取，拿不到就保持 —
      // 也不要显示成 "vundefined"。
      const version = data.version || (data.health || {}).version || "";
      if (version) $("build-version").textContent = "v" + version;
      if (state.page === "overview") renderOverview();
      refreshBadges(data);
    } catch (error) {
      // 首页拿不到状态时保持骨架，不弹错误打断设置页。
    }
  }

  // ── Theme ───────────────────────────────────────────────────

  const THEME_KEY = "wxbot.theme";

  function applyTheme(choice) {
    const root = document.documentElement;
    const effective = choice === "system"
      ? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")
      : choice;
    root.dataset.theme = effective;
    root.dataset.themeChoice = choice;
    document.querySelectorAll("#theme-seg button").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.themeChoice === choice);
    });
    try { localStorage.setItem(THEME_KEY, choice); } catch (error) {}
  }

  function initTheme() {
    let choice = "system";
    try { choice = localStorage.getItem(THEME_KEY) || "system"; } catch (error) {}
    applyTheme(choice);
    document.querySelectorAll("#theme-seg button").forEach((btn) => {
      btn.onclick = () => applyTheme(btn.dataset.themeChoice);
    });
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
      if (document.documentElement.dataset.themeChoice === "system") applyTheme("system");
    });
  }

  // ── Search ──────────────────────────────────────────────────

  function searchIndex() {
    const items = [];
    for (const group of state.groups) {
      for (const item of group.items) {
        if (!item.nodes.length && !item.form) continue;
        items.push({
          type: "page",
          page: item.id,
          label: item.label,
          group: group.group,
          keywords: [item.label, group.group, ...(item.titles || [])].join(" "),
          run: () => goto(item.id),
        });
      }
    }
    for (const sec of state.sections) {
      const page = largestPageFor(sec.node);
      items.push({
        type: "section",
        page,
        label: sec.title,
        group: "面板",
        keywords: sec.title,
        run: () => {
          if (page) goto(page);
          setTimeout(() => {
            sec.node.hidden = false;
            sec.node.scrollIntoView({ behavior: "smooth", block: "center" });
            sec.node.classList.add("flash");
            setTimeout(() => sec.node.classList.remove("flash"), 2400);
          }, 80);
        },
      });
    }
    for (const field of state.fields || []) {
      items.push({
        type: "field",
        page: field.page,
        label: field.label,
        group: field.group,
        keywords: [field.label, field.key, field.help, field.group].join(" "),
        run: () => {
          goto(field.page);
          setTimeout(() => {
            const node = document.getElementById("f-" + field.key);
            const wrap = node ? node.closest(".field") : null;
            if (!wrap) return;
            wrap.scrollIntoView({ behavior: "smooth", block: "center" });
            wrap.classList.add("flash");
            if (node.focus) node.focus({ preventScroll: true });
            setTimeout(() => wrap.classList.remove("flash"), 2400);
          }, 90);
        },
      });
    }
    return items;
  }

  function largestPageFor(node) {
    let best = "";
    let score = -1;
    for (const group of state.groups) {
      for (const item of group.items) {
        if (!item.nodes.includes(node)) continue;
        if (item.id === "settings") continue;
        const s = item.form ? 2 : 1;
        if (s > score) { score = s; best = item.id; }
      }
    }
    return best;
  }

  function initSearch() {
    const input = $("nav-search");
    const pop = $("search-pop");
    if (!input || !pop) return;
    let hits = [];
    let cursor = 0;

    const close = () => { pop.hidden = true; };

    const runHit = (hit) => {
      if (!hit) return;
      close();
      input.blur();
      hit.run();
    };

    const render = () => {
      const q = input.value.trim().toLowerCase();
      if (!q) { close(); return; }
      hits = searchIndex()
        .filter((item) => item.keywords.toLowerCase().includes(q))
        .slice(0, 12);
      cursor = Math.min(cursor, Math.max(0, hits.length - 1));
      pop.replaceChildren();
      if (!hits.length) {
        pop.innerHTML = '<div class="search-empty">没有匹配的设置或面板。</div>';
        pop.hidden = false;
        return;
      }
      hits.forEach((hit, index) => {
        const row = document.createElement("div");
        row.className = "search-hit" + (index === cursor ? " on" : "");
        // 命中项来自用户输入过的字段名或聊天标题，不能直接拼 innerHTML。
        const name = document.createElement("span");
        name.textContent = hit.label;
        const group = document.createElement("small");
        group.textContent = hit.group;
        row.append(name, group);
        row.onmousedown = (event) => { event.preventDefault(); runHit(hit); };
        pop.append(row);
      });
      pop.hidden = false;
    };

    input.addEventListener("input", () => { cursor = 0; render(); });
    input.addEventListener("focus", render);
    input.addEventListener("blur", () => setTimeout(close, 120));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") { input.value = ""; close(); input.blur(); return; }
      if (event.key === "ArrowDown") {
        event.preventDefault();
        cursor = Math.min(hits.length - 1, cursor + 1);
        render();
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        cursor = Math.max(0, cursor - 1);
        render();
      } else if (event.key === "Enter") {
        event.preventDefault();
        runHit(hits[cursor]);
      }
    });

    document.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        input.focus();
        input.select();
      }
    });

    // 单键导航：G 然后按 O/C/M/L 快速跳页，? 打开快捷键提示。
    let pendingG = 0;
    document.addEventListener("keydown", (event) => {
      const tag = (event.target && event.target.tagName) || "";
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(tag) || event.target.isContentEditable) return;
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const now = Date.now();
      if (event.key === "g" || event.key === "G") {
        pendingG = now;
        return;
      }
      if (now - pendingG < 900) {
        const map = { o: "overview", c: "chats", m: "memory", l: "logs", s: "settings", r: "ops" };
        const target = map[event.key.toLowerCase()];
        if (target) {
          event.preventDefault();
          pendingG = 0;
          goto(target);
          return;
        }
      }
      if (event.key === "?" || (event.shiftKey && event.key === "/")) {
        event.preventDefault();
        window.wxbotShell.toast("⌘K 搜索 · G→O 总览 · G→C 会话 · G→M 记忆 · G→L 日志 · G→R 运行");
      }
    });
  }

  // ── Pointer sheen ───────────────────────────────────────────

  function initSheen() {
    const main = $("app-main");
    if (!main) return;
    main.addEventListener("pointermove", (event) => {
      const card = event.target.closest("section");
      if (!card) return;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--mx", ((event.clientX - rect.left) / rect.width) * 100 + "%");
      card.style.setProperty("--my", ((event.clientY - rect.top) / rect.height) * 100 + "%");
    }, { passive: true });
  }

  // ── Drawer ──────────────────────────────────────────────────

  function closeNav() {
    $("app-nav").classList.remove("open");
    $("nav-backdrop").hidden = true;
  }

  function initDrawer() {
    $("btn-nav-toggle").onclick = () => {
      const open = $("app-nav").classList.toggle("open");
      $("nav-backdrop").hidden = !open;
      if (open) {
        // 抽屉打开后把焦点送进导航，键盘用户不必再 Tab 一路穿过去。
        const active = document.querySelector("#nav-groups .nav-item.active");
        (active || document.querySelector("#nav-groups .nav-item"))?.focus();
      }
    };
    $("nav-backdrop").onclick = closeNav;
    // Esc 关闭抽屉是最基本的键盘预期；之前只处理遮罩点击。
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const nav = $("app-nav");
      if (!nav || !nav.classList.contains("open")) return;
      closeNav();
      $("btn-nav-toggle").focus();
    });
  }

  // ── Boot ────────────────────────────────────────────────────

  function boot() {
    initTheme();
    classify();
    renderNav();
    initSearch();
    initSheen();
    initDrawer();
    const hash = (location.hash || "").replace("#", "");
    goto(hash && (PAGE_META[hash] || state.groups.some((g) => g.items.some((i) => i.id === hash))) ? hash : "overview", { historyMode: "replace" });
    // 手动改地址栏或浏览器前进/后退都要真的切页：之前只处理点击，
    // 地址变了界面不动。
    const syncFromHash = () => {
      const next = (location.hash || "").replace("#", "");
      if (next && next !== state.page) goto(next, { historyMode: "none" });
    };
    window.addEventListener("hashchange", syncFromHash);
    window.addEventListener("popstate", syncFromHash);
    loadOverview();
    // 页面在后台时不要每 15 秒探一次链路；回到前台立刻补一次。
    setInterval(() => {
      if (document.visibilityState === "visible") loadOverview();
    }, 15000);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") loadOverview();
    });
  }

  // Forms are rendered by the legacy script on every refresh, so the form
  // pages are re-classified when that happens. A MutationObserver is cheaper
  // than polling and also covers search jumping into a freshly drawn panel.
  let lastShape = "";

  function shape() {
    return state.sections.map((s) => s.title).join("|");
  }

  function watchForms() {
    const forms = $("forms");
    if (!forms) return;
    let timer = null;
    new MutationObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        const before = shape();
        const previous = state.page;
        classify();
        // 只有区块结构真的变了才重建导航；保存配置后重绘表单通常
        // 只是换了一遍同样的分组，重建会让侧栏闪一下并丢焦点。
        if (shape() !== before) {
          renderNav();
          refreshBadges(state.overview);
        }
        collectFields();
        // 不滚动：用户可能正在表单里编辑，突然跳回顶部很打断。
        goto(previous, { scroll: false });
      }, 120);
    }).observe(forms, { childList: true });
  }

  function collectFields() {
    const fields = [];
    for (const group of state.groups) {
      for (const item of group.items) {
        if (!item.form) continue;
        for (const node of item.nodes) {
          node.querySelectorAll(".field").forEach((wrap) => {
            const label = wrap.querySelector("label");
            const control = wrap.querySelector("input,select,textarea");
            if (!label || !control || !control.id) return;
            fields.push({
              key: control.id.replace(/^f-/, ""),
              label: (label.textContent || "").trim(),
              group: item.label,
              help: wrap.querySelector(".help")?.textContent || "",
              page: item.id,
            });
          });
        }
      }
    }
    state.fields = fields;
  }

  // ── Lazy panels ─────────────────────────────────────────────

  // 旧脚本启动时会串行加载语音、提醒、媒体、任务、日志等面板。总览页
  // 只需要链路和花费，其余等真正进入对应页面再取。这里只维护「哪些页
  // 已经激活过」，具体加载函数由 index.html 注册。
  const panelLoaders = new Map();
  const loadedPanels = new Set();

  function registerPanel(page, loader) {
    if (!panelLoaders.has(page)) panelLoaders.set(page, []);
    panelLoaders.get(page).push(loader);
  }

  function primePanel(page) {
    if (loadedPanels.has(page)) return;
    const list = panelLoaders.get(page);
    if (!list) return;
    loadedPanels.add(page);
    for (const task of list) {
      try { Promise.resolve(task()).catch(() => {}); } catch (error) {}
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      boot();
      watchForms();
      setTimeout(collectFields, 600);
    });
  } else {
    boot();
    watchForms();
    setTimeout(collectFields, 600);
  }

  // Exposed for the legacy inline script.
  window.wxbotShell = { goto, loadOverview, registerPanel, currentPage: () => state.page, toast: (msg, bad) => {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.className = "toast show" + (bad ? " bad" : "");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => { el.className = "toast"; }, bad ? 5200 : 2600);
  } };
})();
