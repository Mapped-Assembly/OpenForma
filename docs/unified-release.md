# One OpenForma release

FormaRust and OpenIndustries are public; component checkout needs no additional
Actions secret. The workflow uses GitHub’s standard repository token.

After merging the unified pipeline, bump `forma_core/_version.py` to an unused
version and publish the matching GitHub release, for example `openforma-v0.4.8`.
That is the only release operation required for workspace users.

The `OpenForma release` workflow:

1. Checks that the tag matches the package version and builds wheel/sdist.
2. Checks out exact reviewed FormaRust and OpenIndustries commits recorded in the workflow.
3. Builds the native bundle using that same OpenForma wheel, pinning its bundled
   adapter to the exact version and recording the wheel checksum.
4. Tests a fresh CLI install, automatic component acquisition, offline cache, MCP
   read/write scopes, native asset generation/publication, UI edits and persistence.
5. Uploads both Linux and Windows archives and checksum manifests to this OpenForma release.
6. Publishes the tested Python distributions to PyPI only after both bundles are public.

Users run `pip install --upgrade openforma` followed by
`forma start --workspace ./my-project`. The installed package version selects its
own OpenForma release's `workspace.json`; workspaces keep their existing component
pins. Bundles support Linux/WSL2 x86_64 with Ubuntu-24.04-compatible native libraries
and Windows x86_64, using Python 3.12. No Rust compiler, Node/npm install, FormaRust tag,
separate OI release or source checkout is needed on the user's machine.

PR and manual workflow runs execute the same build/acceptance without publishing.
On release, failed validation/bundle upload blocks PyPI. Retrying the publish job
accepts identical existing assets but refuses to replace different bytes. Rerun
failed jobs to retain the original tested artifacts; rebuilding may produce a
different archive, in which case use a new version. Never move a published tag.
The existing `pypi` environment and trusted publisher workflow filename are retained.

## Coordinated candidate after 0.4.8

The workflow pins FormaRust `21d7ed434ad6e07d31646656559b6afc5e95d0e3` and
OpenIndustries `6dd4e5b30694f5c8ca89d59c6e7e2ccce4113764`. Use MuJoCo 4.1.0
for the Python build dependency, Windows import library and browser bindings.
The release wheel must be identical in both archives. Allocate a new release
version before publishing; the existing 0.4.8 artifacts are immutable.

This service does not advertise `set_items`. Individual scene edits are
supported, but logical membership writes are not.
The bundled WASM runtime also rejects grouped 0.4.0 snapshots containing `items`.
Preserve the original grouped backup and use a compatible runtime to reopen it.
The separate OpenIndustries logical-item CI pin is not evidence of group
editing in this distribution.

To upgrade deliberately, install the desired published OpenForma version, then
run `forma start --workspace NEW_PATH` with a new workspace directory. Verify
the selected distribution before importing your project. Updating the CLI
alone does not change an existing workspace's checksum pin.

On Windows hosts with long paths disabled, `WinError 206` during wheel
installation can indicate that a dependency exceeded the path limit inside
the checksum-keyed cache. Set `FORMA_COMPONENT_CACHE` to a short, private
directory before installation and keep it set for offline starts. The
installed-distribution test creates its own cache under the temporary
directory, so use short private `TEMP` and `TMP` paths for that test.

## Historical coordinated 0.4.8 release

The 0.4.8 workspace retains FormaRust
`712536433b0045e5f837f501deaa314634ec2d73` and pins the final OpenIndustries
0.3.0 source revision in the workflow at that tag.
The immutable pin includes OpenIndustries #178's installed editor acceptance.
The bundle includes the embodied-agent runner and assets, but startup remains
passive and does not invoke a model. Native MuJoCo remains the execution runtime;
the dashboard consumes state rather than implementing another runtime.

For this coordinated release, validate and promote both candidates to `main`,
publish `npm-v0.3.0` through OpenIndustries' existing npm workflow, verify its
registry availability, then publish `openforma-v0.4.8`. Inspect the native/WASM
revisions and wheel identity in each platform archive's `manifest.json`.
After publication, run `Public installed workspace smoke` with version `0.4.8`
on Linux and Windows using only public PyPI and GitHub Release assets.

The optional `@isayahc/forma-gui` npm package has its own workflow (manual or
`forma-gui-v*` release) and is not part of this install path.

OpenForma 0.4.4 predates this pipeline; publishing this change requires a new
version. Its old default FormaRust URL is not retroactively changed.
