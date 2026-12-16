**`bugflow update` tries its fetch again, and says when the fetch is what failed.** A fetch of origin's main that
something else (a worktree of the checkout being made, another fetch) raced failed with "incorrect old value provided",
and `update` then said the checkout couldn't fast-forward because of "commits of its own?", which it didn't have. The
fetch is now apart from the fast-forward and tried up to three times, and one that keeps failing says so.
