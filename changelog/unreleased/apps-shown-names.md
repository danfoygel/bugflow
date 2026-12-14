**`bugflow apps` and the menubar's App installs say the name each device shows the app under.** With `bugflow apps
name`, one app can show a different name on each device, and the status said only "Wife360". Each device's line in
`bugflow apps` (and `--json`'s `shown`, `display_name` and `pending_name`, and its row in App installs) now says
`shown as "Spudge360"` when it shows a name other than the app's own, going by the newer of what `devicectl` last
reported (the updates' look now keeps each app's name) and the last install from here (`installed-name-<device>`),
so a copy that didn't go on shows. When the next install will change it (a name set or cleared since, or a refused
copy), it adds `"Dad360" from its next install`.
