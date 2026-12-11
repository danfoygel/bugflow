**The menubar's text gets bigger and smaller with ⌃+ and ⌃−.** In the menu and in the run, history and installs
windows, ⌃+ (or ⌃=) makes the text bigger, ⌃− smaller and ⌃0 puts it back, in steps from 80% to 200% (⌘ works the same
way). It's one size for the whole app, kept across launches. The strip's lights, the number column, the tooltips and the
menu's width grow with the text, so a row still lines up. macOS doesn't scale SwiftUI's text styles itself, so the views
take their fonts from `scaledFont`, which sizes a text style by the app's scale. `--snapshot` also draws the menu at a
bigger size, to `menu-large.png`.
