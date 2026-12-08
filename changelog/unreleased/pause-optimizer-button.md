**Pause optimizer.** The menubar's pause row has a third button, **Pause optimizer** (`bugflow pause optimizer`),
beside Pause fixer and Pause installs: it stops the optimizer alone, while the fixes go on. An optimizer session
going finishes, and no run starts another, by hand or launchd's, nor asks GitHub whether it's due, until **Resume
optimizer** (`bugflow resume optimizer`); the first run after that starts it if it's due. `bugflow status` says it's
paused, and so does the menubar icon's tooltip. `bugflow pause` and `resume` with nothing named now cover all three.
