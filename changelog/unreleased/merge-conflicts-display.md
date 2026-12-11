**A PR that conflicts with main says so in the menubar, whatever else it waits on.** An item's line under its strip
takes the first step waiting on the owner, so a fix PR rated high risk read "High risk: read why on the PR, then merge it
yourself" while it also conflicted with main, and only the merge step's tooltip said so. Now the line leads with
"Conflicts with main · " when its PR conflicts (unless the line is the merge step's own), and a high rating no longer
says "then merge it yourself" while it conflicts: once main is merged in, that push is reviewed and rated again.
