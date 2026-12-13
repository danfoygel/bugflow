**A phone just waking up no longer shows as "not answering".** Before installing, the updates ask each device which
build it has, and a phone a while asleep on Wi-Fi often fails that first ask while its connection comes back up. One
failure showed it as "not answering: wake it, same Wi-Fi, or a cable" in the menubar (red, the owner's to sort out),
even as DeviceSquad showed it on the network, until a later pass got an answer. A device that doesn't answer, or whose
connection drops, is now asked twice more within about 20 seconds; locked won't change that fast, so isn't. If it
still hasn't answered and devicectl says its connection is still coming up, it stays "needs an update" for the next
pass, and the pass says "connecting", rather than not answering.
