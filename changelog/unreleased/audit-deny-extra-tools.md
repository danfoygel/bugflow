**The audit denies the other tools its session is offered by name.** A first real run offered Claude `ToolSearch`,
`ListAgents`, `TaskStop`, `DesignSync` and `ReportFindings` beside Read, Glob, Grep, Write and Edit. It used none of
them, and the permission mode should refuse them, but they're now on the deny list too, so that doesn't rest on the
mode alone (`ToolSearch` could load still more).
