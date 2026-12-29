**Closing the laptop's lid no longer stops the work going, if you plug it in within a minute.** With `bugflow lid on`,
the Mac waits for the Claude sessions going to finish, bugflow's and the desktop app's, and then sleeps. Closed on
battery, it waits a minute for you to plug it in, then sleeps. The screen goes off as the lid closes. It's off until you
turn it on, and asks for your password, for a small root launchd job; `bugflow lid off` removes it. Run `bugflow update`
on the Mac, then `bugflow lid on`.
