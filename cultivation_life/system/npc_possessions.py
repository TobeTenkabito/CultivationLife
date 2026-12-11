"""Assign property once at birth. Existing NPC slots are the ownership ledger."""
import copy
import random
from functools import lru_cache

from ..content_registry import FACTION_SYSTEMS, TECHNIQUE_CATALOG, ITEM_CATALOG, MARKET_GOODS, restricted_acquisition
from ..generators import npc_possessions as recipes
from .npc_gear import manual_template, manual, equipped_artifact
from ..rules import expected_combat_power, technique_scale
from .combat.actor_state import read
from .duel_techniques import npc_eligible, target_count


@lru_cache(maxsize=1)
def _regional_books(goods_id, catalog_id):
    pools = {}
    for good in MARKET_GOODS:
        if good['kind'] != 'technique':
            continue
        book = TECHNIQUE_CATALOG.get(good['content_id'])
        if (book and book.category == 'spiritual' and book.element != 'sex'
                and not restricted_acquisition('technique', book.id)):
            pools.setdefault((good['world'], book.grade), {})[book.id] = book
    return {k: tuple(v.values()) for k, v in pools.items()}


@lru_cache(maxsize=1)
def _treasure_pools(goods_identity: int, items_identity: int) -> tuple:
    """Catalogues are fixed for a process; replacement invalidates the index."""
    pools = {}
    worlds = set()
    for row in MARKET_GOODS:
        world = str(row.get("world", "human"))
        worlds.add(world)
        if row["kind"] != "item" or {"currency", "root_manual"} & set(ITEM_CATALOG[row["content_id"]].tags):
            continue
        pools.setdefault((world, int(row["tier"])), []).append(row)
    return worlds, {key: tuple(str(row["content_id"]) for row in sorted(rows, key=lambda row: int(row["price"]), reverse=True)[:4])
                    for key, rows in pools.items()}


def select_treasure(npc, rng):
    if npc.world in {'lost', 'rift'}:
        return None
    tier = max(1, min(8, npc.realm_index))
    market_worlds, pools = _treasure_pools(id(MARKET_GOODS), id(ITEM_CATALOG))
    world = npc.world if npc.world in market_worlds else ("spirit" if npc.realm_index >= 6 else "human")
    candidates = pools.get((world, tier), ())
    if not candidates:
        return None
    return rng.choice(candidates)


def faction_path(faction_id, rng):
    weights = FACTION_SYSTEMS["npc_path_distribution"].get(
        faction_id, {"dao": 0.55, "confucian": 0.15, "buddhist": 0.10, "demonic": 0.10, "ghost": 0.05, "monster": 0.05},
    )
    roll = rng.random()
    selected = next(reversed(weights))
    for path, weight in weights.items():
        roll -= float(weight)
        if roll <= 0:
            selected = path
            break
    return selected


def initialize_new(npc, seed):
    """Equip a newly registered person using an independent, identity-bound draw."""
    if npc.loadout_version:
        return
    rng = random.Random(f"npc-possessions:1:{seed}:{npc.id}")
    initialize(npc, rng)
    if not npc.treasure_item_id and not npc.treasure_looted:
        npc.treasure_item_id = select_treasure(npc, rng)
    settle_study(npc)


