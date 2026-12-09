**A moment without GitHub is asked again, not shown red on every repo.** When this Mac couldn't reach api.github.com
(a DNS lookup that timed out, say), gh said only "error connecting to api.github.com", which bugflow didn't count as
a blip: every repo in the menubar went red at once with "can't read GitHub", and a fixer check failed the same way. It's
now asked again after 2 and 5 seconds, like a timeout or a 502, and the message names the command (`gh api graphql:`)
without its flags.
