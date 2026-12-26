**The audit is weekly by default.** `templates/audit.yml`, which `bugflow-setup` copies, now runs it on Mondays rather
than each night, still only when main has moved. A repo that already has the audit keeps its own `cron`: change it to
`17 9 * * 1` to go weekly. `bugflow-setup` says how often it runs when it asks about the audit, and when it recommends
none for a public repo it gives that repo's reason, rather than "bugflow recommends the audit for private code repos".
