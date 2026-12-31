**A change to a git hook no longer reinstalls the app.** A merge that only touches a `githooks/` or `.githooks/` folder
(`Tools/githooks/pre-push`, say) builds the same app, so the app updates leave the devices alone and the menubar shows
them as having it, unless the app's project names that folder or bundles the one it's in. Run `bugflow update` on the Mac.
