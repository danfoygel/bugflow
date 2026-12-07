**Your own merged PRs stay in an app's list until its devices have them.** The menubar kept a merged change listed
only when it was a fix (as its bug report), or in bugflow's own repo: in an app whose updates are on, a PR of your own
left the list the moment it merged, though the devices didn't have it yet, so the device line said some needed an
update with nothing listed to say which change. Now every PR merged into such an app in the last 30 days (yours, a
bot's) stays listed with its device lights, as a fix does, until every device that isn't held has its merge commit.
The menu counts these as "merged", not "fixed". It's one more list in the menubar's one GitHub query per refresh, for
apps with updates on only.
