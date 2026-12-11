"""Resolve persistent NPC gear and transfer its ownership."""
import copy
from functools import lru_cache

from ..content_registry import ITEM_CATALOG
from ..generators import npc_possessions as recipes
from ..models import Item, Technique
from ..rules import add_item
from .combat.actor_state import read, _write


@lru_cache(maxsize=512)
def manual_template(key):
    return Technique(**recipes.definition(key))


def manual(key):
    if isinstance(key, str) and key.startswith(recipes.MANUAL):
        return copy.deepcopy(manual_template(key))


@lru_cache(maxsize=512)
def _artifact(key):
    return Item(**recipes.definition(key))


def equipped_artifact(owner):
    key = read(owner, 'combat_artifact_id')
    if key and key.startswith(recipes.ARTIFACT):
        return _artifact(key)
    return ITEM_CATALOG.get(key)


def transfer_artifact(player, npc):
    item = equipped_artifact(npc)
    if item is None:
        return None
    add_item(player, item)
    _write(npc, 'combat_artifact_id', None)
    return item


def transferable_personal_artifact(owner):
    key = read(owner, "combat_artifact_id")
    return isinstance(key, str) and key.startswith(recipes.ARTIFACT)
