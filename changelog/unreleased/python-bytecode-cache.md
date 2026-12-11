**bugflow's Python calls start in about half the time.** `bin/bugflow` starts `python3 -I` about 20 times a run, and
for every `bugflow status --json` the menubar asks for. Under `-I`, macOS's `/usr/bin/python3` ignores the bytecode
cache its launcher names and writes none, so each call compiled the standard library it imports again: about 130 ms a
call. Every call now names a cache of bugflow's own (`-X pycache_prefix`, which `-I` doesn't turn off), in
`~/Library/Caches/bugflow/pycache`: about 65 ms. `bugflow config` takes 60 ms, not 116; `bugflow apps status --json`
171, not 264. The few calls that ran without `-I` now run with it too.
