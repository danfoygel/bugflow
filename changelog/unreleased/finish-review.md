**A dropped connection no longer strands a reviewed fix.** When GitHub couldn't be reached just after a local review was
posted, its risk rating was lost: the PR stayed on "Claude rates its risk" for good, and never merged or asked for your
👍. Now bugflow tries again, checking first that the comment isn't already there, and if GitHub still can't be reached it
keeps the rating and posts it at a later check, without running Claude again.
