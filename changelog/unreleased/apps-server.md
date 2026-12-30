**The app updates deploy an app's server too.** For a repo that also holds its app's server, `bugflow apps add <checkout>
--server <folder>` runs `npm run deploy` in that folder whenever a new main changes it, after its tests pass and before
the app goes to the devices. A failed deploy is tried again hourly. `bugflow apps hold server` stops it, `release server`
starts it again. Run `bugflow update` on the Mac.
