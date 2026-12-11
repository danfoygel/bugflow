**A fix just closed shows in the menubar as checking, not hidden, and the devices answer in half a second.** A fixed
issue stays listed until every device has its merge commit, but one the devices' last answer wasn't asked about (closed
since, or every fix at startup) was left out of the list until the next answer, with only a "Checking which devices
have N fixes…" line to say so. That answer took over half a minute: `apps status --contains` ran a
`git merge-base --is-ancestor` for every listed fix of every repo against every device, over 300 fixes. It now runs one
`git rev-list` per build and looks each fix up in it, the same answer in about half a second. While a fix isn't
known yet, it's listed with gray lights and "Merged · checking which devices have it", and the hourglass line is gone.
The menubar's first refresh asks the devices after the status, so at startup their answer covers every listed fix
rather than none.
