import Foundation

/// Claude couldn't log in, so no fixer session can run (bin/bugflow login_down): $BUGFLOW_HOME/login.failed, with when
/// the first session failed (epoch seconds). The runner takes it away once a session has got an answer from Claude.
struct LoginFailure: Equatable {
    /// nil when the file doesn't say.
    let since: Date?

    static let help = "https://github.com/danfoygel/bugflow#the-fixer-on-the-mac"

    static func read(home: String) -> LoginFailure? {
        guard let text = try? String(contentsOfFile: home + "/login.failed", encoding: .utf8) else { return nil }
        let since = TimeInterval(text.trimmingCharacters(in: .whitespacesAndNewlines))
        return LoginFailure(since: since.map(Date.init(timeIntervalSince1970:)))
    }

    /// The warning at the top of the menu: what's wrong and since when (with the day, when that wasn't today).
    func title(now: Date = Date()) -> String {
        var title = "Claude can't log in, so the fixer is stopped"
        if let since {
            let today = Calendar.current.isDate(since, inSameDayAs: now)
            title += ", since \((today ? Format.time : Format.day).string(from: since))"
        }
        return title + "."
    }

    static let detail = "Renew its token with claude setup-token in Terminal. Waiting work then starts on its own, "
        + "and this goes away within a minute or so of the first session starting."
}

/// The fixer's own token isn't in the keychain (bin/bugflow token_check): $BUGFLOW_HOME/token.missing, with the name of
/// the item it looks for. Its sessions run on this Mac's Claude login meanwhile, until that ends.
struct MissingToken: Equatable {
    let item: String

    static func read(home: String) -> MissingToken? {
        guard let text = try? String(contentsOfFile: home + "/token.missing", encoding: .utf8) else { return nil }
        let item = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return MissingToken(item: item.isEmpty ? "bugflow-claude" : item)
    }

    static let title = "The fixer has no Claude token of its own."
    var detail: String {
        "There's no \(item) in the keychain, so it's using this Mac's Claude login. When that login ends, the fixer "
            + "stops. Make a token with claude setup-token and save it under that name."
    }
}
