"""Filesystem loader for PLC-FAT-Gym scenario directories.

A scenario directory has the shape::

    <scenarios_dir>/<scenario_id>/
        scenario.yaml                 # required -> ScenarioSpec
        tests.yaml                    # required -> ScenarioTestSuite
        reference.st                  # optional reference implementation source
        defective_examples/
            manifest.yaml             # optional -> DefectsManifest
            *.st                      # one source per manifest entry

``scenario_sha256`` is a deterministic digest over the canonical text of every
file that contributes to a bundle (line endings normalised to ``\\n``, optional
parts included only when present, defect sources ordered by defect id).
"""

from __future__ import annotations

import hashlib
import re
from importlib import resources
from pathlib import Path
from typing import Any

from .schema import (
    DefectsManifest,
    ScenarioBundle,
    ScenarioSummary,
    ScenarioTestSuite,
)
from .validator import ScenarioValidationError, ScenarioValidator, safe_load_yaml_no_duplicates

_SCENARIO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
MAX_SCENARIO_FILE_BYTES = 1024 * 1024


def _default_scenarios_dir() -> Path:
    """Locate the default scenarios directory.

    Source checkouts use ``<project_root>/scenarios`` (or a ``scenarios``
    directory found from the current working directory).  An installed wheel
    has no project checkout next to it, so the packaged copy under
    ``plc_fat_gym/_data/scenarios`` is used as the fallback.
    """

    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").is_file() and (parent / "scenarios").is_dir():
            return parent / "scenarios"
    cwd = Path.cwd()
    for parent in (cwd, *cwd.parents):
        candidate = parent / "scenarios"
        if candidate.is_dir() and (
            (parent / "pyproject.toml").is_file() or parent == cwd
        ):
            return candidate
    packaged = _package_data_dir("scenarios")
    if packaged is not None:
        return packaged
    return cwd / "scenarios"


def _package_data_dir(name: str) -> Path | None:
    """Return the packaged ``plc_fat_gym/_data/<name>`` directory when present."""

    try:
        candidate = resources.files("plc_fat_gym").joinpath("_data", name)
        if not candidate.is_dir():
            return None
    except (ImportError, ModuleNotFoundError, FileNotFoundError, AttributeError, TypeError):
        return None

    if isinstance(candidate, Path):
        return candidate

    # Non-filesystem Traversables (for example a zipimport wheel): materialize
    # a private copy for the lifetime of the process.
    try:
        import atexit
        import shutil
        import tempfile

        with resources.as_file(candidate) as extracted:
            target = Path(tempfile.mkdtemp(prefix="plc-fat-gym-")) / name
            shutil.copytree(extracted, target)
        atexit.register(shutil.rmtree, target.parent, ignore_errors=True)
        return target
    except (OSError, ValueError, TypeError):
        return None


def _with_label(label: str, exc: ScenarioValidationError) -> ScenarioValidationError:
    raw_errors = exc.errors or [str(exc)]
    errors = [f"{label}: {item}" for item in raw_errors]
    return ScenarioValidationError(f"{label}: {exc}", errors)


