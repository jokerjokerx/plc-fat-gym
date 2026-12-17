"""Validation and JSON Schema export for PLC-FAT-Gym scenario files.

Validation is layered:

1. JSON Schema (``Draft202012Validator``) against the schemas generated from
   the Pydantic models in :mod:`plc_fat_gym.scenarios.schema`;
2. Pydantic v2 model validation (``extra="forbid"`` everywhere);
3. Scenario-specific semantic checks (known IO names, monotonic scan indices,
   requirement references, safe defect file names).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

import yaml
from yaml.composer import ComposerError
from yaml.events import AliasEvent
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from .schema import (
    DefectsManifest,
    ScenarioSpec,
    ScenarioTestSuite,
)

DRAFT_2020_12_URI = "https://json-schema.org/draft/2020-12/schema"
MAX_YAML_TEXT_BYTES = 1024 * 1024
MAX_YAML_ALIASES = 100
SCHEMA_FILENAMES: tuple[str, ...] = (
    "scenario.schema.json",
    "tests.schema.json",
    "defects_manifest.schema.json",
)

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


class ScenarioValidationError(ValueError):
    """Raised when a scenario YAML document fails structural or semantic validation."""

    def __init__(
        self,
        message: str | Iterable[str] | None = None,
        errors: Iterable[str] | None = None,
    ) -> None:
        if message is not None and not isinstance(message, str):
            if errors is None:
                errors = message
            message = None
        collected = [str(item) for item in (errors or [])]
        if message is None:
            text = "; ".join(collected) if collected else "scenario validation failed"
        else:
            text = message
            if not collected:
                collected = [text]
        self.errors: list[str] = collected
        super().__init__(text)


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """``yaml.SafeLoader`` subclass that rejects duplicate mapping keys."""

    def __init__(self, stream: Any) -> None:
        super().__init__(stream)
        self._alias_count = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(AliasEvent):
            self._alias_count += 1
            if self._alias_count > MAX_YAML_ALIASES:
                event = self.peek_event()
                raise ComposerError(
                    "while composing a YAML document",
                    None,
                    f"too many YAML aliases (limit {MAX_YAML_ALIASES})",
                    event.start_mark,
                )
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                None,
                None,
                f"expected a mapping node, but found {node.id}",
                node.start_mark,
            )
        self.flatten_mapping(node)
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unacceptable key ({key!r})",
                    key_node.start_mark,
                ) from exc
            if key in mapping:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def safe_load_yaml_no_duplicates(text: str) -> Any:
    """Parse YAML with a safe loader that rejects duplicate mapping keys.

    Any YAML syntax error or duplicate key is surfaced as
    :class:`ScenarioValidationError` so callers only need one exception type.
    """

    if not isinstance(text, str):
        raise ScenarioValidationError(
            f"YAML text must be a str, got {type(text).__name__}",
            [f"yaml: expected a string document, got {type(text).__name__}"],
        )
    if len(text.encode("utf-8")) > MAX_YAML_TEXT_BYTES:
        message = f"YAML document exceeds the {MAX_YAML_TEXT_BYTES}-byte limit"
        raise ScenarioValidationError(message, [message])
    try:
        return yaml.load(text, Loader=_UniqueKeySafeLoader)  # noqa: S506 - SafeLoader subclass
    except ScenarioValidationError:
        raise
    except yaml.YAMLError as exc:
        problem_mark = getattr(exc, "problem_mark", None)
        location = ""
        if problem_mark is not None:
            location = f" (line {problem_mark.line + 1}, column {problem_mark.column + 1})"
        message = f"invalid YAML{location}: {exc}"
        raise ScenarioValidationError(message, [message]) from exc


@lru_cache(maxsize=1)
def _schema_bundle() -> dict[str, dict[str, Any]]:
    models: dict[str, type[BaseModel]] = {
        "scenario.schema.json": ScenarioSpec,
        "tests.schema.json": ScenarioTestSuite,
        "defects_manifest.schema.json": DefectsManifest,
    }
    bundle: dict[str, dict[str, Any]] = {}
    for filename, model in models.items():
        raw = dict(model.model_json_schema())
        raw.pop("$schema", None)
        schema: dict[str, Any] = {"$schema": DRAFT_2020_12_URI, **raw}
        Draft202012Validator.check_schema(schema)
        bundle[filename] = schema
    return bundle


@lru_cache(maxsize=None)
def _json_validator(schema_filename: str) -> Draft202012Validator:
    return Draft202012Validator(_schema_bundle()[schema_filename])


def _format_path(path: Iterable[Any]) -> str:
    rendered = ""
    for part in path:
        if isinstance(part, int):
            rendered += f"[{part}]"
        elif rendered:
            rendered += f".{part}"
        else:
            rendered = str(part)
    return rendered or "$"


def _json_schema_errors(schema_filename: str, data: Any) -> list[str]:
    if not isinstance(data, Mapping):
        return [f"$: expected an object/mapping, got {type(data).__name__}"]
    validator = _json_validator(schema_filename)
    raw_errors = sorted(
        validator.iter_errors(data),
        key=lambda err: ([str(part) for part in err.absolute_path], err.message),
    )
    messages: list[str] = []
    for error in raw_errors:
        path = _format_path(error.absolute_path)
        messages.append(f"{path}: {error.message}")
    return messages


def _pydantic_errors(exc: ValidationError, *, include_input: bool = False) -> list[str]:
    messages: list[str] = []
    for error in exc.errors(include_url=False, include_input=include_input):
        path = _format_path(error.get("loc", ()))
        messages.append(f"{path}: {error.get('msg', 'validation error')}")
    return messages


def _as_plain_mapping(data: Any) -> Any:
    if isinstance(data, BaseModel):
        return data.model_dump()
    return data


def _safe_filename_errors(filename: str) -> list[str]:
    """Return reasons ``filename`` is not a safe single relative file name."""

    errors: list[str] = []
    if not filename:
        return ["file name must not be empty"]
    if "\x00" in filename:
        errors.append("file name must not contain NUL bytes")
    if ".." in filename:
        errors.append("file name must not contain '..'")
    if "/" in filename or "\\" in filename:
        errors.append("file name must not contain path separators ('/' or '\\')")
    windows_path = PureWindowsPath(filename)
    posix_path = PurePosixPath(filename)
    if (
        windows_path.is_absolute()
        or posix_path.is_absolute()
        or bool(windows_path.drive)
        or re.match(r"^[A-Za-z]:", filename)
    ):
        errors.append("file name must be relative, not an absolute or drive-qualified path")
    if filename in {".", ".."}:
        errors.append("file name must refer to a file, not a directory entry")
    stem = filename.split(".", 1)[0].strip().upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        errors.append(f"file name uses reserved Windows device name {stem!r}")
    return errors


def is_safe_filename(filename: str) -> bool:
    """True when ``filename`` is a safe single relative file name."""

    return isinstance(filename, str) and not _safe_filename_errors(filename)


class ScenarioValidator:
    """Validates scenario, test-suite and defect-manifest data structures."""

    SCHEMA_FILENAMES = SCHEMA_FILENAMES

    # ------------------------------------------------------------------ schemas

    @classmethod
    def build_json_schemas(cls) -> dict[str, dict[str, Any]]:
        """Return ``{filename: schema}`` for the three exported JSON Schema files."""

        return copy.deepcopy(_schema_bundle())

    @classmethod
    def export_json_schemas(cls, schemas_dir: Path) -> list[Path]:
        """Write the three JSON Schema files into ``schemas_dir``."""

        directory = Path(schemas_dir)
        directory.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for filename, schema in cls.build_json_schemas().items():
            target = directory / filename
            target.write_text(
                _dump_json(schema),
                encoding="utf-8",
                newline="\n",
            )
            written.append(target)
        return written

    # --------------------------------------------------------------- validators

    @classmethod
    def validate_scenario(cls, data: Any) -> ScenarioSpec:
        """Validate ``scenario.yaml`` content and return a :class:`ScenarioSpec`."""

        if isinstance(data, ScenarioSpec):
            return data
        payload = _as_plain_mapping(data)
        errors = cls._schema_errors("scenario.schema.json", payload)
        if errors:
            raise ScenarioValidationError(
                "scenario validation failed: " + "; ".join(errors), errors
            )
        try:
            return ScenarioSpec.model_validate(payload)
        except ValidationError as exc:
            errors = _pydantic_errors(exc)
            raise ScenarioValidationError(
                "scenario validation failed: " + "; ".join(errors), errors
            ) from exc

    @classmethod
    def validate_tests(cls, data: Any, spec: ScenarioSpec) -> ScenarioTestSuite:
        """Validate ``tests.yaml`` content against a scenario specification."""

        if not isinstance(spec, ScenarioSpec):
            spec = cls.validate_scenario(spec)
        payload = _as_plain_mapping(data)
        errors = cls._schema_errors("tests.schema.json", payload)
        if errors:
            raise ScenarioValidationError(
                "test suite validation failed: " + "; ".join(errors), errors
            )
        try:
            suite = ScenarioTestSuite.model_validate(payload)
        except ValidationError as exc:
            errors = _pydantic_errors(exc)
            raise ScenarioValidationError(
                "test suite validation failed: " + "; ".join(errors), errors
            ) from exc

        semantic_errors = cls._test_semantic_errors(suite, spec)
        if semantic_errors:
            raise ScenarioValidationError(
                "test suite semantic validation failed: " + "; ".join(semantic_errors),
                semantic_errors,
            )
        return suite

    @classmethod
    def validate_defects_manifest(cls, data: Any) -> DefectsManifest:
        """Validate ``defective_examples/manifest.yaml`` content."""

        if isinstance(data, DefectsManifest):
            manifest = data
        else:
            payload = _as_plain_mapping(data)
            errors = cls._schema_errors("defects_manifest.schema.json", payload)
            if errors:
                raise ScenarioValidationError(
                    "defects manifest validation failed: " + "; ".join(errors), errors
                )
            try:
                manifest = DefectsManifest.model_validate(payload)
            except ValidationError as exc:
                errors = _pydantic_errors(exc)
                raise ScenarioValidationError(
                    "defects manifest validation failed: " + "; ".join(errors), errors
                ) from exc

        errors = []
        for index, defect in enumerate(manifest.defects):
            for reason in _safe_filename_errors(defect.file):
                errors.append(
                    f"defects[{index}] ({defect.id}).file: {reason}: {defect.file!r}"
                )
        if errors:
            raise ScenarioValidationError(
                "defects manifest semantic validation failed: " + "; ".join(errors),
                errors,
            )
        return manifest

    # ----------------------------------------------------------------- helpers

    @staticmethod
    def _schema_errors(schema_filename: str, data: Any) -> list[str]:
        return _json_schema_errors(schema_filename, data)

    @staticmethod
    def _test_semantic_errors(suite: ScenarioTestSuite, spec: ScenarioSpec) -> list[str]:
        errors: list[str] = []
        input_names = set(spec.inputs)
        output_names = set(spec.outputs)
        requirement_ids = {requirement.id for requirement in spec.requirements}
        max_scans = spec.environment.effective_max_scans

        if suite.scenario_id is not None and suite.scenario_id != spec.id:
            errors.append(
                f"scenario_id: test suite declares scenario_id {suite.scenario_id!r}, "
                f"but scenario.yaml declares {spec.id!r}"
            )

        for case in suite.test_cases:
            previous_scan: int | None = None
            for index, step in enumerate(case.steps):
                location = f"test_cases[{case.id}].steps[{index}]"
                for key in step.set:
                    if key not in input_names:
                        errors.append(
                            f"{location}.set: unknown input {key!r} "
                            f"(allowed: {', '.join(sorted(input_names))})"
                        )
                for key in step.expect:
                    if key not in output_names:
                        errors.append(
                            f"{location}.expect: unknown output {key!r} "
                            f"(allowed: {', '.join(sorted(output_names))})"
                        )
                if isinstance(step.tolerance, dict):
                    for key in step.tolerance:
                        if key not in output_names:
                            errors.append(
                                f"{location}.tolerance: unknown output {key!r} "
                                f"(allowed: {', '.join(sorted(output_names))})"
                            )
                if previous_scan is not None and step.scan <= previous_scan:
                    errors.append(
                        f"{location}.scan: scan indices must be strictly increasing "
                        f"({step.scan} after {previous_scan})"
                    )
                if step.scan >= max_scans:
                    errors.append(
                        f"{location}.scan: scan {step.scan} must be less than "
                        f"effective_max_scans ({max_scans})"
                    )
                previous_scan = step.scan

            if requirement_ids:
                for requirement_id in case.requirement_ids:
                    if requirement_id not in requirement_ids:
                        errors.append(
                            f"test_cases[{case.id}].requirement_ids: unknown requirement id "
                            f"{requirement_id!r}"
                        )
        return errors


def _dump_json(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


__all__ = [
    "DRAFT_2020_12_URI",
    "SCHEMA_FILENAMES",
    "ScenarioValidationError",
    "ScenarioValidator",
    "is_safe_filename",
    "safe_load_yaml_no_duplicates",
]
