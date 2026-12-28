**The app updates keep a Mac app up to date on this Mac too.** For a repo that also builds a Mac app, `bugflow apps add
<checkout> --mac <scheme>` makes this Mac one more of the app's devices, `mac`: each new main is built for it and
replaces the copy in `/Applications` while none of its windows is open, then opens it again if it was running. `bugflow
apps release mac --app <checkout>` starts it. A Mac app that doesn't build never keeps the phones from their update, nor
the other way round. Run `bugflow update` on the Mac.