def _read_text(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError as exc:
        message = f"failed to read {path}: {exc}"
        raise ScenarioValidationError(message, [message]) from exc
    if size > MAX_SCENARIO_FILE_BYTES:
        message = f"file exceeds the {MAX_SCENARIO_FILE_BYTES}-byte limit ({size} bytes): {path}"
        raise ScenarioValidationError(message, [message])
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        message = f"failed to decode {path} as UTF-8: {exc}"
        raise ScenarioValidationError(message, [message]) from exc
    except OSError as exc:
        message = f"failed to read {path}: {exc}"
        raise ScenarioValidationError(message, [message]) from exc


def _parse_yaml(text: str, label: str) -> Any:
    try:
        return safe_load_yaml_no_duplicates(text)
    except ScenarioValidationError as exc:
        raise _with_label(label, exc) from exc


def _hash_part(digest: "hashlib._Hash", label: str, text: str) -> None:
    data = text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
    label_bytes = label.encode("utf-8")
    digest.update(len(label_bytes).to_bytes(4, "big"))
    digest.update(label_bytes)
    digest.update(len(data).to_bytes(8, "big"))
    digest.update(data)


def _compute_scenario_sha256(
    *,
    scenario_text: str,
    tests_text: str,
    reference_source: str | None,
    manifest_text: str | None,
    defects_manifest: DefectsManifest | None,
    defective_sources: dict[str, str],
) -> str:
    digest = hashlib.sha256()
    _hash_part(digest, "scenario.yaml", scenario_text)
    _hash_part(digest, "tests.yaml", tests_text)
    if reference_source is not None:
        _hash_part(digest, "reference.st", reference_source)
    if manifest_text is not None:
        _hash_part(digest, "defective_examples/manifest.yaml", manifest_text)
    if defects_manifest is not None:
        for defect in sorted(defects_manifest.defects, key=lambda item: item.id):
            _hash_part(
                digest,
                f"defective_examples/{defect.id}:{defect.file}",
                defective_sources.get(defect.id, ""),
            )
    return digest.hexdigest()


class ScenarioLoader:
    """Load and summarize scenario directories from ``scenarios_dir``."""

    def __init__(self, scenarios_dir: Path | str | None = None) -> None:
        if scenarios_dir is None:
            self.scenarios_dir: Path = _default_scenarios_dir()
        else:
            self.scenarios_dir = Path(scenarios_dir).expanduser()

    # ------------------------------------------------------------------ public

    def list_scenarios(self) -> list[ScenarioSummary]:
        """Return summaries of every valid scenario directory, sorted by id.

        Missing ``scenarios_dir``, plain files, hidden / dunder directories and
        directories without a ``scenario.yaml`` are ignored. A directory that
        does contain ``scenario.yaml`` is a scenario and is loaded (and thus
        validated) eagerly.
        """

        root = self.scenarios_dir
        if not root.is_dir():
            return []
        summaries: list[ScenarioSummary] = []
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            if entry.name.startswith(".") or entry.name.startswith("_"):
                continue
            if not (entry / "scenario.yaml").is_file():
                continue
            bundle = self._load_bundle_from_dir(entry)
            spec = bundle.spec
            defect_count = (
                len(bundle.defects_manifest.defects) if bundle.defects_manifest is not None else 0
            )
            summaries.append(
                ScenarioSummary(
                    id=spec.id,
                    name=spec.name,
                    name_en=spec.name_en,
                    category=spec.category,
                    difficulty=spec.difficulty,
                    scan_interval_ms=spec.environment.scan_interval_ms,
                    duration_ms=spec.environment.duration_ms,
                    test_case_count=len(bundle.tests.test_cases),
                    defect_sample_count=defect_count,
                    scenario_sha256=bundle.scenario_sha256,
                )
            )
        summaries.sort(key=lambda summary: summary.id)
        return summaries

    def load_scenario(self, scenario_id: str) -> ScenarioBundle:
        """Load the named scenario directory into a validated :class:`ScenarioBundle`."""

        directory = self._resolve_scenario_dir(scenario_id)
        return self._load_bundle_from_dir(directory)

    # ---------------------------------------------------------------- internal

    def _resolve_scenario_dir(self, scenario_id: str) -> Path:
        if not isinstance(scenario_id, str) or not _SCENARIO_ID_RE.fullmatch(scenario_id):
            message = (
                f"invalid scenario_id {scenario_id!r}: must match "
                f"{_SCENARIO_ID_RE.pattern!r} and must not contain path traversal"
            )
            raise ScenarioValidationError(message, [message])

        root = self.scenarios_dir
        root_resolved = root.resolve()
        if not root_resolved.is_dir():
            message = f"scenarios directory not found: {root}"
            raise ScenarioValidationError(message, [message])

        candidate = (root / scenario_id).resolve()
        try:
            candidate.relative_to(root_resolved)
        except ValueError as exc:
            message = f"invalid scenario_id {scenario_id!r}: resolves outside scenarios directory"
            raise ScenarioValidationError(message, [message]) from exc
        if candidate == root_resolved or candidate.parent != root_resolved:
            message = f"invalid scenario_id {scenario_id!r}: must name a direct child directory"
            raise ScenarioValidationError(message, [message])
        if not candidate.is_dir():
            message = f"scenario {scenario_id!r} not found under {root}"
            raise ScenarioValidationError(message, [message])
        return root / scenario_id

    def _load_bundle_from_dir(self, scenario_dir: Path) -> ScenarioBundle:
        root_resolved = self.scenarios_dir.resolve()
        scenario_resolved = scenario_dir.resolve()
        if scenario_resolved == root_resolved or scenario_resolved.parent != root_resolved:
            message = f"scenario directory resolves outside scenarios directory: {scenario_dir}"
            raise ScenarioValidationError(message, [message])
        scenario_path = scenario_dir / "scenario.yaml"
        tests_path = scenario_dir / "tests.yaml"
        missing = [path for path in (scenario_path, tests_path) if not path.is_file()]
        if missing:
            errors = [
                f"missing required file {path.name} in {scenario_dir}" for path in missing
            ]
            raise ScenarioValidationError(
                "invalid scenario directory: " + "; ".join(errors), errors
            )
        self._contained_file(scenario_path, scenario_dir, "scenario.yaml")
        self._contained_file(tests_path, scenario_dir, "tests.yaml")

        scenario_text = _read_text(scenario_path)
        scenario_data = _parse_yaml(scenario_text, "scenario.yaml")
        try:
            spec = ScenarioValidator.validate_scenario(scenario_data)
        except ScenarioValidationError as exc:
            raise _with_label("scenario.yaml", exc) from exc

        tests_text = _read_text(tests_path)
        tests_data = _parse_yaml(tests_text, "tests.yaml")
        try:
            tests: ScenarioTestSuite = ScenarioValidator.validate_tests(tests_data, spec)
        except ScenarioValidationError as exc:
            raise _with_label("tests.yaml", exc) from exc

        reference_path = scenario_dir / "reference.st"
        reference_source = None
        if reference_path.is_file():
            self._contained_file(reference_path, scenario_dir, "reference.st")
            reference_source = _read_text(reference_path)

        manifest_path = scenario_dir / "defective_examples" / "manifest.yaml"
        manifest_text: str | None = None
        defects_manifest: DefectsManifest | None = None
        defective_sources: dict[str, str] = {}
        if manifest_path.is_file():
            self._contained_file(
                manifest_path, scenario_dir, "defective_examples/manifest.yaml"
            )
            manifest_text = _read_text(manifest_path)
            manifest_data = _parse_yaml(manifest_text, "defective_examples/manifest.yaml")
            try:
                defects_manifest = ScenarioValidator.validate_defects_manifest(manifest_data)
            except ScenarioValidationError as exc:
                raise _with_label("defective_examples/manifest.yaml", exc) from exc

            defects_dir = manifest_path.parent
            base_resolved = defects_dir.resolve()
            for defect in defects_manifest.defects:
                source_path = defects_dir / defect.file
                resolved = source_path.resolve()
                if resolved == base_resolved or not resolved.is_relative_to(base_resolved):
                    errors = [
                        f"defect {defect.id!r}: file escapes defective_examples directory: "
                        f"{defect.file!r}"
                    ]
                    raise ScenarioValidationError(
                        "invalid defect sample path: " + "; ".join(errors), errors
                    )
                if not source_path.is_file():
                    errors = [
                        f"defect {defect.id!r}: missing source file "
                        f"defective_examples/{defect.file}"
                    ]
                    raise ScenarioValidationError(
                        "missing defective sample: " + "; ".join(errors), errors
                    )
                defective_sources[defect.id] = _read_text(source_path)

        scenario_sha256 = _compute_scenario_sha256(
            scenario_text=scenario_text,
            tests_text=tests_text,
            reference_source=reference_source,
            manifest_text=manifest_text,
            defects_manifest=defects_manifest,
            defective_sources=defective_sources,
        )

        return ScenarioBundle(
            spec=spec,
            tests=tests,
            scenario_dir=str(scenario_dir),
            scenario_sha256=scenario_sha256,
            reference_source=reference_source,
            defects_manifest=defects_manifest,
            defective_sources=defective_sources,
        )

    @staticmethod
    def _contained_file(path: Path, base: Path, label: str) -> Path:
        base_resolved = base.resolve()
        resolved = path.resolve()
        if resolved == base_resolved or not resolved.is_relative_to(base_resolved):
            errors = [f"{label} resolves outside scenario directory: {path}"]
            raise ScenarioValidationError(
                "invalid scenario file path: " + "; ".join(errors), errors
            )
        return path


__all__ = ["ScenarioLoader"]
