**Closing the laptop's lid no longer stops the work going, if you plug it in within a minute.** With `bugflow lid on`,
the Mac waits for the Claude sessions going to finish, bugflow's and the desktop app's, and then sleeps. Closed on
battery, it waits a minute for you to plug it in, then sleeps. The screen goes off as the lid closes. A closed Mac that
gets too hot sleeps, whatever is going, and isn't held awake again for ten minutes. Plugged in, it stays awake five
minutes after the work, to cool down before it sleeps. It's all off until you turn it on, and asks for your password,
for a small root launchd job; `bugflow lid off` removes it. Run `bugflow update` on the Mac, then click **Lid work** at
the top right of the menubar app, which shows whether it's on and switches it (or run `bugflow lid on`).

**With the lid closed, the fixer runs one session at a time.** Close it with several going and all but one pause; they
resume in turn, or all at once when you open it.
