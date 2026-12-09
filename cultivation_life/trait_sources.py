"""Resolve procedural traits against both active and installed preset definitions."""
from functools import lru_cache

from .content_identifiers import DEFAULT_TECHNIQUE_ID, canonical_content_id
from .content_io import ExtensionError, read_json
from .content_paths import default_content_root, default_extension_root
from .generators.traits import roll
from .system.extension_system import discover_packages


_active = {"technique": {}, "artifact": {}}


def bind_catalog(techniques, items):
    # Includes the preset equipment the registry builds from rules, as well as JSON rows.
    _active.update(technique=techniques, artifact=items)


@lru_cache(maxsize=1)
def _declared_ids():
    ids = {"technique": {DEFAULT_TECHNIQUE_ID}, "artifact": set()}
    base = default_content_root()
    packages, _ = discover_packages(default_extension_root())
    for directory in [base, *(p.root / "content" for p in packages)]:
        for filename, field, kind in (("techniques.json", "techniques", "technique"),
                                      ("secret_arts.json", "techniques", "technique"),
                                      ("items.json", "items", "artifact")):
            path = directory / filename
            if not path.is_file():
                continue
            try:
                document = read_json(path)
            except (ExtensionError, UnicodeError):
                if directory == base:
                    raise
                continue
            if document.get("schema_version") != 1:
                continue
            rows = document.get(field, [])
            if isinstance(rows, dict):
                rows = rows.get("$replace", [])
            if isinstance(rows, list):
                ids[kind].update(row["id"] for row in rows if isinstance(row, dict)
                                 and isinstance(row.get("id"), str) and not row.get("$delete"))
    return ids


@lru_cache(maxsize=1)
def _compiled_base_items():
    # A standalone battle reader can restore a snapshot before the registry starts.
    from .compiled_items import build
    base = default_content_root()
    items, _ = build(read_json(base / "world.json"), read_json(base / "secret_arts.json"))
    return {row["id"] for row in items}


def source_trait(kind, identity):
    if kind not in _active:
        raise ValueError("此类物品没有生成特质")
    if not isinstance(identity, str) or not identity:
        return None
    canonical = canonical_content_id(identity)
    if canonical in _active[kind] or canonical in _declared_ids()[kind]:
        return None
    if kind == "artifact" and not _active[kind] and canonical in _compiled_base_items():
        return None
    return roll(kind, identity)
