"""Shared personal traits, mastery sources and birth weights."""
from .definition_data import definition as _content_definition
import random
from .combat_attributes import LABELS, components, read
from .trait_mechanics import SIGNATURES
from .generators import traits as generated_traits
from .trait_sources import source_trait
from .trait_repertoires import ENGRAVINGS
from .trait_lineages import ARTIFACT_TRAITS, LINEAGES, LINEAGE_BODY_TRAITS

# id -> name, rarity, replacement family, level
TRAITS = _content_definition(__name__, "TRAITS")
MASTERY_ONLY = _content_definition(__name__, "MASTERY_ONLY")
BIRTH_WEIGHTS = {"空": 8000, "绿": 1400, "蓝": 480, "紫": 110, "橙": 10}
COMPATIBLE = _content_definition(__name__, "COMPATIBLE")
EXCLUSIVE_WITH_ALL = frozenset()
EXCLUSIVE_TYPES = {}
EXCLUSIVE = _content_definition(__name__, "EXCLUSIVE")
MASTERY = _content_definition(__name__, "MASTERY")


def state(owner):
    return read(owner, "trait_state", {}) or {}


def active(owner):
    owned = state(owner).get("owned", {})
    if (read(owner, "spirit_state", {}) or {}).get("mode") == "wandering":
        return {k:v for k,v in owned.items() if k not in BODY_TRAITS}
    return owned


def definition(key):
    if key in TRAITS:
        return TRAITS[key]
    recipe = generated_traits.decode(key)
    if recipe and recipe.threshold:
        return (recipe.name, recipe.rarity, generated_traits.FAMILIES[recipe.effect], recipe.rank)


def validate_generated_families(keys):
    families = set()
    for key in keys:
        recipe = generated_traits.decode(key)
        if recipe and recipe.threshold:
            if recipe.effect in families:
                raise ValueError("同族功法特质不能同时生效")
            families.add(recipe.effect)


def grant(record, key, source):
    entry = definition(key)
    if not entry or (key not in TRAITS and not valid_source(key, source)):
        raise ValueError("未知特质")
    owned = record.setdefault("owned", {})
    family, level = entry[2:]
    replace = []
    for other in owned:
        pair = frozenset((key, other))
        if other != key and (pair in EXCLUSIVE or key in EXCLUSIVE_WITH_ALL or other in EXCLUSIVE_WITH_ALL
                or family in EXCLUSIVE_TYPES.get(other, ()) or definition(other)[2] in EXCLUSIVE_TYPES.get(key, ())):
            return False
        if other != key and definition(other)[2] == family and pair not in COMPATIBLE:
            if definition(other)[3] >= level:
                return False
            replace.append(other)
    for other in replace:
        del owned[other]
    sources = owned.setdefault(key, [])
    if source not in sources:
        sources.append(source)
    return True


def birth(seed, identity):
    rng = random.Random(f"trait-birth/{seed}/{identity}")
    grade = rng.choices(tuple(BIRTH_WEIGHTS), weights=tuple(BIRTH_WEIGHTS.values()))[0]
    record = {}
    if grade != "空":
        options = [k for k,v in TRAITS.items() if v[1] == grade and k not in MASTERY_ONLY]
        grant(record, options[rng.randrange(len(options))], "先天")
    return record


def mastery(owner, book_id):
    key = MASTERY.get(book_id) or state(owner).get("mastery", {}).get(book_id)
    if not key:
        return False
    record = read(owner, "trait_state")
    if record is None:
        if not isinstance(owner, dict):
            return False
        record = owner.setdefault("trait_state", {})
    record.setdefault("mastery", {})[book_id] = key
    return grant(record, key, book_id)


BREAKTHROUGH = _content_definition(__name__, "BREAKTHROUGH")
PRACTICE = _content_definition(__name__, "PRACTICE")


