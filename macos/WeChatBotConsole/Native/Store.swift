// 共享状态：一次拉取 /api/state，各页面按需再拉自己的接口。

import Foundation

final class Store {
    let api: APIClient
    private(set) var state: JSON = [:]
    private(set) var page: JSON?
    private(set) var pageId = ""
    private var pageCache: [String: JSON] = [:]
    private var pageFetchedAt: [String: Date] = [:]
    private let pageCacheTTL: TimeInterval = 12.0
    var onChange: (() -> Void)?

    init(api: APIClient) {
        self.api = api
    }

    var configValues: JSON { dict(state["config"])["values"] as? JSON ?? [:] }
    var schema: [JSON] { list(dict(state["config"])["schema"]) }
    var probe: JSON { dict(state["probe"]) }
    var components: JSON { dict(probe["components"]) }
    var runtime: JSON { dict(state["runtime"]) }

    func component(_ key: String) -> JSON { dict(components[key]) }

    func load(_ done: (() -> Void)? = nil) {
        api.get("/api/state") { [weak self] result in
            guard let self else { return }
            if case .success(let payload) = result { self.state = payload }
            self.onChange?()
            done?()
        }
    }

    func reloadPage() {
        open(pageId, force: true)
    }

    func open(_ id: String, force: Bool = false) {
        pageId = id
        // 切页时先用缓存；没有缓存就立刻清空，避免把上一页数据当成本页。
        page = pageCache[id]
        let paths = Store.paths(for: id)
        guard !paths.isEmpty else {
            page = nil
            return
        }
        // 12 秒内已有新鲜缓存且非强制刷新：直接复用，不再重复打后端导致界面卡顿。
        if !force, let cachedAt = pageFetchedAt[id],
           pageCache[id] != nil,
           Date().timeIntervalSince(cachedAt) < pageCacheTTL {
            return
        }
        if paths.count == 1 {
            api.get(paths[0]) { [weak self] result in
                guard let self else { return }
                switch result {
                case .success(let payload):
                    self.pageCache[id] = payload
                    self.pageFetchedAt[id] = Date()
                    // 只接受当前页的结果，避免快速切换导航时旧响应覆盖新页。
                    if self.pageId == id { self.page = payload }
                case .failure(let error):
                    // 保留失败原因，界面才能显示「先选一个群」之类的提示。
                    let failure: JSON = ["ok": false, "error": error.localizedDescription]
                    self.pageCache[id] = failure
                    if self.pageId == id { self.page = failure }
                }
                if self.pageId == id { self.onChange?() }
            }
            return
        }
        var merged: JSON = [:]
        let group = DispatchGroup()
        let lock = NSLock()
        var buckets: [JSON] = []
        var successes = 0
        var firstError = ""
        for path in paths {
            group.enter()
            api.get(path) { result in
                lock.lock()
                defer { lock.unlock() }
                switch result {
                case .success(let payload):
                    successes += 1
                    buckets.append(payload)
                case .failure(let error):
                    if firstError.isEmpty { firstError = error.localizedDescription }
                }
                group.leave()
            }
        }
        group.notify(queue: .main) { [weak self] in
            guard let self else { return }
            for payload in buckets {
                for (key, value) in payload where key != "ok" { merged[key] = value }
            }
            // 只有所有接口都失败才算整页失败；部分接口失败（例如
            // 「工作区有未提交改动」导致 upgrade/plan 不可用）时，
            // 其余数据照常显示，错误单独放在 partial_error 里。
            if successes == 0 {
                merged["ok"] = false
                merged["error"] = firstError.isEmpty ? "接口不可用" : firstError
            } else if !firstError.isEmpty {
                merged["partial_error"] = firstError
            }
            self.pageCache[id] = merged
            self.pageFetchedAt[id] = Date()
            if self.pageId == id {
                self.page = merged
                self.onChange?()
            }
        }
    }

    static func paths(for id: String) -> [String] {
        switch id {
        case "home": return ["/api/lifeos"]
        // 以下 7 个中心页均自行异步按需加载当前激活 Tab，不在这里做冗余预拉取
        case "tour", "chats_hub", "takeover", "brain_hub", "groups_hub", "system_hub", "settings_hub":
            return []
        case "overview": return ["/api/usage", "/api/chats"]
        case "lifeos": return ["/api/lifeos"]
        case "ops": return ["/api/health", "/api/send-status"]
        case "chats": return ["/api/chats"]
        case "memory": return ["/api/brain", "/api/health"]
        case "timeline": return ["/api/timeline/bounds", "/api/replay"]
        case "digest": return ["/api/digest"]
        case "triage": return ["/api/inbox"]
        case "insights": return ["/api/insights"]
        case "groups": return ["/api/polls", "/api/live-poll", "/api/minutes"]
        case "knowledge": return ["/api/kb", "/api/facts", "/api/faq", "/api/slang", "/api/links"]
        case "voice": return ["/api/media"]
        case "stickers": return ["/api/stickers"]
        case "health": return ["/api/health"]
        case "prompts": return []
        case "misc": return ["/api/export"]
        // upgrade/plan 要先跑 git status，慢的时候 5 秒以上；
        // 部署页不该被它拖住，升级检查单独在页面里按需提示。
        case "deploy": return ["/api/deploy"]
        case "logs": return ["/api/log"]
        case "usage": return ["/api/usage"]
        case "doctor": return ["/api/doctor"]
        case "backups": return ["/api/backups"]
        case "recall": return ["/api/replay"]
        case "docs": return ["/api/docs"]
        case "trace": return ["/api/trace"]
        case "followups": return ["/api/followups"]
        case "morning": return ["/api/morning"]
        case "radar": return ["/api/radar"]
        case "facts": return ["/api/facts"]
        case "graph": return ["/api/graph"]
        case "threads": return ["/api/threads"]
        case "weekly": return ["/api/weekly"]
        case "guide": return ["/api/guide"]
        case "livepoll": return ["/api/live-poll"]
        case "agenda": return ["/api/agenda"]
        case "bulletin": return ["/api/bulletin"]
        case "decisions": return ["/api/decisions"]
        case "faq": return ["/api/faq"]
        case "slang": return ["/api/slang"]
        case "minutes": return ["/api/minutes"]
        case "replay": return ["/api/replay"]
        case "journal": return ["/api/journal"]
        case "links": return ["/api/links"]
        case "tasks": return ["/api/tasks"]
        case "schedule": return ["/api/schedule"]
        case "media": return ["/api/media"]
        case "export": return ["/api/export"]
        case "sendcfg": return ["/api/send-status"]
        default: return []
        }
    }
}
