**A public repo can opt in to the audit.** `allow-public: true` in the caller audits a public (or internal) code repo,
for code whose weaknesses are public anyway, such as one that publishes its own security review; without it the audit
still refuses any repo that isn't private. Anyone can comment on a public issue, so there Claude reads only the issues
the audit opened and only the owner's comments on them. It's told the issues are public, to keep to `bugflow.md`'s
`## Privacy` and to describe a weakness only as far as fixing it needs. The run keeps no session record, shows refused
tool calls without their input, and a last job deletes the findings artifact once they're filed. A visibility that
can't be read still stops it, and a repo made public during a run gets nothing filed.