def initialize(npc, rng):
    if npc.loadout_version:
        return
    # A faction's display description (e.g. 正道剑宗) is not a cultivation path.
    if npc.path not in recipes.PATHS:
        npc.path = faction_path(npc.faction_id, rng)
    rank = npc.realm_index
    count = target_count(rank, rng)
    benchmark = expected_combat_power(rank, npc.layer)
    # A template may specify learned books, its main manual, or a complete duel list.
    chosen = list(npc.duel_technique_ids or ())
    if npc.duel_technique_ids is None:
        preferred = [npc.technique_slots.get('combat'), npc.main_technique_id, *npc.technique_levels]
        for key in dict.fromkeys(preferred):
            book = TECHNIQUE_CATALOG.get(key)
            if len(chosen) < count and book and npc_eligible(npc, book):
                chosen.append(key)
        if len(chosen) < count and rng.random() < (.66 if npc.faction_id else .76):
            chosen.append(recipes.identity(recipes.MANUAL, rng, rank, npc.path, benchmark, npc.id))
        pools = _regional_books(id(MARKET_GOODS), id(TECHNIQUE_CATALOG))
        for grade in range(rank, 0, -1):
            if len(chosen) >= count:
                break
            pool = pools.get((npc.world, grade), ())
            if pool:
                start = rng.randrange(len(pool))
                for i in range(len(pool)):
                    book = pool[(start + i) % len(pool)]
                    if book.id not in chosen and npc_eligible(npc, book):
                        chosen.append(book.id)
                        if len(chosen) >= count:
                            break
        if len(chosen) < count:
            from .duel_techniques import ensure_npc
            # Inspect the ordinary repertoire without teaching unused fallback books.
            fallback = copy.copy(npc)
            fallback.technique_levels = dict(npc.technique_levels)
            ensure_npc(fallback)
            chosen.extend(k for k in fallback.duel_technique_ids if k not in chosen)
        chosen = chosen[:count]
    npc.duel_technique_ids = chosen
    specialty = npc.main_technique_id or (chosen[0] if chosen else None)
    for key in chosen:
        if key not in npc.technique_levels:
            if rank > 0 and key == specialty:
                floor = min(6, rank + 2)
                npc.technique_levels[key] = rng.randint(floor, min(9, floor + 3))
            else:
                npc.technique_levels[key] = rng.randint(1, min(9, rank + 2))
    if chosen and not npc.main_technique_id:
        npc.main_technique_id = chosen[0]
        npc.main_technique_level = npc.technique_levels[chosen[0]]
    if rank and not npc.combat_artifact_id and rng.random() < .85:
        npc.combat_artifact_id = recipes.identity(recipes.ARTIFACT, rng, rank, npc.path, benchmark, npc.id)
    npc.loadout_version = 1


def finalize_recruit(game, npc):
    npc.trait_state = game.next_npc_birth("sect_recruit")
    if npc.loadout_version:
        settle_study(npc)


def settle_study(npc):
    from ..rules import settle_technique_trait
    for key, level in npc.technique_levels.items():
        book = manual(key)
        if book or level == 9:
            book = book or copy.copy(TECHNIQUE_CATALOG.get(key))
            if book:
                book.level = level
                settle_technique_trait(npc, book)


@lru_cache(maxsize=2048)
def _trained_book(key, level, catalog_id):
    template = manual_template(key) if key.startswith(recipes.MANUAL) else TECHNIQUE_CATALOG.get(key)
    if template is None:
        return None
    book = copy.copy(template)
    book.level = level
    from ..technique_evolution import evolve
    return evolve(book)


def fighting_books(npc, game=None):
    levels = read(npc, 'technique_levels', {})
    keys = [read(npc, 'main_technique_id'), *(read(npc, 'duel_technique_ids') or ())]
    for key in dict.fromkeys(keys):
        if key not in levels:
            continue
        book = _trained_book(key, levels[key], id(TECHNIQUE_CATALOG))
        if book is None and game is not None:
            from .npc_techniques import resolve
            book = resolve(game, key)
            if book:
                book.level = levels[key]
        if book and npc_eligible(npc, book):
            yield book


@lru_cache(maxsize=4096)
def _book_power(studied, root, world, realm, body, converted, confluence, catalog_id):
    from ..traits import SPECIAL_EFFECTS
    traits = {SPECIAL_EFFECTS['interchangeable_five_roots']: []} if confluence else {}
    facts = dict(spirit_root=root, world=world, realm_index=realm, body_training=body,
                 transcendence={'conversion': converted}, trait_state={'owned': traits})
    total = 0.
    for key, level in studied:
        book = _trained_book(key, level, catalog_id)
        if book and npc_eligible(facts, book):
            total += book.combat_bonus * technique_scale(book)
    return total


def equipped_power(npc):
    from ..traits import SPECIAL_EFFECTS, active
    keys = dict.fromkeys((npc.main_technique_id, *(npc.duel_technique_ids or ())))
    studied = tuple((key, npc.technique_levels[key]) for key in keys if key in npc.technique_levels)
    books = _book_power(studied, npc.spirit_root, npc.world, npc.realm_index, npc.body_training or 0,
                        (npc.transcendence or {}).get('conversion', 0) >= 1,
                        SPECIAL_EFFECTS['interchangeable_five_roots'] in active(npc), id(TECHNIQUE_CATALOG))
    artifact = equipped_artifact(npc)
    return (artifact.combat_bonus if artifact else 0.) + books
