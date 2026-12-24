# Saved versions

The ROMs of each OWL 85 version, ready to run in OQ85.exe. [docs/VERSIONS.md](../../docs/VERSIONS.md) says what each version
brought and how to play one.

Each folder holds a `sysrom.bin` and a `board_rom.bin` that belong together. `ten85/` holds the game's carts.

| Folder or file | Built from commit |
|---|---|
| `owl-0.1/` | [22aa3f0](https://github.com/masonostie-oss/oq-85/tree/22aa3f056975cb90a2179fd0805c86f06a942716) |
| `owl-1.0-early/` | [6b32c66](https://github.com/masonostie-oss/oq-85/tree/6b32c66c7847cc8e5adf133958cf1a61cdafe1be) |
| `owl-1.0/` | [857d743](https://github.com/masonostie-oss/oq-85/tree/857d743407d0434df6b7ff3dd180b473df554936) |
| `owl-1.1/` | [863575c](https://github.com/masonostie-oss/oq-85/tree/863575cf2f9779082910dab294091538c936239f) |
| `owl-1.2/` | [defca05](https://github.com/masonostie-oss/oq-85/tree/defca0599869d348ae90f7befab39a222ce6bfe8) |
| `owl-1.3/` | [fdb94b5](https://github.com/masonostie-oss/oq-85/tree/fdb94b516a85cd2bbf692daa410eb95d01541480) |
| `owl-1.4/` | [512b879](https://github.com/masonostie-oss/oq-85/tree/512b87966b8ba56631668a195abf0d7ae052b84f) |
| `owl-1.4-sysrom-0.9/` | [69ddc34](https://github.com/masonostie-oss/oq-85/tree/69ddc34ec4fd71045e4d7b416634706dd0735fb6) |
| `ten85/ten85-1.0.owp` | [857d743](https://github.com/masonostie-oss/oq-85/tree/857d743407d0434df6b7ff3dd180b473df554936) |
| `ten85/ten85-1.1-early.owp` | [eb4cac7](https://github.com/masonostie-oss/oq-85/tree/eb4cac7a0a41f7930afb20bdadd72de479d16942) |
| `ten85/ten85-1.1.owp` | [364ea0b](https://github.com/masonostie-oss/oq-85/tree/364ea0be1a1cbdc3a268e3e47602e196b0344e97) |

They were built on 2026-12-24 with `tools/build_owl.py` from each commit, then started in the emulator to check that they
reach OWL or the game's title. `SHA256SUMS` lets you check the files: `sha256sum -c SHA256SUMS` in this folder.
