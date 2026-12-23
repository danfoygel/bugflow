**The fixer's launchd job no longer runs as a background process.** It runs at a lower priority (`Nice 10`) instead,
as the app updates' job does, so the sessions and checks it starts aren't slowed to a crawl. The job reloads on the
next `bugflow update`.
