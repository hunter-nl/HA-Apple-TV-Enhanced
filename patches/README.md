# Downstream patches

Patches are applied in filename order to an unmodified stable Core integration,
relocated to `custom_components/apple_tv`. Use `git diff --no-index` or `git diff`
to create unified patches with `a/custom_components/...` and `b/custom_components/...` paths.

`0001-background-playback.patch` checks active playback after connection guards and
before the power check. `DeviceState.Playing` and `DeviceState.Paused` override
`PowerState.Off`. Stopped, seeking, idle and loading states keep upstream behavior. The remote platform
is unchanged: its on/off state represents the control connection, not HDMI power.

A conflict or an already-applied patch aborts synchronization before updating files.
If upstream fixes the issue, review the new behavior, revise/remove this patch and
its regression tests deliberately. The script requires at least one patch; change
that guard if this project no longer needs any behavioral changes.
