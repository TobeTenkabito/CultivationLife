"""Shared original equipment, cultivation and wound estimate; never troop counts."""
from ..content_registry import ROOT_DEFINITIONS, ITEM_CATALOG
from ..rules import expected_combat_power
from .npc_system import npc_combat_power


def power(npc, *, root_efficiency=None):
    from .npc_techniques import family_combat_bonus
    if (npc.body_training is None or npc.divine_sense_rank is None
            or (npc.realm_index >= 10 and (npc.immortal_body_level <= 0 or npc.body_training < 100))):
        from .npc_cultivation import ensure_npc
        ensure_npc(npc)
    root=ROOT_DEFINITIONS.get(npc.spirit_root,{})
    efficiency = float(root.get('efficiency', 1)) if root_efficiency is None else root_efficiency
    treasure = ITEM_CATALOG.get(npc.treasure_item_id) if not npc.treasure_looted and not npc.loadout_version else None
    base = npc_combat_power(npc, expected_combat_power, efficiency, treasure) * max(.1, npc.combat_factor)
    if npc.loadout_version:
        from .npc_possessions import equipped_power
        base += equipped_power(npc)
    elif npc.combat_artifact_id and npc.combat_artifact_id.startswith("NPC1A_"):
        from .npc_gear import equipped_artifact
        base += equipped_artifact(npc).combat_bonus
    return base * max(.35, 1 - npc.wounds * .15) + family_combat_bonus(npc)
