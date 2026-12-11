"""Read-only asset ownership, independent of simulation and player save state."""
import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .errors import NotFoundError


@dataclass
class _CatalogContext:
    # Static declarations only. Never retain a player, eligibility or game state.
    catalogs: dict = field(default_factory=dict)
    skin_forms: dict = field(default_factory=dict)
    manifests: dict = field(default_factory=dict)


_catalog_context = ContextVar('visual_catalog_context', default=None)


def catalog_context():
    return _catalog_context.get()


@contextmanager
def catalog_scope():
    """Reuse static declarations within one request/command, including nested calls."""
    if catalog_context() is not None:
        yield
        return
    token = _catalog_context.set(_CatalogContext())
    try:
        yield
    finally:
        _catalog_context.reset(token)


@lru_cache(maxsize=8)
def catalog(root: Path):
    path = root/'content/visual_assets.json'
    if not path.is_file():
        return dict(schema_version=1,assets={},items={},molds={},plants={},crafting_materials={},maps={})
    return json.loads(path.read_text(encoding='utf-8'))


@lru_cache(maxsize=32)
def _extension_registry(path, modified, size):
    return json.loads(path.read_text(encoding='utf-8'))


def _manifest(path):
    context = catalog_context()
    if context is None:
        return json.loads(path.read_text(encoding='utf-8'))
    if path not in context.manifests:
        context.manifests[path] = json.loads(path.read_text(encoding='utf-8'))
    return context.manifests[path]


def public_catalog(root: Path, extensions, extension_root=None):
    prepared = _prepared_catalog(root, extensions, extension_root)
    # Preserve independently editable public tables; asset declarations retain
    # their existing ownership in the core/DLC registry caches.
    return {key: dict(value) if isinstance(value, dict) else value
            for key, value in prepared.items()}


def catalog_assets(root: Path, extensions, extension_root=None):
    """Internal read-only use of the prepared asset table, without player state."""
    return _prepared_catalog(root, extensions, extension_root)['assets']


def _prepared_catalog(root, extensions, extension_root):
    loaded = frozenset(row['id'] for row in extensions if row.get('status') == 'loaded')
    context = catalog_context()
    key = (root, extension_root or root, loaded)
    if context is None:
        return _build_public_catalog(root, loaded, extension_root)
    if key not in context.catalogs:
        context.catalogs[key] = _build_public_catalog(root, loaded, extension_root)
    return context.catalogs[key]


def _build_public_catalog(root, loaded, extension_root):
    source = catalog(root)
    def allowed(row):
        url = row.get('file','')
        owner = url.split('/')[2] if url.startswith('/extension-assets/') else None
        return set(row.get('requires',[])) <= loaded and (owner is None or owner in loaded)
    assets = {key:value for key,value in source['assets'].items() if allowed(value)}
    # Optional packages own their declarations as well as their image files.
    # A package cannot replace core assets or register another package's URL.
    for manifest in sorted(((extension_root or root)/'dlc').glob('*/manifest.json')):
        try:
            package = _manifest(manifest)
            owner = package.get('id')
            if owner not in loaded or not package.get('visual_registry'):
                continue
            base = (manifest.parent/'assets').resolve()
            path = (base/package['visual_registry']).resolve()
            if not path.is_relative_to(base):
                continue
            stat = path.stat()
            extra = _extension_registry(path, stat.st_mtime_ns, stat.st_size)
            for key, row in extra.get('assets', {}).items():
                if (key not in source['assets'] and key not in assets and row.get('file', '').startswith(f'/extension-assets/{owner}/')
                        and owner in row.get('requires', []) and allowed(row)):
                    assets[key] = row
        except (OSError, ValueError, TypeError):
            continue
    result = dict(schema_version=1,assets=assets)
    result['items'] = {key:row['asset'] for key,row in source['items'].items() if allowed(row) and row['asset'] in assets}
    for group in ['molds','plants','crafting_materials']:
        result[group] = {key:value for key,value in source[group].items() if value in assets}
    result['maps'] = {key:value for key,value in source['maps'].items() if value['asset'] in assets}
    return result


def extension_asset(root: Path, extension_root: Path, extensions, url: str):
    entry = next((row for row in catalog_assets(root,extensions,extension_root).values() if row['file'] == url),None)
    if not entry or not entry.get('requires'):
        raise NotFoundError('素材未安装或未启用')
    _,_,package_id,relative = url.split('/',3)
    for manifest in (extension_root/'dlc').glob('*/manifest.json'):
        if _manifest(manifest).get('id') != package_id:
            continue
        base = (manifest.parent/'assets').resolve()
        target = (base/relative).resolve()
        if target.is_relative_to(base) and target.is_file():
            return target
    raise NotFoundError('素材不存在')
