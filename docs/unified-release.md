# One OpenForma release

One-time setup: FormaRust is private. In OpenForma's repository Settings → Secrets
and variables → Actions, add `FORMA_COMPONENTS_READ_TOKEN`. Use a fine-grained token
restricted to Mapped-Assembly/FormaRust with Contents: Read-only (plus the automatic
Metadata permission). The organization may require token approval. Do not paste the
token into issues, source files or chat. The workflow fails clearly if it is absent.
The checkout does not persist this credential. Keep FormaRust private.

After merging the unified pipeline, bump `forma_core/_version.py` to an unused
version and publish the matching GitHub release, for example `openforma-v0.4.5`.
That is the only release operation required for workspace users.

The `OpenForma release` workflow:

1. Checks that the tag matches the package version and builds wheel/sdist.
2. Checks out exact reviewed FormaRust and OpenIndustries commits recorded in the workflow.
3. Builds the native bundle using that same OpenForma wheel, pinning its bundled
   adapter to the exact version and recording the wheel checksum.
4. Tests a fresh CLI install, automatic component acquisition, offline cache, MCP
   read/write scopes, native asset generation/publication, UI edits and persistence.
5. Uploads the archive and checksum manifest to this OpenForma release.
6. Publishes the tested Python distributions to PyPI only after bundle publication.

Users run `pip install --upgrade openforma` followed by
`forma start --workspace ./my-project`. The installed package version selects its
own OpenForma release's `workspace.json`; workspaces keep their existing component
pins. Linux/WSL2 x86_64 Python 3.12 with Ubuntu-24.04-compatible native libraries is
the initial supported bundle. No Rust compiler, Node/npm install, FormaRust tag,
separate OI release or source checkout is needed on the user's machine.

PR and manual workflow runs execute the same build/acceptance without publishing.
On release, failed validation/bundle upload blocks PyPI. Retrying the publish job
accepts identical existing assets but refuses to replace different bytes. Rerun
failed jobs to retain the original tested artifacts; rebuilding may produce a
different archive, in which case use a new version. Never move a published tag.
The existing `pypi` environment and trusted publisher workflow filename are retained.

The optional `@isayahc/forma-gui` npm package has its own workflow (manual or
`forma-gui-v*` release) and is not part of this install path.

OpenForma 0.4.4 predates this pipeline; publishing this change requires a new
version. Its old default FormaRust URL is not retroactively changed.