def wash(owner, key):
    if key not in active(owner):
        raise ValueError("尚未拥有此特质")
    record = read(owner, "trait_state")
    del record["owned"][key]
    if key == BREAKTHROUGH["retry_trait"]:
        record.pop("failed_gate", None)


def gate(owner):
    return [read(owner, "realm_index"), read(owner, "layer")]


def breakthrough_bonus(owner, major):
    traits = active(owner)
    previous = state(owner).get("failed_gate", {})
    failures = previous.get("count",0) if previous.get("gate") == gate(owner) else 0
    bonus = sum(value for key, value in BREAKTHROUGH["always"].items() if key in traits)
    if not major:
        bonus += sum(value for key, value in BREAKTHROUGH["minor"].items() if key in traits)
    if BREAKTHROUGH["retry_trait"] in traits:
        bonus += BREAKTHROUGH["retry_bonus"] * min(BREAKTHROUGH["retry_cap"], failures)
    return bonus


def record_roll(owner, success):
    if BREAKTHROUGH["retry_trait"] in active(owner):
        record = read(owner, "trait_state")
        previous = record.pop("failed_gate", {})
        if not success:
            count = previous.get("count",0) if previous.get("gate") == gate(owner) else 0
            record["failed_gate"] = dict(gate=gate(owner), count=min(BREAKTHROUGH["retry_cap"], count + 1))

BODY_TRAITS = _content_definition(__name__, "BODY_TRAITS")
SPECIAL_EFFECTS = _content_definition(__name__, "SPECIAL_EFFECTS")
EFFECTS = _content_definition(__name__, "EFFECTS")


FAMILY_NAMES = {"strength":"膂力","hearing":"听觉","sight":"目力","focus":"心境","body":"体质",
                "speed":"身法","gates":"关窍","lungs":"肺腑","channels":"经脉","will":"道心",
                "bones":"根骨", "skin":"肌肤", "sword":"剑心", "perception":"灵识",
                "polarity":"阴阳", "circulation":"行气", "seal":"法印",
                "destiny":"命格","roots":"灵根","flame":"神通"}


FAMILY_NAMES.update(weave="配气", breath="息法", palm="掌法", sinew="筋络", wood_heart="木心", fist="拳意",
                    yang_channels="阳脉", sword_bone="剑骨", thunder_mark="雷纹", furnace_heart="炉心")
for _key, _lineage in LINEAGES.items():
    if _key in TRAITS:
        raise ValueError(f"特质 ID 重复：{_key}")
    TRAITS[_key] = (_lineage.name, _lineage.rarity, _lineage.family, _lineage.level)
    EFFECTS[_key] = SIGNATURES[_key].description if _lineage.rule == "signature" else _lineage.description(LABELS)
    if not _lineage.innate:
        MASTERY_ONLY.add(_key)
    for _book in _lineage.books:
        if _book in MASTERY:
            raise ValueError(f"功法大成特质重复配置：{_book}")
        MASTERY[_book] = _key
BODY_TRAITS.update(LINEAGE_BODY_TRAITS)


_PRACTICE_LINEAGES = {key: row for key, row in LINEAGES.items()
                      if row.rule in {"practice", "balanced", "foundation_practice"}}
NON_COMBAT_TRAITS = _content_definition(__name__, "NON_COMBAT_TRAITS") | _PRACTICE_LINEAGES.keys()


def practice_multiplier(owner):
    owned = active(owner)
    bonus = sum(value for key, value in PRACTICE["flat"].items() if key in owned)
    for key in owned:
        lineage = _PRACTICE_LINEAGES.get(key)
        if not lineage:
            continue
        if lineage.rule == "foundation_practice" and read(owner, "realm_index") not in PRACTICE["foundation_realms"]:
            continue
        if lineage.rule == "balanced" and ((read(owner, "spirit_state", {}) or {}).get("mode") == "wandering"
                or (read(owner, "body_training") or 0) < PRACTICE["balanced_minimum"] or (read(owner, "divine_sense_rank") or 0) < PRACTICE["balanced_minimum"]):
            continue
        bonus += lineage.percent / 100
    return 1 + bonus


