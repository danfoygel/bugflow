import Foundation

/// A model's list prices, in dollars per million tokens: what Claude Code's result event bills (its modelUsage's
/// costUSD), with cache writes at 1.25× the input price for 5 minutes and 2× for an hour.
struct ModelPrice: Equatable {
    let input: Double
    let output: Double
    let cacheRead: Double

    /// The prices of the model a stream names (`claude-opus-5-5`), most specific first, so Opus 5.5 isn't priced as
    /// Opus 5. Nil for one it doesn't know: its responses are left out of the estimate rather than guessed at.
    static func of(model: String) -> ModelPrice? {
        let model = model.lowercased()
        return table.first { model.contains($0.key) }?.price
    }

    private static let table: [(key: String, price: ModelPrice)] = [
        ("fable-5-2", ModelPrice(input: 8, output: 40, cacheRead: 0.2)),
        ("mythos-5-2", ModelPrice(input: 8, output: 40, cacheRead: 0.2)),
        ("fable-5", ModelPrice(input: 10, output: 50, cacheRead: 1)),
        ("mythos-5", ModelPrice(input: 10, output: 50, cacheRead: 1)),
        ("opus-5-5", ModelPrice(input: 4, output: 20, cacheRead: 0.2)),
        ("opus-5", ModelPrice(input: 5, output: 25, cacheRead: 0.5)),
        ("opus-4", ModelPrice(input: 5, output: 25, cacheRead: 0.5)),
        ("sonnet-5-5", ModelPrice(input: 2, output: 10, cacheRead: 0.1)),
        ("sonnet-5", ModelPrice(input: 2, output: 10, cacheRead: 0.2)),
        ("sonnet-4", ModelPrice(input: 3, output: 15, cacheRead: 0.3)),
        ("haiku-5-5", ModelPrice(input: 0.1, output: 0.5, cacheRead: 0.01)),
        ("haiku-4", ModelPrice(input: 1, output: 5, cacheRead: 0.1)),
    ]
}

/// What a session going now has cost so far, from its stream. Claude Code gives a session's cost only in the result
/// event it ends a turn with (total_cost_usd, all it has cost so far: a resumed session's counts its earlier rounds),
/// so a session's figure since its last result is an estimate. The stream's assistant events carry each response's
/// usage: its input and cache tokens are right, but its output tokens are as of the response's first token. So its
/// output is the characters of its text and tool calls at about 3 to a token, and its thinking the stream's
/// thinking_tokens events'. Against the result events of runs.log's sessions that comes within a few percent; a session
/// with subagents comes out lower, since their responses are only partly in the stream.
struct StreamCost: Equatable {
    /// One response since the last result: its events repeat its usage, and each carries a block of its content.
    struct Response: Equatable {
        var price: ModelPrice
        var input: Double = 0
        var outputTokens = 0
        var characters = 0

        var cost: Double { input + (Double(outputTokens) + Double(characters) / StreamCost.charactersPerToken) * price.output / 1e6 }
    }

    static let charactersPerToken = 3.0

    /// The last result event's total_cost_usd: what the session had cost when it last ended a turn.
    var lastTotal: Double?
    /// The responses since then, by message id.
    var responses: [String: Response] = [:]
    /// The thinking tokens since then, priced at the session's model's output price.
    var thinkingTokens = 0
    /// The session's model, from its init event.
    var model: String?
    /// How much of the stream has been read: complete lines only.
    var offset: UInt64 = 0

    /// The estimate since the last result. Nil with nothing priced yet.
    var sinceLast: Double? {
        let thinking = model.flatMap(ModelPrice.of(model:)).map { Double(thinkingTokens) * $0.output / 1e6 } ?? 0
        guard !responses.isEmpty || thinking > 0 else { return nil }
        return responses.values.reduce(thinking) { $0 + $1.cost }
    }

    /// What the round going now has cost: the session's cost at its last result less `before`, what runs.log's end
    /// lines say the rounds before this one came to, plus the estimate since that result. Nil before anything is
    /// priced.
    func soFar(before: Double?) -> Double? {
        let since = sinceLast
        guard lastTotal != nil || since != nil else { return nil }
        return max(0, (lastTotal ?? 0) - (before ?? 0)) + (since ?? 0)
    }

    /// Takes one line of the stream into account.
    mutating func add(_ line: Data) {
        guard let event = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
              let type = event["type"] as? String else { return }
        switch type {
        case "system":
            if event["subtype"] as? String == "init", let name = event["model"] as? String { model = name }
            if event["subtype"] as? String == "thinking_tokens" {
                thinkingTokens += (event["estimated_tokens_delta"] as? Int) ?? 0
            }
        case "result":
            lastTotal = (event["total_cost_usd"] as? Double) ?? lastTotal
            responses = [:]
            thinkingTokens = 0
        case "assistant":
            guard let message = event["message"] as? [String: Any], let id = message["id"] as? String,
                  let price = (message["model"] as? String).flatMap(ModelPrice.of(model:)) else { return }
            var response = responses[id] ?? Response(price: price)
            if let usage = message["usage"] as? [String: Any] {
                response.input = Self.inputCost(usage, price)
                response.outputTokens = (usage["output_tokens"] as? Int) ?? 0
            }
            for block in (message["content"] as? [[String: Any]]) ?? [] {
                switch block["type"] as? String {
                case "text": response.characters += ((block["text"] as? String) ?? "").count
                case "tool_use":
                    let input = block["input"].flatMap { try? JSONSerialization.data(withJSONObject: $0) }
                    response.characters += (input?.count ?? 0) + ((block["name"] as? String) ?? "").count
                default: break
                }
            }
            responses[id] = response
        default: break
        }
    }

    /// A response's input side: uncached, cache reads, and cache writes (an hour's at twice the input price, five
    /// minutes' at 1.25 times; a usage with no breakdown, at five minutes').
    static func inputCost(_ usage: [String: Any], _ price: ModelPrice) -> Double {
        let count = { (key: String, dict: [String: Any]) in Double((dict[key] as? Int) ?? 0) }
        var writes = count("cache_creation_input_tokens", usage) * 1.25
        if let split = usage["cache_creation"] as? [String: Any] {
            writes = count("ephemeral_5m_input_tokens", split) * 1.25 + count("ephemeral_1h_input_tokens", split) * 2
        }
        return (count("input_tokens", usage) * price.input + count("cache_read_input_tokens", usage) * price.cacheRead
                + writes * price.input) / 1e6
    }

    /// Each stream's tally so far, by path: the menu reads the runs every few seconds, so only what was added since is
    /// read.
    private static var tallies: [String: StreamCost] = [:]

    /// A stream's tally, read on from where it was last read. A stream that got shorter is read again from the top.
    static func read(logPath: String) -> StreamCost {
        var tally = tallies[logPath] ?? StreamCost()
        let size = ((try? FileManager.default.attributesOfItem(atPath: logPath))?[.size] as? NSNumber)?.uint64Value ?? 0
        if size < tally.offset { tally = StreamCost() }
        if size > tally.offset, let handle = FileHandle(forReadingAtPath: logPath) {
            defer { try? handle.close() }
            try? handle.seek(toOffset: tally.offset)
            if let data = try? handle.read(upToCount: Int(size - tally.offset)),
               let end = data.lastIndex(of: UInt8(ascii: "\n")) {
                // A line still being written waits for the next read.
                let complete = data[data.startIndex..<end]
                for line in complete.split(separator: UInt8(ascii: "\n")) { tally.add(Data(line)) }
                tally.offset += UInt64(end - data.startIndex + 1)
            }
        }
        tallies[logPath] = tally
        return tally
    }
}
