**Device data has its own light in the menubar.** A report triage hands to the fixer for device data showed it only as
a yellow triage light, and its cost as "Device data" in a tooltip with no light to match. The strip now has an
`iphone` light between triage and approval: yellow while the issue is labeled `needs-device` (blinking while the
fixer pulls the data), green once its "📱 Device data" comment is in, red when the device wasn't reached and triage
still has questions, and skipped when triage planned without it. A report triage never asked for device data leaves
that slot empty, as a PR leaves its triage and approval slots, so the columns still line up. The menu is 23 points
wider for the new column.
