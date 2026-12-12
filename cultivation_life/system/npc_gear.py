"""Resolve persistent NPC gear and transfer its ownership."""
import copy
from functools import lru_cache

from ..content_registry import ITEM_CATALOG, limited_trade_item
from ..generators import npc_possessions as recipes
from ..models import Item, Technique
from ..rules import add_item, resonant_relic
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


def family_equipment(owner, *, include_inactive=False):
    gifts = read(owner, "family_traits", {}).get("equipment", ())
    if include_inactive:
        return gifts
    selected = resonant_relic(gifts)
    return [gift for gift in gifts if 'dungeon_relic' not in gift.get('tags', ()) or gift is selected]


def combat_artifacts(owner, *, include_inactive=False):
    """Resolve equipment for combat without adding the family's recorded power twice."""
    primary = equipped_artifact(owner)
    items = [primary] if primary else []
    for gift in family_equipment(owner, include_inactive=include_inactive):
        if gift.get("artifact"):
            items.append(gift["artifact"])
        elif gift.get("id") in ITEM_CATALOG:
            items.append(ITEM_CATALOG[gift["id"]])
        elif gift.get("id") and gift.get("name"):
            items.append(dict(gift, combat_bonus=gift.get("power", 0)))
    return items


def transfer_artifact(player, npc):
    item = equipped_artifact(npc)
    if item is None:
        return None
    add_item(player, item)
    _write(npc, 'combat_artifact_id', None)
    return item


def transfer_treasure(player, owner):
    key = read(owner, "treasure_item_id")
    if key in ITEM_CATALOG and not read(owner, "treasure_looted", False) and not limited_trade_item(key):
        add_item(player, key)
        _write(owner, "treasure_item_id", None)
        _write(owner, "treasure_looted", True)
        return ITEM_CATALOG[key]


def collect_spoils(player, owner):
    """Return the names of the items actually transferred from this person."""
    items = transfer_artifact(player, owner), transfer_treasure(player, owner)
    return [item.name for item in items if item]


def transferable_personal_artifact(owner):
    key = read(owner, "combat_artifact_id")
    return isinstance(key, str) and key.startswith(recipes.ARTIFACT)