def valid_source(key, source):
    if key not in TRAITS:
        recipe = source_trait("technique", source)
        return source != "先天" and not source.startswith("artifact:") and recipe is not None and recipe.key == key
    if source == "先天":
        return key not in MASTERY_ONLY
    if source.startswith("artifact:"):
        return ARTIFACT_TRAITS.get(source.removeprefix("artifact:")) == key
    return MASTERY.get(source) == key


def public(owner):
    rows = []
    for key, sources in active(owner).items():
        name, rarity, family, level = definition(key)
        effect = EFFECTS[key] if key in EFFECTS else generated_traits.decode(key).description
        rows.append(dict(id=key, name=name, rarity=rarity, family=FAMILY_NAMES.get(family, family),
                         level=level, effect=effect, sources=list(sources)))
    return rows


def validate(record):
    if type(record) is dict and not record:
        return record
    if not isinstance(record, dict) or set(record) - {"owned","mastery","ward","flame","failed_gate"}:
        raise ValueError("特质记录字段无效")
    owned = record.get("owned", {})
    if not isinstance(owned, dict) or any(not definition(k) for k in owned):
        raise ValueError("持有特质无效")
    validate_generated_families(owned)
    for key,sources in owned.items():
        if (not isinstance(sources,list) or not sources or not all(isinstance(s,str) for s in sources)
                or len(sources) != len(set(sources))
                or any(not valid_source(key, s) for s in sources)):
            raise ValueError("特质来源无效")
    mastery = record.get("mastery", {})
    if not isinstance(mastery,dict) or any(not isinstance(s, str) or not isinstance(k, str)
            or not ((k in TRAITS and MASTERY.get(s) == k) or (k not in TRAITS and valid_source(k, s)))
            for s,k in mastery.items()):
        raise ValueError("大成记录无效")
    if any(mastery.get(s) != k for k, sources in owned.items() if k not in TRAITS for s in sources):
        raise ValueError("功法特质缺少参悟记录")
    from .combat_attributes import LABELS, FIVE
    if ("ward" in record and record["ward"] not in set(LABELS)-{"physical"}
            or "flame" in record and record["flame"] not in FIVE):
        raise ValueError("所选护身或火焰属性无效")
    failed = record.get("failed_gate")
    if failed is not None and (not isinstance(failed,dict) or not isinstance(failed.get("gate"),list)
            or len(failed["gate"]) != 2 or not all(type(v) is int for v in failed["gate"])
            or type(failed.get("count")) is not int or not 1 <= failed["count"] <= BREAKTHROUGH["retry_cap"]):
        raise ValueError("特质突破记录无效")
    return record


def has_attack_engraving(setup):
    artifact = setup.get("attacks", {}).get("artifact", {})
    return bool(artifact.get("engraving") or (artifact.get("artifact_origin_id") or artifact.get("id")) in ENGRAVINGS)


def attack_components(profile, identity, setup, ward, defense_traits, own_ward, *, kind=None):
    attacks = setup.get("attacks", {})
    artifact = attacks.get("artifact", {})
    if kind is None and identity:
        if identity == attacks.get("technique", {}).get("id"):
            kind = "technique"
        elif identity == artifact.get("id"):
            kind = "artifact"
    traits = setup.get("traits", ())
    flame = SPECIAL_EFFECTS["selectable_flame"]
    if kind != "artifact" and MASTERY.get(identity) == flame and flame in traits:
        profile = {setup.get("flame", SPECIAL_EFFECTS["default_flame"]): 1.}
    engraving = None
    relic = None
    if kind == "artifact" and identity and identity == artifact.get("id"):
        engraving = ENGRAVINGS.get(artifact.get("artifact_origin_id") or identity)
        relic = generated_traits.decode(artifact.get("engraving"))
    return components(profile, traits, ward, defense_traits, own_ward, engraving=engraving, relic=relic)
