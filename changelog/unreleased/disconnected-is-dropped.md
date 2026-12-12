**A phone that drops each connection as it opens shows "connection dropped", not devicectl's raw error.** A phone
on the network with its tunnel up can still drop every connection to it as soon as it opens (devicectl's "The device
disconnected immediately after connecting", CoreDeviceError 4000). The updates didn't recognise that error, so
`apps status` and the menubar showed devicectl's own line, cut off mid-word. It now reads "connection dropped", as
other dropped connections do.
