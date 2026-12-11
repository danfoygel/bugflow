**Menubar: a device not reached stays red until the report is approved.** When the fixer couldn't reach a device
("📱 Device data not reached") and triage then planned without the data (recommend-fix or recommend-close), the device
light showed as skipped, a grey dash, though you could still wake the device and add `needs-device` again. It now waits
on you ("wake the device and add needs-device again, or go on without it") until the report is approved or closed, but
not while triage reads it again. The item's caption stays triage's verdict.
