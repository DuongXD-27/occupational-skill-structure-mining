"""Pipeline config loader; relative paths are resolved from the config file."""

from dataclasses import dataclass
import json
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


class PipelineError(ValueError):
    """Config, module or data-contract error."""


STAGES = ("clean", "rq1", "extract", "analysis")
PATH_KEYS = ("raw", "clean", "skills", "matrix", "taxonomy", "rq1", "analysis", "report")


@dataclass(frozen=True)
class Config:
    file: Path
    run_kind: str
    paths: Mapping[str, Path]
    modules: Mapping[str, str | None]
    options: Mapping[str, dict]


@dataclass(frozen=True)
class StageContext:
    stage: str
    paths: Mapping[str, Path]
    options: Mapping


def load_config(path: str | Path) -> Config:
    file = Path(path).resolve()
    try:
        data = json.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise PipelineError(f"Cannot read config {file}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != 1:
        raise PipelineError("Config must be a JSON object with version = 1.")
    run_kind = data.get("run_kind", "integration")
    if run_kind not in ("integration", "research"):
        raise PipelineError("run_kind must be integration or research.")
    raw_paths = data.get("paths")
    if not isinstance(raw_paths, dict):
        raise PipelineError("Config has no paths object.")
    paths = {}
    for key in PATH_KEYS:
        value = raw_paths.get(key)
        if not isinstance(value, str) or not value.strip():
            raise PipelineError(f"Config is missing paths.{key}.")
        paths[key] = (file.parent / value).resolve()
    # No path may overwrite or contain another one.
    for i, key in enumerate(PATH_KEYS):
        for other in PATH_KEYS[i + 1:]:
            a, b = paths[key], paths[other]
            if a == b or a in b.parents or b in a.parents:
                raise PipelineError(f"paths.{key} and paths.{other} overlap: {a}, {b}")
    for key in ("raw", "clean", "skills", "matrix"):
        if paths[key].suffix.lower() not in (".jsonl", ".parquet"):
            raise PipelineError(f"paths.{key} must be a .jsonl or .parquet file.")
    if paths["raw"].suffix.lower() != ".jsonl":
        raise PipelineError("paths.raw must be a .jsonl file.")
    if paths["taxonomy"].suffix.lower() != ".csv" or paths["report"].suffix.lower() != ".json":
        raise PipelineError("paths.taxonomy must be .csv and paths.report .json.")
    modules = data.get("modules", {})
    options = data.get("options", {})
    if not isinstance(modules, dict) or not isinstance(options, dict):
        raise PipelineError("modules and options must be JSON objects.")
    for stage in STAGES:
        entry = modules.get(stage)
        if entry is not None and (not isinstance(entry, str) or entry.count(":") != 1):
            raise PipelineError(f"modules.{stage} must be module:function or null.")
        if not isinstance(options.get(stage, {}), dict):
            raise PipelineError(f"options.{stage} must be a JSON object.")
    return Config(file, run_kind, MappingProxyType(paths), MappingProxyType(modules), options)
