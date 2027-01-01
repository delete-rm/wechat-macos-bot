// 本地控制台 API 客户端。原生端只读 JSON，不解析 HTML。

import Foundation

typealias JSON = [String: Any]

enum APIError: LocalizedError {
    case badResponse(String)
    case server(String)

    var errorDescription: String? {
        switch self {
        case .badResponse(let message): return message
        case .server(let message): return message
        }
    }
}

final class APIClient {
    let base: URL
    private let session: URLSession

    init(base: URL) {
        self.base = base
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 20
        config.timeoutIntervalForResource = 120
        config.httpMaximumConnectionsPerHost = 4
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        session = URLSession(configuration: config)
    }

    func url(_ path: String) -> URL {
        if path.hasPrefix("http") { return URL(string: path)! }
        return URL(string: path, relativeTo: base)!.absoluteURL
    }

    /// GET，返回值一定是 JSON 对象；失败时抛出后端给的 error 文案。
    func get(_ path: String, _ done: @escaping (Result<JSON, Error>) -> Void) {
        var request = URLRequest(url: url(path))
        request.httpMethod = "GET"
        send(request, done)
    }

    func post(_ path: String, _ body: JSON, _ done: @escaping (Result<JSON, Error>) -> Void) {
        var request = URLRequest(url: url(path))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        send(request, done)
    }

    /// 同步版本，供首次启动加载 state 用（不在主线程调用）。
    func getSync(_ path: String) -> JSON? {
        var request = URLRequest(url: url(path))
        request.timeoutInterval = 8
        let sem = DispatchSemaphore(value: 0)
        var result: JSON?
        session.dataTask(with: request) { data, _, _ in
            defer { sem.signal() }
            if let data, let object = try? JSONSerialization.jsonObject(with: data) as? JSON {
                result = object
            }
        }.resume()
        _ = sem.wait(timeout: .now() + 10)
        return result
    }

    private func send(_ request: URLRequest, _ done: @escaping (Result<JSON, Error>) -> Void) {
        session.dataTask(with: request) { data, response, error in
            let finish: (Result<JSON, Error>) -> Void = { value in
                DispatchQueue.main.async { done(value) }
            }
            if let error {
                finish(.failure(error))
                return
            }
            guard let data else {
                finish(.failure(APIError.badResponse("服务没有返回内容")))
                return
            }
            let object = (try? JSONSerialization.jsonObject(with: data)) as? JSON ?? [:]
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            if let ok = object["ok"] as? Bool, !ok {
                let message = object["error"] as? String ?? "请求失败（HTTP \(status)）"
                finish(.failure(APIError.server(message)))
                return
            }
            if status >= 400 {
                finish(.failure(APIError.badResponse("HTTP \(status)")))
                return
            }
            finish(.success(object))
        }.resume()
    }
}

// MARK: - 取值小工具

func str(_ value: Any?) -> String {
    if let text = value as? String { return text }
    if let number = value as? NSNumber { return number.stringValue }
    return ""
}

func num(_ value: Any?) -> Double {
    if let number = value as? NSNumber { return number.doubleValue }
    if let text = value as? String { return Double(text) ?? 0 }
    return 0
}

func int(_ value: Any?) -> Int { Int(num(value)) }

func dict(_ value: Any?) -> JSON { value as? JSON ?? [:] }

func list(_ value: Any?) -> [JSON] {
    (value as? [Any])?.compactMap { $0 as? JSON } ?? []
}

func strings(_ value: Any?) -> [String] {
    (value as? [Any])?.map { str($0) } ?? []
}

func flag(_ value: Any?) -> Bool {
    if let bool = value as? Bool { return bool }
    if let number = value as? NSNumber { return number.boolValue }
    return false
}

/// 1796734902.4 → "12-08 19:41"
func clock(_ timestamp: Any?) -> String {
    let value = num(timestamp)
    guard value > 1000 else { return "—" }
    let date = Date(timeIntervalSince1970: value)
    let formatter = DateFormatter()
    formatter.dateFormat = "MM-dd HH:mm"
    return formatter.string(from: date)
}

func bytes(_ value: Any?) -> String {
    let size = num(value)
    if size < 1024 { return "\(Int(size)) B" }
    if size < 1024 * 1024 { return String(format: "%.1f KB", size / 1024) }
    if size < 1024 * 1024 * 1024 { return String(format: "%.1f MB", size / 1024 / 1024) }
    return String(format: "%.2f GB", size / 1024 / 1024 / 1024)
}
