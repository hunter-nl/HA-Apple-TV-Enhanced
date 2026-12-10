# HA Apple TV Enhanced

A standalone downstream copy of Home Assistant's Apple TV integration, with a small
patch for music that is playing or paused while Apple TV reports standby power.

This is a custom integration using the original **`apple_tv` domain**. It replaces
the entire built-in integration while installed. It is not affiliated with Home
Assistant, Apple, or pyatv, and does not modify Home Assistant Core on disk.

## Current baseline and behavior

- Source: [Home Assistant Core 2026.12.1](https://github.com/home-assistant/core/tree/2026.12.1/homeassistant/components/apple_tv).
- Exact source commit: `75c9cebdc3bfc891520c653592443fd8d13ca88c`.
- Custom version: `2026.12.1.2` (Core tag plus downstream revision).
- Runtime baseline: Home Assistant **2026.12.1**, Python **3.14.2+**, pyatv **0.18.0**.
- `.python-version` follows upstream's development Python pin (3.14.10 at this baseline).
- Tests use actual Home Assistant and pyatv packages with mocked devices. No physical
  Apple TV, tvOS version, pairing, HACS installation, or live HA instance has been tested.

| Connection | pyatv playback | pyatv power | Media player state |
| --- | --- | --- | --- |
| Connected | Playing | Off, on, or unknown | Playing |
| Connected | Paused | Off, on, or unknown | Paused |
| Connected | Idle, loading, seeking, or stopped | Off | Off |
| Connected | Paused, seeking, or stopped | On | Paused |
| Connected | Idle or loading | On | Idle |
| Connecting, or unexpectedly disconnected while logically on | Cached playing | Any | Unknown |
| Intentionally disconnected | Cached playing | Any | Off |

Explicit `DeviceState.Playing` and `DeviceState.Paused` take priority over standby power. Connection
checks still run first. This cannot recover playback status that pyatv does not
provide, and metadata can still be stale until pyatv sends another update.

The remote entity is **unchanged**: upstream `remote.is_on` reports whether there is
a control connection. It does not independently report physical/HDMI power. This
project does not implement the broader remote/power redesign discussed in the
original issue. Media player and remote identifiers, config-flow versions, services,
discovery rules, and dependency minimums stay upstream-compatible. The manifest
allows `pyatv>=0.18.0` so Home Assistant can update its shared dependency; tests pin
the exact upstream version. Newer pyatv versions have not been tested here.

## Install locally

1. Back up your HA configuration. Confirm HA is at least the baseline version.
2. If `/config/custom_components/apple_tv` already exists, back it up and inspect it
   first. Keep only one custom integration for this domain.
3. Copy **the entire** `custom_components/apple_tv` directory from this project to
   `/config/custom_components/apple_tv`. Do not copy the repository root there.
4. Restart Home Assistant. Check the log warning identifying a custom `apple_tv`
   integration and check its version in integration diagnostics/system information.
5. Keep existing Apple TV config entries. Re-pairing and deleting entries should
   not be necessary because the original domain and unique IDs are preserved.
6. Play background music with standby power and verify the media player reports
   `playing`. Then pause/stop, wake/sleep, disconnect/reconnect, and check automations.

Entity IDs and credentials are expected to be retained; verify this with your backup
and installation. A newer HA release may change APIs: the exact baseline is tested,
not every newer release. HACS's minimum version is a lower bound, not a guarantee of
forward compatibility. Keep the downstream baseline aligned with HA updates.

## HACS installation after publication

Repository metadata is configured for `hunter-nl/HA-Apple-TV-Enhanced`.

Once you choose to publish the repository and a release, add its GitHub URL in
HACS → Custom repositories, category **Integration**, install and restart HA.
The repository has one integration folder and `hacs.json` with the baseline HA minimum.
No release zip is required; HACS can use the integration folder from the repository.
Do not submit an override of a built-in domain to the HACS default repository list.

Before a release, run `python -m scripts.validate --publication`, ensure the GitHub
release tag matches `manifest.json` exactly, and review the sync diff and test results.
Publication and release creation are manual decisions; there is no auto-publish workflow.
See [HACS integration requirements](https://www.hacs.xyz/docs/publish/integration/).

## Roll back

Remove/uninstall this custom integration's files, then restart HA. The built-in
`apple_tv` integration will load again. Do not delete the HA Apple TV config entries
or edit `.storage`; that would remove pairing/configuration rather than roll back
code. Restore your backed-up custom directory if you were replacing another override.
Safe/recovery modes may bypass custom integrations.

## Development in VS Code

Open the existing `HA-Apple-TV-Enhanced.code-workspace` file. With
[uv](https://docs.astral.sh/uv/) installed:

```sh
uv venv --python "$(cat .python-version)"
uv pip install --python .venv/bin/python -r requirements-test.txt
source .venv/bin/activate
python -m scripts.validate --publication
ruff check scripts tests
ruff format --check scripts tests
pytest -q
python -m scripts.sync_upstream --check
```

The last command needs GitHub network access and reproduces the pinned integration
from the exact stable tag. An existing upstream Git checkout can avoid downloads:

```sh
python -m scripts.sync_upstream --check --source /path/to/home-assistant-core
```

The source checkout must contain the pinned tag and its blobs. It is read through
`git show`, so working-tree edits there do not influence the generated integration.
The reproducibility check also detects moved tags via the pinned commit.

## Synchronize upstream

```sh
python -m scripts.sync_upstream                     # latest stable GitHub release
python -m scripts.sync_upstream --tag 2026.12.1      # explicit stable tag
uv pip install --python .venv/bin/python -r requirements-test.txt
python -m scripts.validate --publication
pytest -q
```

Use the newly generated `.python-version` when a future upstream changes Python.
The tool fetches only a stable `YYYY.M.P` tag, extracts the complete integration,
applies patches in filename order, resolves English translations, and generates
manifest/HACS/version/test requirements and `upstream-lock.json`. The lock records
source, patch and output hashes and the exact source commit. No timestamps enter the
output, so repeating the same build is deterministic.

Generated files are maintained by the sync tool. Edit behavioral changes in
`patches/`, metadata in `downstream.json`, and bump `downstream_revision` for a new
release on the same baseline. Do not edit generated files directly. The tool refuses
local edits or extra files in the managed integration directory. Move those changes
into a patch and restore the generated copy before rebuilding. Unrelated repository
files and the existing VS Code workspace are never managed by the sync tool.

Patch application happens in a temporary directory. Conflicts and unresolvable
translation references abort before updating the project. File write failures roll
back the old generated contents. Sync does not merge or publish updates. Review
source and dependency changes, validate, and test hardware before releasing.

English is generated from upstream `strings.json`, with shared/component references
expanded against the same source commit; both `strings.json` and `translations/en.json`
are written as resolved text. Any upstream translations are preserved, but additional
languages are not downloaded from translation services. English is the maintained fallback.

## GitHub workflows

- **Validate:** on push, pull request and manual runs; validates metadata, hashes,
  translations, Python/YAML, reproducibility, script/test linting, all tests, and the official hassfest action.
- **Sync stable upstream:** daily at **06:23 UTC**, or manually with an optional stable
  tag. Builds and tests the candidate before opening/updating a PR on the reserved
  `automation/upstream-stable` branch. It never merges or creates a release.

These workflows start only after you publish to GitHub and enable Actions. Enable
repository Settings → Actions → General → **Allow GitHub Actions to create and approve
pull requests**, and allow read/write workflow permissions. The sync job requests
`contents: write` and `pull-requests: write` only for its bot PR; regular CI has read-only
permissions. Python dependencies and action references are version/commit pinned. The official
hassfest action uses its current upstream validator container. Review changes from
upstream as code before merging.

Hassfest reports `[MANIFEST] Domain collides with built-in core integration` as an
expected warning because this project intentionally overrides `apple_tv`. Keep the
original domain to preserve existing config entries and entity identifiers. This
warning alone does not indicate a validation failure; investigate any separate errors
if the hassfest job fails.

GitHub's default bot token does not trigger a new PR CI run from its own commits;
therefore the sync workflow runs validation and tests **before** creating the PR.
Branch protection requiring separate PR checks may need a manually triggered run
or a separately configured GitHub App token. No personal token is required by default.
Scheduled workflows follow GitHub's default-branch rules and may be delayed or
suspended for inactive repositories; manual dispatch remains available. Do not use
the reserved bot branch for your own work. Patch conflicts fail the workflow and
require maintainer review; configure GitHub failure notifications if desired.

## License and attribution

Apache-2.0, matching Home Assistant Core. See `LICENSE`, `NOTICE`, and
`upstream-lock.json`. The separate patch documents the downstream source change;
upstream code owners are credited through provenance, not listed as owners of this fork.

References: [custom integration manifests](https://developers.home-assistant.io/docs/creating_integration_manifest/),
[integration translations](https://developers.home-assistant.io/docs/internationalization/core/),
[original report #157110](https://github.com/home-assistant/core/issues/157110).
