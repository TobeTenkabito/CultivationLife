"""Study a lineage from the actual person's books and usable artifacts."""
import copy

from ..combat_attributes import read
from ..content_registry import ITEM_CATALOG, TECHNIQUE_CATALOG, source_trait
from ..generators.traits import decode
from ..traits import ARTIFACT_TRAITS, BODY_TRAITS, EFFECTS, MASTERY, definition, grant, mastery, state
from .combat.actor_state import has_body
from .combat_loadout import player_equipment
from .npc_techniques import levels, resolve


def source_name(game, owner, source):
    if source == "先天":
        return source
    if source.startswith("artifact:"):
        identity = source.removeprefix("artifact:")
        item = ITEM_CATALOG.get(identity)
        if item:
            return item.name
        if owner is game.player:
            for item in owner.inventory:
                if (item.artifact_origin_id or item.id) == identity:
                    return item.name
        return "法宝传承"
    if source.startswith("light:") and source in MASTERY:
        from .divine_lights import definitions
        return next((row["name"] for row in definitions() if row["id"] == source[6:]), "神光传承")
    if owner is game.player:
        book = next((book for book in owner.known_techniques if book.id == source), None)
        if book:
            return book.name
    book = TECHNIQUE_CATALOG.get(source) or resolve(game, source)
    return book.name if book else "功法传承"


def available_sources(game, owner):
    if owner is game.player:
        books = {book.id: book.level for book in owner.known_techniques}
        _, equipped = player_equipment(game, owner)
        items = {read(item, "artifact_origin_id") or read(item, "id") for item in equipped}
    else:
        books = levels(owner)
        items = {read(owner, "combat_artifact_id")}
        from .npc_gear import family_equipment
        items.update(row.get("artifact_origin_id") or row["id"] for row in family_equipment(owner) if row.get("id"))

    record = state(owner)
    result = {book: MASTERY[book] for book, level in books.items()
              if level == 9 and book in MASTERY and book not in record.get("mastery", {})}
    for book, level in books.items():
        if book not in record.get("mastery", {}) and book not in MASTERY:
            recipe = source_trait("technique", book)
            if recipe and level >= recipe.threshold and (owner is game.player or resolve(game, book)):
                result[book] = recipe.key
    for item in sorted(items.intersection(ARTIFACT_TRAITS)):
        result["artifact:" + item] = ARTIFACT_TRAITS[item]
    return result


def options(game, owner):
    owned = state(owner).get("owned", {})
    rows = []
    for source, key in available_sources(game, owner).items():
        if source in owned.get(key, ()):
            continue
        preview = {"owned": copy.deepcopy(owned)}
        allowed = (key not in BODY_TRAITS or has_body(owner)) and grant(preview, key, source)
        replaced = [definition(k)[0] for k in owned if k not in preview["owned"]]
        recipe = decode(key)
        name = source_name(game, owner, source)
        rows.append(dict(id=source, source=name, name=definition(key)[0], rarity=definition(key)[1],
                         effect=recipe.description if recipe else EFFECTS[key], allowed=allowed, replaces=replaced))
    return rows


def refinable_sources(owner):
    record = state(owner)
    owned = record.get("owned", {})
    return {source: key for source, key in record.get("mastery", {}).items()
            if source not in owned.get(key, ()) and (key not in BODY_TRAITS or has_body(owner))}


def refine(owner, source):
    if not isinstance(source, str):
        raise ValueError("重炼来源编号无效")
    key = state(owner).get("mastery", {}).get(source)
    if key in BODY_TRAITS and not has_body(owner):
        raise ValueError("凝成此特质需要实际肉身")
    if source not in refinable_sources(owner) or not mastery(owner, source):
        raise ValueError("该来源未大成、已经凝成或与当前特质冲突")


def study(game, owner, source):
    if not isinstance(source, str):
        raise ValueError("参悟来源编号无效")
    key = available_sources(game, owner).get(source)
    if not key:
        raise ValueError("参悟来源已不可用，请重新查看本人法宝与大成功法")
    if key in BODY_TRAITS and not has_body(owner):
        raise ValueError("凝成此特质需要实际肉身")
    record = read(owner, "trait_state")
    if record is None and isinstance(owner, dict):
        record = owner.setdefault("trait_state", {})
    if source in record.get("owned", {}).get(key, ()):
        raise ValueError("已从此来源领悟特质")
    if source.startswith("artifact:"):
        success = grant(record, key, source)
    elif decode(key):
        from ..rules import settle_technique_trait
        if owner is game.player:
            book = next(b for b in owner.known_techniques if b.id == source)
        else:
            book = resolve(game, source)
            book.level = levels(owner)[source]
        success = grant({"owned": copy.deepcopy(record.get("owned", {}))}, key, source) and settle_technique_trait(owner, book)
    else:
        # Book mastery also records blocked milestones during normal training. An explicit
        # study request must leave the person untouched when its preview is blocked.
        success = grant({"owned": copy.deepcopy(record.get("owned", {}))}, key, source) and mastery(owner, source)
    if not success:
        raise ValueError("当前特质等级或互斥关系阻止此次领悟")
