**A file the app's project names still goes to the devices when only it changes.** Merges that change only
`.github/`, `.claude/` or the Markdown at the top of the repo skip the build and install, but an app may bundle one of
those (a README for a "What's new" screen) or have a build script that reads `.github/`, and its devices would have
stayed on the old build while the menubar said they had it. Such a file counts as part of the app again when the app's
`project.yml`, a `Package.swift` or the `.xcodeproj` names it, or its top folder, outside a comment.
