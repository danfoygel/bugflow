**Closing the laptop's lid no longer stops the work going, if it's plugged in.** With `bugflow lid on`, the Mac waits
for the Claude sessions going to finish, bugflow's and the desktop app's, and then sleeps, also when you plug it in
after closing the lid. On battery it sleeps at once, as usual. It's off until you turn it on, and asks for your
password, for a small root launchd job; `bugflow lid off` removes it. Run `bugflow update` on the Mac, then
`bugflow lid on`.
