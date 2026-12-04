import Foundation

/// One thing a run did, from its stream (claude -p --output-format stream-json --verbose).
struct StreamEntry: Identifiable, Equatable {
    /// `.prompt` isn't from the stream: it's the prompt the run started with, which WatchView adds.
    enum Kind { case info, prompt, text, tool, done }

    var id = 0
    let kind: Kind
    let time: Date?
    /// A message's text, a tool call's description (or its name), or how the run ended.
    let title: String
    /// A tool call's name and input (its command, file or pattern); a finished run's final message.
    var detail: String?
    var toolName: String?
    var toolID: String?
    var output: String?
    var isError = false
    /// From a subagent rather than the run itself.
    var nested = false
}

enum StreamParser {
    private static let iso: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    /// The entries one line of the stream adds. Tool results come back as `.done`-less entries with only a toolID
    /// and output, for StreamTail to attach to their call.
    static func entries(from line: Data) -> [StreamEntry] {
        guard let event = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
              let type = event["type"] as? String else { return [] }
        let time = (event["timestamp"] as? String).flatMap { iso.date(from: $0) }
        let nested = !(event["parent_tool_use_id"] is NSNull || event["parent_tool_use_id"] == nil)
        let content = (event["message"] as? [String: Any])?["content"] as? [[String: Any]] ?? []

        switch type {
        case "system" where event["subtype"] as? String == "init":
            let model = event["model"] as? String ?? "?"
            return [StreamEntry(kind: .info, time: time, title: "Started · \(model)")]
        case "assistant":
            return content.compactMap { item in
                switch item["type"] as? String {
                case "text":
                    let text = (item["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                    return text.isEmpty ? nil : StreamEntry(kind: .text, time: time, title: text, nested: nested)
                case "tool_use":
                    let name = item["name"] as? String ?? "tool"
                    let input = item["input"] as? [String: Any] ?? [:]
                    let what = ["command", "file_path", "pattern", "url", "prompt", "query"]
                        .compactMap { input[$0] as? String }.first ?? compact(input)
                    let title = (input["description"] as? String) ?? "\(name) \(what)"
                    return StreamEntry(kind: .tool, time: time, title: oneLine(title), detail: clip(what, 4000),
                                       toolName: name, toolID: item["id"] as? String, nested: nested)
                default:
                    return nil  // thinking
                }
            }
        case "user":
            return content.compactMap { item in
                guard item["type"] as? String == "tool_result", let id = item["tool_use_id"] as? String else { return nil }
                var text: String
                if let s = item["content"] as? String {
                    text = s
                } else if let parts = item["content"] as? [[String: Any]] {
                    text = parts.compactMap { $0["text"] as? String }.joined(separator: "\n")
                    if text.isEmpty && parts.contains(where: { $0["type"] as? String == "image" }) { text = "(an image)" }
                } else {
                    text = ""
                }
                return StreamEntry(kind: .tool, time: time, title: "", toolID: id, output: clip(text, 8000),
                                   isError: item["is_error"] as? Bool ?? false, nested: nested)
            }
        case "result":
            let cost = (event["total_cost_usd"] as? Double).map { String(format: " · $%.2f", $0) } ?? ""
            let subtype = event["subtype"] as? String ?? ""
            let ok = subtype == "success" && !(event["is_error"] as? Bool ?? false)
            let title = ok ? "Finished\(cost)" : "Ended: \(subtype.replacingOccurrences(of: "_", with: " "))\(cost)"
            return [StreamEntry(kind: .done, time: time, title: title, detail: event["result"] as? String, isError: !ok)]
        default:
            return []
        }
    }

    private static func compact(_ value: [String: Any]) -> String {
        guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]) else { return "" }
        return String(decoding: data, as: UTF8.self)
    }
    private static func oneLine(_ s: String) -> String {
        String(s.replacingOccurrences(of: "\n", with: " ").prefix(200))
    }
    static func clip(_ s: String, _ limit: Int) -> String {
        s.count <= limit ? s : String(s.prefix(limit)) + "\n… (\(s.count - limit) more characters)"
    }
}

/// Follows a run's stream file as it grows: reads what's new each second and turns it into entries.
@MainActor
final class StreamTail: ObservableObject {
    @Published private(set) var entries: [StreamEntry] = []
    @Published private(set) var lastChange = Date()
    @Published private(set) var finished = false

    let path: String
    private var offset: UInt64 = 0
    private var partial = Data()
    private var toolIndex: [String: Int] = [:]
    private var task: Task<Void, Never>?

    init(path: String) {
        self.path = path
    }

    func start() {
        guard task == nil else { return }
        task = Task { [weak self] in
            while !Task.isCancelled {
                self?.poll()
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
    }

    func stop() {
        task?.cancel()
        task = nil
    }

    private func poll() {
        guard let handle = FileHandle(forReadingAtPath: path) else { return }
        defer { try? handle.close() }
        let size = (try? handle.seekToEnd()) ?? 0
        guard size > offset else { return }
        try? handle.seek(toOffset: offset)
        guard let data = try? handle.readToEnd(), !data.isEmpty else { return }
        offset += UInt64(data.count)
        partial.append(data)
        // Whole lines only: the writer may be mid-line.
        guard let lastNewline = partial.lastIndex(of: UInt8(ascii: "\n")) else { return }
        let complete = partial[partial.startIndex...lastNewline]
        partial = Data(partial[partial.index(after: lastNewline)...])

        var added = entries
        for line in complete.split(separator: UInt8(ascii: "\n")) {
            for var entry in StreamParser.entries(from: Data(line)) {
                if entry.title.isEmpty, let id = entry.toolID {
                    // A tool's result: onto its call.
                    if let i = toolIndex[id] {
                        added[i].output = entry.output
                        added[i].isError = entry.isError
                    }
                    continue
                }
                entry.id = added.count
                if let id = entry.toolID { toolIndex[id] = added.count }
                // A resumed round starts again (`Started`) after the last round's end, in the same file.
                if entry.kind == .done { finished = true } else if entry.kind == .info { finished = false }
                added.append(entry)
            }
        }
        entries = added
        lastChange = Date()
    }
}
