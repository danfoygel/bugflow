**bugflow updates itself on the Mac.** Within a minute or so of main's tests passing on a change, the Mac runs `bugflow
update --interrupt` by itself: a fix going stops at the end of its current step, and resumes after the update. **Pause
fixer** holds the updates too. Run `bugflow update` on the Mac one last time to get this.
