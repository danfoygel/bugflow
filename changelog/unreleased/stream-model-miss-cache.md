**The menubar no longer re-reads a run's stream for its model on every refresh when the stream has none.** A session
that ended before Claude started has no init event in its stream, so the history's Model column read and parsed up to
64 KB of it every few seconds. The menubar now remembers the stream's size and reads it again only once it has grown.
