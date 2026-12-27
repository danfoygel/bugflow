**Opening the menubar's menu, or refreshing it, wakes the fixer.** It checks every repo right away rather than at its next
scheduled check, and a run with fixes going looks for new work then too, so a 👍 you just gave is picked up in seconds
instead of a minute or two. The menubar's own refreshes, every 3 minutes, don't, and a job that keeps coming back still
waits its two minutes. `bugflow wake` does the same by hand. Run `bugflow update` on the Mac.
