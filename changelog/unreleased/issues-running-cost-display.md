**The menubar shows what a run going now is on and what it's cost so far.** The runs window's Issues column was
blank for a run on one of the code repo's own issues (`app#231`): it listed only the bug repo's `#N`. It now lists
every issue a run or a queued session is on, as the runner names them, with each one's title in its tooltip, and the
menu's card for a run going now lists them by title too. A run going now showed "–" for its cost until it ended, since
Claude Code gives a session's cost only when it finishes. Now the runs window's Cost, the card's header and the cost
under the issue's row in the menu include an estimate so far, marked `~` (`~$4.29`), which the end line's figure
replaces. The estimate comes from the session's stream: each response's input and cache tokens at its model's list
price, and its output from the length of its text and tool calls plus the stream's thinking-token counts. Against
finished sessions it comes within a few percent, or 15 to 25% low for a session with subagents, whose responses are
only partly in the stream. A resumed round counts only what it added, and the menu reads only what the stream has added
since its last read.
