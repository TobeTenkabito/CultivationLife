"""One order for encounter promotion, the top twenty and actual player rank."""
from itertools import chain

from ...models import SectNpc
from ...npc_custody import is_free


def rank_key(person, power):
    return -power, -person.realm_index, -person.layer, person.name


def contenders(deps, game, world):
    seen = set()
    members = (n for sect in game.sects.values() if sect.world == world for n in sect.npcs)
    for npc in chain(game.world_npcs.values(), game.notable_npcs.values(), members):
        if npc.id in seen or npc.world != world or not is_free(npc):
            continue
        seen.add(npc.id)
        yield rank_key(npc, deps._npc_power(npc)), npc, npc.title
    player = game.player
    for relation in (player.dao_companion, *player.dao_friends):
        if not relation or not is_free(relation) or relation.get("world") != world or relation["id"] in seen:
            continue
        seen.add(relation["id"])
        title = "玩家道侣" if relation is player.dao_companion else "玩家道友"
        npc = getattr(relation, "person", None) or SectNpc(
            relation["id"], relation["name"], title, relation["realm_index"], relation["layer"],
            relation.get("age", 1), relation.get("lifespan"), world=world, race=relation.get("race", "human"),
            concealed_realm_index=relation.get("concealed_realm_index"), concealed_layer=relation.get("concealed_layer"))
        yield rank_key(npc, deps._relationship_combat_power(relation)), npc, title
    yield rank_key(player, deps._player_intrinsic_combat_power(player)), player, "玩家"
