**The menubar no longer lists every merged fix as missing from every device at startup.** Its first read of the
devices runs before `bugflow status` has named any fix, so it answers which builds have none of them; until the next
read (after a status that can take minutes, then the devices' check of every listed fix), each merged fix of the last
30 days showed "next update" on every device, even ones that had it. The menubar now keeps which fixes each devices
answer was asked about: a fix it wasn't asked about, and that merged before it, is neither listed nor counted as
everywhere, and a "Checking which devices have N fixes…" line stands in for it until the answer comes. A fix merged
after the devices answered is still listed at once, since none of them could have had it.
