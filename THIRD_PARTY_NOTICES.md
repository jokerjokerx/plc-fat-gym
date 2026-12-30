# Third-Party Dependency Notes (informational; not part of the MIT license grant)

PLC-FAT-Gym's own source code, scenario corpus, and documentation are licensed
under the MIT License ([LICENSE](LICENSE)). The project depends on or invokes the following
separately distributed third-party components:

- IronPLC v0.241.0 (https://github.com/ironplc/ironplc): MIT License. Downloaded
  or installed as an external compiler/VM toolchain and not vendored in this
  repository. Copyright belongs to the IronPLC authors and contributors.
- Model Context Protocol Python SDK (`mcp`): MIT License.
- Pydantic: MIT License.
- PyYAML: MIT License.
- jsonschema: MIT License.
- Typer: MIT License.
- Rich: MIT License.
- Jinja2: BSD 3-Clause License.
- Build and development tools declared in `pyproject.toml`: Hatchling (MIT),
  pytest (MIT), pytest-asyncio (Apache-2.0), pytest-cov (MIT), and Hypothesis
  (MPL-2.0). These tools are not part of the runtime acceptance core.

The V0.1.0 repository contains no GPL-licensed source code and no source code
under a non-OSI-approved license. OpenPLC (GPL-3.0/commercial), Botrail
(source-available), and the unlicensed IEC 61131-3 ST/SCL Mutation Generator
repository are not vendored, linked, or distributed with this project. Future
backends or optional components that use other licenses must preserve process
or distribution boundaries, ship their own license notices, and be reviewed
before inclusion. Exact dependency versions are recorded in `uv.lock` and the
installed package metadata. This note is informational and is not legal advice.
