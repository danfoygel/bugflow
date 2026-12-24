**The risk check rates a PR high only for a real risk.** It asked how bad a mistake in the change could be, so nearly
anything near stored data or a control came out high, even when its reasons said "I read the logic and it looks right".
High now takes a specific problem that would do serious harm, seen in the code or resting on one named thing it couldn't
check, or a change you should decide on even when the code is right: loosening a control, deleting data for good,
sending private data somewhere new. A `## Risk` section in `bugflow.md` now says where to read closely, and only what it
calls "always high" waits for you regardless. More of the fixer's PRs will merge by themselves. **To do in each repo:**
reread `bugflow.md`'s `## Risk`, since notes written before this no longer hold a fix back by themselves, and write
"always high" on whatever should still wait for you even when it looks right. Then run `bugflow update` on the Mac.
