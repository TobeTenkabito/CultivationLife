"""Build the preset items and market entries derived from content rules."""
from .building_expansion_content import relic_items
from .economy_content import build as economic_definitions
from .npc_development_content import build as npc_definitions
from .puppet_content import item_definitions as puppet_items
from .secret_art_content import build as secret_definitions
from .talisman_content import item_definitions as talisman_items
from .universal_manuals import build as universal_definitions


def build(world, secret_arts):
    systems = world["systems"]
    profiles = systems["world_profiles"]
    items = [*relic_items(), *puppet_items()]
    npc_items, goods = npc_definitions()
    items.extend(npc_items)
    items.extend(talisman_items())
    goods = list(goods)
    for additions, offers in (universal_definitions(systems["seeded_dungeons"]["ceilings"], world["realms"]),
                              economic_definitions(profiles, world["realms"]),
                              secret_definitions(secret_arts, profiles)):
        items.extend(additions)
        goods.extend(offers)
    return items, goods
