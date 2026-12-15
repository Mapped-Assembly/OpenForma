# OpenForma 0.4.8

```sh
python -m pip install --no-cache-dir openforma==0.4.8
forma start --workspace ./my-project
```

Use Python 3.12 on Linux/WSL2 x86_64 or Windows x86_64. A fresh installation
automatically acquires its versioned native workspace bundle and dashboard;
no sibling repositories, Rust build, Node installation or local development
packages are required.

## Changes since 0.4.7

- Bundle the embodied-agent runner, provider integration and SO-101 assets with
  the installed workspace while keeping startup passive.
- Use FormaRust's stable dashboard discovery and shared installed connection
  identity.
- Include OpenIndustries 0.3.0: unified responsive toolbar, simpler export menu,
  sidebar-free editing, POV keyboard controls, FPS overlay, session history and
  physical-fault reporting. The SO-101 launcher is opt-in.
- Validate the installed workspace using current plan editing and explicit
  asset-version/runtime status rather than removed inspector controls.

The release pipeline builds both native platforms from the same 0.4.8 wheel,
preserves FormaRust `712536433b0045e5f837f501deaa314634ec2d73`, and records the
final immutable OI pin `c4933c321389fef23aa517520e72f164433417a5`
in `.github/workflows/publish-packages.yml`.
Both bundles and their checksum manifests must be public before PyPI publishing.
Existing workspaces retain their component pins.

## Scope

FormaRust owns committed scene state. OpenForma owns CAD and machine execution,
including native MuJoCo. OI consumes and displays runtime state. Declarative
authoring, physical guards, asset-version isolation and corruption rejection
remain in force. This release does not claim general-purpose machine execution,
hardware safety certification or physical correctness from viewer animation.

See [the release procedure](unified-release.md) for candidate validation,
artifact inspection and public clean-install checks.
