**The app updates work for an app whose Xcode project isn't at the top of its repo.** `bugflow apps add <checkout> --dir
ios` says which folder it's in; without it, `apps add` names the folders that have one. A change outside that folder (an
Android app, a server) no longer counts as a change to the app, so it installs nothing, unless something in the folder names it. Run
`bugflow update` on the Mac.
