from __future__ import annotations

from .system.cultivation_reserves import opportunity_unbounded

from .system.path_modifiers import projected_resource, modifier

import copy
import math
import random
from . import universal_manuals
from typing import Any

from .content_registry import (
    AFFINITY_NAMES, ITEM_CATALOG, KARMA_FACTORS, PATH_NAMES,
    RACE_DEFINITIONS, REALMS, ROOT_DEFINITIONS, TECHNIQUE_CATALOG, TECHNIQUE_ELEMENT_NAMES,
    WORLD_SYSTEMS,
)
from .models import Item, Player, RealmDef, Technique
from .system.ghost_resources import (
    effective_intrinsic_hp, effective_intrinsic_mp, hp_carry_ratio,
    intrinsic_hp_reference, intrinsic_mp_reference, mp_carry_ratio,
    ghost_external_hp_bonus, ghost_external_mp_bonus,
    ghost_opportunity_multiplier,
    reconcile_ghost_attachment,
)
from .system.possession_system import current_body_age
from .system.cultivation_ranks import public_ranks
from .system.transformation_system import (
    ensure_transformation_state, equip_transformation_technique, transformation_technique_limits,
)

from .combat_benchmarks import (
    standard_combat_power_dlc_bonus as standard_combat_power_dlc_bonus,
    expected_combat_power as expected_combat_power,
)

from .cultivation_costs import (
    opportunity_required as opportunity_required,
)


from .technique_affinity import LEGACY_ROOTS
from .technique_requirements import (
    QI_SOURCE_NAMES, QI_NAMES, COMBAT_REQUIREMENT_OPERATORS,
    qi_level_threshold, qi_level, qi_levels, valid_combat_requirement,
    combat_requirement_met, combat_requirement_display,
)

from .technique_evolution import evolve as evolve_technique, promotion_reason

TECHNIQUE_MAX_LEVEL = 9
TECHNIQUE_MANUAL_PREFIX = "technique_manual::"

def create_technique(
    technique_id: str, name: str, path: str, element: str,
    opportunity_bonus: float, hp_bonus: float, mp_bonus: float, combat_bonus: float,
    *, grade: int = 1, level: int = 1, karma_multiplier: float = 1.0,
    category: str = "spiritual", body_breakthrough_bonus: float = 0.0,
    body_bonus_max_layer: int | None = None,
    sources: dict[str, float] | None = None,
    combat_requirements: dict[str, Any] | None = None,
    divine_sense_bonus: float = 0.0,
    transformation_capacity: int = 0,
    transformation_space: int = 0,
    initial_transformations: list[str] | None = None,
    requires_immortal_power: bool = False,
    immortal_power_cost: float = 0.0,
    required_body_training: int = 0,
    possession_limit_bonus: int = 0,
    ignore_possession_limit: bool = False,
    growth_preference: str = "balanced",
    required_affinities: list[str] | None = None,
) -> Technique:
    technique = Technique(
        id=technique_id, name=name, path=path, element=element, grade=grade, level=level,
        opportunity_bonus=opportunity_bonus, hp_bonus=hp_bonus, mp_bonus=mp_bonus,
        combat_bonus=combat_bonus, karma_multiplier=karma_multiplier,
        category=category, body_breakthrough_bonus=body_breakthrough_bonus,
        body_bonus_max_layer=body_bonus_max_layer,
        sources=dict(sources or {}),
        combat_requirements=copy.deepcopy(combat_requirements or {}),
        divine_sense_bonus=divine_sense_bonus,
        transformation_capacity=transformation_capacity,
        transformation_space=transformation_space,
        initial_transformations=list(initial_transformations or []),
        requires_immortal_power=requires_immortal_power,
        immortal_power_cost=immortal_power_cost,
        required_body_training=required_body_training,
        possession_limit_bonus=possession_limit_bonus,
        ignore_possession_limit=ignore_possession_limit,
        growth_preference=growth_preference,
        required_affinities=list(required_affinities or []),
    )
    validate_technique(technique)
    return technique


def validate_technique(technique: Technique) -> None:
    """每一部功法自身必须完整覆盖机缘、HP、MP 与独立战力四项。"""
    values = (technique.opportunity_bonus, technique.hp_bonus, technique.mp_bonus, technique.combat_bonus)
    if (not isinstance(technique.required_affinities, list)
            or any(not isinstance(root, str) or root not in {'metal', 'wood', 'water', 'fire', 'earth', 'wind', 'thunder', 'yin', 'yang'} for root in technique.required_affinities)
            or len(set(technique.required_affinities)) != len(technique.required_affinities)):
        raise ValueError("功法所需灵根必须是互不重复的五行或变异属性")
    if technique.growth_preference not in {"balanced", "main", "support", "combat"}:
        raise ValueError("未知功法成长倾向")
    if any(value <= 0 for value in values):
        raise ValueError(f"功法 {technique.name} 缺少四项必备属性")
    if technique.karma_multiplier <= 0:
        raise ValueError("功法因果倍率必须大于 0")
    if technique.category not in {"spiritual", "body", "divine_sense", "transformation"}:
        raise ValueError("未知功法类型")
    if technique.category == "body" and technique.element != "neutral":
        raise ValueError("炼体功法必须为所有灵根均可修炼的无属性功法")
    if technique.category == "body" and (
        technique.body_breakthrough_bonus <= 0 or not technique.body_bonus_max_layer
    ):
        raise ValueError("炼体功法必须声明突破加成与适用层数")
    if technique.category == "divine_sense" and technique.divine_sense_bonus <= 0:
        raise ValueError("神识功法必须声明正数神识修炼加成")
    if technique.category == "transformation" and (
        technique.transformation_capacity <= 0
        or technique.transformation_space <= 0
        or technique.transformation_space > technique.transformation_capacity
        or bool(technique.initial_transformations)
    ):
        raise ValueError("变身功法只能声明合法的容量与空间，不能预设变身")
    if technique.requires_immortal_power and not 0 < technique.immortal_power_cost < 1:
        raise ValueError("仙家功法必须声明合法的仙灵力消耗")
    if not technique.requires_immortal_power and technique.immortal_power_cost != 0:
        raise ValueError("普通功法不能声明仙灵力消耗")
    if not 0 <= int(technique.required_body_training) <= 100:
        raise ValueError("功法炼体门槛必须位于零至一百层")
    if int(technique.possession_limit_bonus) < 0:
        raise ValueError("夺舍次数加成不能为负数")
    if not technique.sources or set(technique.sources) - set(QI_SOURCE_NAMES):
        raise ValueError("功法必须声明合法的先天源")
    if any(weight <= 0 for weight in technique.sources.values()):
        raise ValueError("功法的源利用权重必须大于 0")
    if not math.isclose(sum(technique.sources.values()), 1.0, abs_tol=1e-9):
        raise ValueError("功法的源利用权重之和必须为 1")
    if not valid_combat_requirement(technique.combat_requirements):
        raise ValueError("功法的战斗使用门槛表达式不合法")


def technique_scale(technique: Technique, stat: str = "combat_bonus") -> float:
    """Keep the established grade balance and apply the explicit Lv.1–9 multiplier."""
    grade_multiplier = 1.0 + 0.12 * (max(1, int(technique.grade)) - 1)
    return grade_multiplier * technique.stat_multiplier(stat)


def effective_technique_karma_multiplier(technique: Technique) -> float:
    """Amplify a karma modifier around the neutral value instead of multiplying 1.0."""
    return 1.0 + (float(technique.karma_multiplier) - 1.0) * technique.level_multiplier


def technique_manual_item_id(technique_id: str, level: int = 1) -> str:
    manual_level = max(1, min(TECHNIQUE_MAX_LEVEL, int(level)))
    return f"{TECHNIQUE_MANUAL_PREFIX}{technique_id}::lv{manual_level}"


def technique_special_effect(technique: Technique) -> str:
    effects = []
    if technique.ignore_possession_limit:
        effects.append('习得后不受成功夺舍次数上限限制；仍须满足原有夺舍资格。')
    elif technique.possession_limit_bonus:
        effects.append(f'习得后成功夺舍次数上限 +{technique.possession_limit_bonus}；同类加成取最高值。')
    from .technique_description import generated
    from .traits import MASTERY, TRAITS, EFFECTS
    trait = MASTERY.get(technique.id)
    if trait:
        effects.append(f"大成可凝成「{TRAITS[trait][0]}」：{EFFECTS[trait]}。")
    template = TECHNIQUE_CATALOG.get(technique.id)
    if not template:
        from .content_registry import source_trait_note
        if note := source_trait_note("technique", technique.id):
            effects.append(note)
    effects.append(template.description if template else generated(technique))
    if technique.category=='spiritual' and technique.combat_effect and technique.combat_effect.get('version') in (1,2):
        effects.append('当前斗法费用按本书品阶与本人实际境界比较：低阶固定，同阶按原可用元力容量比例，越阶为比例加固定；原注解的容量百分比为同阶费率。功法升级逐步降低总费用，使用时依所列资格运转。')
    return ' '.join(effects)


def public_catalog_entry(row: dict[str, Any]) -> dict[str, Any]:
    """Refresh a cached listing's label without rerolling its offer or price."""
    result = dict(row)
    kind, identity = row.get('kind'), row.get('content_id')
    template = (TECHNIQUE_CATALOG.get(identity) if kind == 'technique' else
                ITEM_CATALOG.get(identity) if kind in {'item', 'puppet_material', 'talisman_material'} else None)
    if template is not None:
        old_name = str(row.get('name', ''))
        result['name'] = template.name
        if old_name and old_name != template.name and isinstance(row.get('description'), str):
            result['description'] = row['description'].replace(old_name, template.name)
        if kind == 'item':
            from .traits import ARTIFACT_TRAITS, TRAITS
            from .trait_repertoires import engraving_description
            engraving = engraving_description(identity)
            if engraving and engraving not in (result.get('description') or ''):
                result['description'] = (result.get('description') or template.description) + engraving
            if trait := ARTIFACT_TRAITS.get(identity):
                note = f"可参悟「{TRAITS[trait][0]}」。"
                if note not in (result.get('description') or ''):
                    result['description'] = (result.get('description') or template.description) + note
        if kind == 'technique' and (special := technique_special_effect(template)):
            result['description'] = special
    return result


def technique_manual_description(technique_name: str, level: int) -> str:
    if level >= TECHNIQUE_MAX_LEVEL:
        return f"可用于同名 Lv.{level} 功法的最终合参；此玉简已达最高等级，不能继续合成。"
    return (
        f"升级同名 Lv.{level} 功法时消耗一份；也可用两份同名同级玉简"
        f"合成一份 Lv.{level + 1} 玉简。"
    )


def _normalize_technique_manuals(player: Player) -> None:
    """Migrate legacy unlevelled manuals and merge equal ID/level stacks."""
    ordinary_items: list[Item] = []
    manuals: dict[tuple[str, int], Item] = {}
    known_names = {technique.id: technique.name for technique in player.known_techniques}
    for item in player.inventory:
        if not item.technique_id and not item.id.startswith(TECHNIQUE_MANUAL_PREFIX):
            ordinary_items.append(item)
            continue
        technique_id = str(item.technique_id or item.id.removeprefix(TECHNIQUE_MANUAL_PREFIX))
        parsed_level = 1
        if "::lv" in technique_id:
            technique_id, raw_level = technique_id.rsplit("::lv", 1)
            try:
                parsed_level = int(raw_level)
            except ValueError:
                parsed_level = 1
        manual_level = max(1, min(
            TECHNIQUE_MAX_LEVEL,
            int(item.technique_level if item.technique_level is not None else parsed_level),
        ))
        key = (technique_id, manual_level)
        if key in manuals:
            manuals[key].quantity += max(0, int(item.quantity))
            continue
        template = TECHNIQUE_CATALOG.get(technique_id)
        technique_name = template.name if template else known_names.get(technique_id) or item.name
        technique_name = technique_name.removeprefix("《").split("》", 1)[0]
        origin_realm_index = max(1, min(
            len(REALMS) - 1,
            int(item.technique_origin_realm_index or (template.grade if template else 1)),
        ))
        manuals[key] = Item(
            id=technique_manual_item_id(technique_id, manual_level),
            name=f"《{technique_name}》Lv.{manual_level} 传承玉简",
            quantity=max(0, int(item.quantity)),
            technique_id=technique_id,
            technique_level=manual_level,
            technique_origin_realm_index=origin_realm_index,
            description=(
                f"原初境界：{REALMS[origin_realm_index].name}（{origin_realm_index}阶）。"
                + technique_manual_description(technique_name, manual_level)
            ),
            tags=list(dict.fromkeys([*item.tags, "technique_manual"])),
        )
    player.inventory = ordinary_items + [item for item in manuals.values() if item.quantity > 0]


def technique_copy_count(player: Player, technique_id: str, level: int | None = None) -> int:
    _normalize_technique_manuals(player)
    return sum(
        max(0, int(item.quantity)) for item in player.inventory
        if item.technique_id == technique_id
        and (level is None or item.technique_level == int(level))
    )


def add_technique_copy(
    player: Player, technique: Technique, quantity: int = 1, *, level: int | None = None,
) -> None:
    quantity = max(0, int(quantity))
    if quantity <= 0:
        return
    _normalize_technique_manuals(player)
    manual_level = max(1, min(TECHNIQUE_MAX_LEVEL, int(level if level is not None else technique.level)))
    item_id = technique_manual_item_id(technique.id, manual_level)
    for item in player.inventory:
        if item.id == item_id:
            item.quantity += quantity
            item.technique_id = technique.id
            item.technique_level = manual_level
            return
    player.inventory.append(Item(
        id=item_id,
        name=f"《{technique.name}》Lv.{manual_level} 传承玉简",
        quantity=quantity,
        technique_id=technique.id,
        technique_level=manual_level,
        technique_origin_realm_index=max(1, min(len(REALMS) - 1, int(technique.grade))),
        description=(
            f"原初境界：{REALMS[max(1, min(len(REALMS) - 1, int(technique.grade)))].name}"
            f"（{max(1, min(len(REALMS) - 1, int(technique.grade)))}阶）。"
            + technique_manual_description(technique.name, manual_level)
        ),
        tags=["technique_manual"],
    ))


def acquire_technique(player: Player, technique: Technique) -> bool:
    """Learn the first copy and put every later copy in the ordinary inventory."""
    if any(known.id == technique.id for known in player.known_techniques):
        add_technique_copy(player, technique)
        return False
    return learn_technique(player, technique)


def upgrade_known_technique(player: Player, technique_id: str) -> int:
    if technique_id.endswith(':concordance') and not technique_id.startswith('dungeon:'):
        raise ValueError('合练功法须在道统界面消耗仙痕参悟，不使用玉简升级')
    known = next((entry for entry in player.known_techniques if entry.id == technique_id), None)
    if known is None:
        raise ValueError("你尚未掌握这部功法")
    if known.level >= TECHNIQUE_MAX_LEVEL:
        raise ValueError(f"《{known.name}》已经达到 Lv.{TECHNIQUE_MAX_LEVEL}")
    if reason := promotion_reason(player, technique_id, known.level + 1):
        raise ValueError(reason)
    if not remove_item(player, technique_manual_item_id(technique_id, known.level)):
        if not universal_manuals.supported(known) or not remove_item(player, universal_manuals.material(known), universal_manuals.cost(known)):
            raise ValueError(f"升级《{known.name}》需要同名 Lv.{known.level} 传承玉简 ×1，或 {known.grade}阶对应道途 Lv.{known.level} 万能玉简 ×1")
    new_level = known.level + 1
    equipped = [
        player.technique, player.support_technique, player.body_technique,
        player.divine_sense_technique, player.transformation_technique,
        *player.combat_techniques,
    ]
    for entry in [*player.known_techniques, *equipped]:
        if entry and entry.id == technique_id:
            entry.level = new_level
            evolve_technique(entry)
    settle_technique_trait(player, known)
    return new_level


def merge_technique_copies(player: Player, technique_id: str, level: int) -> int:
    """Combine two same-name, same-level manuals into one manual of the next level."""
    manual_level = int(level)
    if not 1 <= manual_level < TECHNIQUE_MAX_LEVEL:
        raise ValueError(f"只有 Lv.1–{TECHNIQUE_MAX_LEVEL - 1} 玉简可以继续合成")
    universal = universal_manuals.parse(technique_id)
    if universal:
        path, grade, stored_level = universal
        if stored_level != manual_level:
            raise ValueError('请选择与当前玉简等级一致的合成操作')
        if not remove_item(player, technique_id, 2):
            raise ValueError('合成需要两份同道途、同品阶、同等级的万能玉简')
        add_item(player, universal_manuals.identity(path, grade, manual_level + 1))
        return manual_level + 1
    known = next((entry for entry in player.known_techniques if entry.id == technique_id), None)
    template = known or TECHNIQUE_CATALOG.get(technique_id)
    if template is None:
        raise ValueError("未找到这部功法")
    item_id = technique_manual_item_id(technique_id, manual_level)
    if technique_copy_count(player, technique_id, manual_level) < 2:
        raise ValueError(f"合成需要两份《{template.name}》Lv.{manual_level} 传承玉简")
    remove_item(player, item_id)
    remove_item(player, item_id)
    add_technique_copy(player, template, level=manual_level + 1)
    return manual_level + 1


def ensure_technique_set(player: Player) -> None:
    """只迁移旧存档已有功法；新角色保持三个槽位为空。"""
    if player.technique and player.technique.opportunity_bonus <= 0:
        main = copy.deepcopy(TECHNIQUE_CATALOG["TECH_BASIC_QI"])
        main.path, main.element = player.technique.path, player.technique.element
        main.grade, main.level, main.name = player.technique.grade, player.technique.level, player.technique.name
        player.technique = main
    for index, item in enumerate(player.inventory):
        if item.id in ITEM_CATALOG:
            quantity = item.quantity
            player.inventory[index] = Item(**(ITEM_CATALOG[item.id].to_dict() | {"quantity": quantity}))
    _normalize_technique_manuals(player)
    equipped = [
        player.technique, player.support_technique, player.body_technique,
        player.divine_sense_technique, player.transformation_technique,
        *player.combat_techniques,
    ]
    all_techniques = [*equipped, *player.known_techniques]
    levels_by_id: dict[str, int] = {}
    for technique in all_techniques:
        if technique:
            technique.level = max(1, min(TECHNIQUE_MAX_LEVEL, int(technique.level)))
            levels_by_id[technique.id] = max(levels_by_id.get(technique.id, 1), technique.level)
    for technique in all_techniques:
        if technique and not technique.combat_requirements and technique.id in TECHNIQUE_CATALOG:
            technique.combat_requirements = copy.deepcopy(TECHNIQUE_CATALOG[technique.id].combat_requirements)
        if technique and technique.id in TECHNIQUE_CATALOG:
            technique.name = TECHNIQUE_CATALOG[technique.id].name
            technique.growth_preference = TECHNIQUE_CATALOG[technique.id].growth_preference
            technique.required_affinities = list(TECHNIQUE_CATALOG[technique.id].required_affinities)
            if technique.id == "TECH_COMMON_GUI":
                technique.combat_bonus = 5000
            technique.required_body_training = int(TECHNIQUE_CATALOG[technique.id].required_body_training)
            technique.possession_limit_bonus = int(TECHNIQUE_CATALOG[technique.id].possession_limit_bonus)
            technique.ignore_possession_limit = bool(TECHNIQUE_CATALOG[technique.id].ignore_possession_limit)
        if technique:
            technique.level = levels_by_id[technique.id]
            evolve_technique(technique)
    for technique in equipped:
        if technique and all(known.id != technique.id for known in player.known_techniques):
            learn_technique(player, technique)
    ensure_transformation_state(player)


def settle_technique_trait(player, known):
    """Settle once per source, including books first learned above their threshold."""
    from .content_registry import source_trait
    from .traits import mastery, MASTERY
    record = player.setdefault("trait_state", {}) if isinstance(player, dict) else player.trait_state
    if known.id in record.get("mastery", {}):
        return False
    if known.id in MASTERY:
        return known.level == TECHNIQUE_MAX_LEVEL and mastery(player, known.id)
    recipe = source_trait("technique", known.id)
    if recipe and known.level >= recipe.threshold:
        record.setdefault("mastery", {})[known.id] = recipe.key
        return mastery(player, known.id)
    return False


def learn_technique(player: Player, technique: Technique) -> bool:
    if any(known.id == technique.id for known in player.known_techniques):
        return False
    player.known_techniques.append(copy.deepcopy(technique))
    settle_technique_trait(player, technique)
    return True


def assign_technique(player: Player, technique: Technique, slot: str) -> None:
    if not technique.active_in(player.world):
        raise ValueError("此道统功法只在仙界生效")
    if technique.doctrine_id and player.realm_index < technique.grade:
        raise ValueError("境界尚不足以配置此道统功法")
    known = next((entry for entry in player.known_techniques if entry.id == technique.id), None)
    if known is not None:
        technique.level = max(technique.level, known.level)
        evolve_technique(technique)
    validate_technique(technique)
    from .technique_evolution import FROST, WIND
    if technique.id in {FROST,WIND} and player.realm_index<technique.grade:
        raise ValueError('境界不足以配置此功法')
    if player.path == "monster" and (slot == "transformation" or technique.category == "transformation"):
        raise ValueError("妖修以血脉本体进化，不能修炼或配置变化术")
    if technique.requires_immortal_power and not player.immortal_power_converted:
        raise ValueError("尚未完成仙灵力转化，无法配置仙家功法")
    if not can_player_practice_technique(player, technique):
        raise ValueError("灵根属性与功法不合")
    if player.body_training < int(technique.required_body_training):
        raise ValueError(f"肉身不足：配置《{technique.name}》需要炼体{technique.required_body_training}层")
    if slot == "combat" and technique.category != "spiritual":
        specialty = {"body":"炼体", "divine_sense":"神识", "transformation":"变身"}[technique.category]
        raise ValueError(f"请将{specialty}功法配置至{specialty}栏")
    if slot == "body":
        if technique.category != "body":
            raise ValueError("只有炼体功法可以放入炼体槽位")
        player.body_technique = technique
    elif slot == "divine_sense":
        if technique.category != "divine_sense":
            raise ValueError("只有神识功法可以放入神识槽位")
        player.divine_sense_technique = technique
    elif slot == "transformation":
        if technique.category != "transformation":
            raise ValueError("只有变身功法可以放入变身槽位")
        equip_transformation_technique(player, technique)
    elif technique.category in {"body", "divine_sense", "transformation"} and slot != "combat":
        raise ValueError("专属功法只能配置在对应专属槽位")
    elif slot == "main":
        player.technique = technique
    elif slot == "support":
        player.support_technique = technique
    elif slot == "combat":
        if not combat_requirement_met(technique.combat_requirements, qi_levels(player)):
            raise ValueError(f"气等级不足：需要{combat_requirement_display(technique.combat_requirements)}")
        if all(entry.id != technique.id for entry in player.combat_techniques):
            player.combat_techniques.append(technique)
    else:
        raise ValueError("未知功法槽位")
    learn_technique(player, technique)


def realm(player: Player) -> RealmDef:
    return REALMS[player.realm_index]


def stage_name(player: Player) -> str:
    current = realm(player)
    if current.id == "mortal":
        return current.name
    if player.world == "asura" and player.realm_index >= 9:
        name = WORLD_SYSTEMS.get("demonic_cultivation", {}).get("realm_names", {}).get(
            str(player.realm_index), current.name,
        )
        stage = "初期" if player.layer <= 3 else "中期" if player.layer <= 6 else "后期"
        return f"{name}{stage}·{player.layer}层"
    if current.layers == 1:
        return current.name
    if player.path == "demonic":
        name = WORLD_SYSTEMS.get("demonic_cultivation", {}).get("realm_names", {}).get(
            str(player.realm_index), current.name,
        )
        if player.realm_index == 1:
            return f"{name}{player.layer}层"
        stage = "初期" if player.layer <= 3 else "中期" if player.layer <= 6 else "后期"
        return f"{name}{stage}·{player.layer}层"
    if current.id == "qi":
        return f"{current.name}{player.layer}层"
    stage = "初期" if player.layer <= 3 else "中期" if player.layer <= 6 else "后期"
    return f"{current.name}{stage}·{player.layer}层"


def breakthrough_opportunity_required(player: Player) -> int:
    """Quote the actual breakthrough fee without changing proportional rewards."""
    from .system.asura import active as asura_active
    from .cultivation_costs import breakthrough_cost
    return breakthrough_cost(player, upper_cultivation=(player.world == 'celestial' or asura_active(player)))


def resonant_relic(items):
    """Use the same priority for inventory items and family gift records."""
    from .combat_attributes import read
    relics = (item for item in items if 'dungeon_relic' in read(item, 'tags', ()))
    return max(relics, key=lambda item: (
        read(item, 'combat_bonus', read(item, 'power', 0)), read(item, 'hp_bonus', 0),
        read(item, 'mp_bonus', 0), read(item, 'id')), default=None)


def passive_inventory(player: Player):
    """Ordinary item rules are unchanged; expedition relics share one resonance."""
    selected = resonant_relic(i for i in player.inventory if i.quantity > 0)
    return [i for i in player.inventory if 'dungeon_relic' not in i.tags]+([selected] if selected else [])


def passive_quantity(item):
    return min(1,item.quantity) if 'dungeon_relic' in item.tags else item.quantity


def raw_external_hp_bonus(player: Player) -> float:
    from .system.crafted_artifact_rules import crafted_artifact_bonuses
    reference = intrinsic_hp_reference(player)
    support_bonus = 0.0
    if (player.support_technique and player.support_technique.active_in(player.world)
            and can_player_practice_technique(player, player.support_technique)):
        support_bonus = (
            player.support_technique.hp_bonus * technique_scale(player.support_technique, "hp_bonus")
            * (1 + max(0.0, float(player.sage_effects.get("technique_learning_multiplier", 0.0))))
        )
    return (
        reference * support_bonus
        + sum(i.hp_bonus * passive_quantity(i) for i in passive_inventory(player))
        + player.faction_hp_bonus
        + player.natal_artifact_hp_bonus
        + ghost_external_hp_bonus(player)
        + crafted_artifact_bonuses(player)["max_hp"]
    )


def max_hp(player: Player) -> int:
    return round(effective_intrinsic_hp(player) + raw_external_hp_bonus(player) * hp_carry_ratio(player))


def raw_external_mp_bonus(player: Player) -> float:
    from .system.crafted_artifact_rules import crafted_artifact_bonuses
    reference = intrinsic_mp_reference(player)
    support_bonus = 0.0
    if (player.support_technique and player.support_technique.active_in(player.world)
            and can_player_practice_technique(player, player.support_technique)):
        support_bonus = (
            player.support_technique.mp_bonus * technique_scale(player.support_technique, "mp_bonus")
            * (1 + max(0.0, float(player.sage_effects.get("technique_learning_multiplier", 0.0))))
        )
    return (
        reference * support_bonus
        + sum(i.mp_bonus * passive_quantity(i) for i in passive_inventory(player))
        + player.faction_mp_bonus
        + player.natal_artifact_mp_bonus
        + ghost_external_mp_bonus(player)
        + crafted_artifact_bonuses(player)["max_mp"]
    )


def spirit_root_mana_multiplier(player: Player) -> float:
    """Translate root quality into both mana capacity and combat endurance.

    Cultivation speed already uses the raw root efficiency.  Mana needs a
    steeper curve so poor roots remain a noticeable combat constraint while
    rare roots gain a real, but bounded, advantage.
    """
    efficiency = max(0.0, float(root_definition(player.spirit_root).get("efficiency", 0.0)))
    return round(max(0.40, min(1.65, 0.12 + efficiency * 0.76)), 4)


def combat_root_mana_cost_multiplier(
    player: Player, opponent_realm_index: int, opponent_layer: int = 1,
) -> float:
    """Return realm-aware mana cost pressure from the player's spirit root.

    Root quality is most visible between cultivators in the same cultivation
    stage.  A small-stage gap already lets realm pressure replace part of that
    effect; major-realm gaps rapidly make root differences irrelevant.
    """
    raw = 1.0 / spirit_root_mana_multiplier(player)
    opponent_realm = max(0, min(int(opponent_realm_index), len(REALMS) - 1))
    realm_gap = abs(int(player.realm_index) - opponent_realm)
    if realm_gap >= 2:
        return 1.0
    elif realm_gap == 1:
        return round(max(0.98, min(1.02, raw)), 4)
    else:
        definition = REALMS[int(player.realm_index)]

        def small_stage(layer: int) -> int:
            bounded = max(1, min(int(layer), int(definition.layers)))
            if int(definition.layers) <= 1:
                return 0
            if int(definition.layers) >= 12:
                return 0 if bounded <= 4 else 1 if bounded <= 9 else 2
            return 0 if bounded <= 3 else 1 if bounded <= 6 else 2

        stage_gap = abs(small_stage(player.layer) - small_stage(opponent_layer))
        if stage_gap == 0:
            return round(max(0.60, min(1.80, raw)), 4)
        if stage_gap == 1:
            faded = 1.0 + (raw - 1.0) * 0.35
            return round(max(0.88, min(1.15, faded)), 4)
        faded = 1.0 + (raw - 1.0) * 0.12
        return round(max(0.96, min(1.05, faded)), 4)


def max_mp(player: Player) -> int:
    mana = effective_intrinsic_mp(player) + raw_external_mp_bonus(player) * mp_carry_ratio(player)
    return max(1, round(mana * spirit_root_mana_multiplier(player)))


def body_combat_power(player: Player) -> float:
    """Ordinary body cultivation contributes 80% of its matching realm standard."""
    from .cultivation_coordinates import STARTS, describe
    rank = max(0, min(100, int(player.body_training)))
    coordinate = describe(rank)
    index = coordinate['realm_index']
    if index == 0:
        return rank * 8.0
    width = STARTS[index + 1] - STARTS[index]
    layers = 13 if index == 1 else 9
    layer = min(layers, 1 + (rank - STARTS[index]) * layers // width)
    return round(expected_combat_power(index, layer) * 0.8, 1)


def combat_power(player: Player) -> float:
    from .system.crafted_artifact_rules import effective_artifact_combat_bonus
    current = realm(player)
    hp_ratio = max(0.0, min(1.0, player.hp / max(1.0, max_hp(player))))
    mp_ratio = max(0.0, min(1.0, player.mp / max(1.0, max_mp(player))))
    status = 0.35 + 0.40 * hp_ratio + 0.25 * mp_ratio
    layer_factor = 1 + 0.08 * (player.layer - 1)
    progress = min(1.5, player.opportunity / max(1, opportunity_required(player)))
    item_power = sum(item.combat_bonus * passive_quantity(item) for item in passive_inventory(player))
    current_qi_levels = qi_levels(player)
    technique_power = sum(
        entry.combat_bonus * technique_scale(entry)
        * (1 + max(0.0, float(player.sage_effects.get("technique_learning_multiplier", 0.0))))
        for entry in player.combat_techniques
        if entry.category == "spiritual" and combat_requirement_met(entry.combat_requirements, current_qi_levels)
        and can_player_practice_technique(player, entry)
        and entry.active_in(player.world)
        and (not entry.requires_immortal_power or player.immortal_power_converted)
    )
    comprehensive = current.base_power * layer_factor * status + current.base_power * progress * 0.15 + item_power + body_combat_power(player) * (0.35 + 0.65 * hp_ratio)
    total = (
        comprehensive + technique_power + player.faction_combat_bonus
        + player.outer_king_fixed_combat_power
        + effective_artifact_combat_bonus(player)
        + player.quick_start_base_combat_power * standard_combat_power_dlc_bonus()
    )
    if any(item.plant_id == "golden_thunder_bamboo" and int(item.plant_years or 0) >= 10000 for item in player.inventory):
        total *= 1.01
    total *= 1.0 + max(0.0, float(player.sage_effects.get("combat_multiplier", 0.0)))
    from .system.asura import inherited_power
    from .soul_rules import wandering
    return round((total + inherited_power(player)) * (.35 if wandering(player) else 1.), 1)


def recommended_combat_power(realm_index: int, layer: int) -> float:
    """返回角色面板使用的同一套境界战力基准。"""
    return expected_combat_power(realm_index, layer)


def combat_power_assessment(player: Player) -> str:
    expected = recommended_combat_power(player.realm_index, player.layer)
    return combat_power_assessment_value(combat_power(player), expected)


def combat_power_assessment_value(actual: float, expected: float) -> str:
    ratio = float(actual) / max(1.0, float(expected))
    if ratio < 0.5:
        return "你的战力养成严重不足，尚未形成当前境界应有的护道体系"
    if ratio < 0.8:
        return "你的战力明显低于当前境界推荐线"
    if ratio < 1.0:
        return "你的战力已经接近当前境界推荐线"
    if ratio == 1.0:
        return "你的战斗力恰好达到当前境界的推荐水准"
    if ratio <= 1.25:
        return "你的完整养成略高于当前境界推荐线"
    if ratio <= 1.7:
        return "你的战力体系已经明显超过当前境界推荐线"
    return "你的额外资产与特殊体系令战力远超当前境界推荐线"


def has_living_master(player: Player) -> bool:
    """A deceased mentor remains in the record, but no longer blocks new mentorship."""
    return bool(player.master and player.master.get("alive", True))


def effective_karma(player: Player, context: str = "general") -> float:
    projected = modifier(player, "karma", None, context=context)
    if projected is not None:
        return float(projected)
    if player.path == "demonic":
        return 0.0
    if player.technique:
        value = (
            max(0.0, player.karma) * KARMA_FACTORS[player.technique.path]
            * effective_technique_karma_multiplier(player.technique)
        )
    else:
        value = max(0.0, player.karma)
    return value * max(0.0, 1.0 - float(player.sage_effects.get("karma_effect_reduction", 0.0)))


def effective_sha_qi(player: Player, context: str = "general") -> float:
    return projected_resource(player, "sha_qi", context)


def effective_infamy(player: Player) -> float:
    return projected_resource(player, "infamy")


def negative_event_multiplier(player: Player) -> float:
    return 1 + (effective_karma(player) / 100) ** 2 * 2


def qi_environment_multiplier(concentration: float) -> float:
    """把非负气浓度映射到 [0.25, 1.75) 的边际递减修炼倍率。"""
    concentration = float(concentration)
    if concentration < 0:
        raise ValueError("气浓度不得为负")
    return 0.25 + 1.5 * concentration / (concentration + 1)


def world_qi_concentrations(world: str) -> dict[str, float]:
    profile = WORLD_SYSTEMS.get("world_profiles", {}).get(world, {})
    configured = profile.get("qi_concentrations", {})
    return {source: max(0.0, float(configured.get(source, 0.0))) for source in QI_SOURCE_NAMES}


def technique_environment_multiplier(
    technique: Technique, world: str, concentrations: dict[str, float] | None = None,
) -> float:
    """按功法内部源权重求环境倍率；多源收益不会直接相加。"""
    if not technique.active_in(world):
        return 0.0
    if (
        not technique.sources
        or set(technique.sources) - set(QI_SOURCE_NAMES)
        or any(weight <= 0 for weight in technique.sources.values())
        or not math.isclose(sum(technique.sources.values()), 1.0, abs_tol=1e-9)
    ):
        raise ValueError("功法的先天源配置不合法")
    if concentrations is None:
        concentrations = world_qi_concentrations(world)
    return sum(
        weight * qi_environment_multiplier(concentrations[source])
        for source, weight in technique.sources.items()
    )


def divine_sense_level_threshold(level: int) -> float:
    level = max(0, int(level))
    base = float(WORLD_SYSTEMS.get("demonic_cultivation", {}).get("divine_sense_experience_base", 20))
    return base * level * level


def divine_sense_level(player: Player) -> int:
    return max(0, int(player.divine_sense_rank))


def divine_sense_breakthrough_cost(player: Player) -> float:
    level = divine_sense_level(player)
    from .system.technique_secret_rules import bonus as secret_bonus
    return (divine_sense_level_threshold(level + 1) - divine_sense_level_threshold(level)) * (1-secret_bonus(player,'sense_discount'))


def puppet_capacity(player: Player) -> int:
    level = divine_sense_level(player)
    # 魔修开局必须至少能控制一具傀儡；此后每完整跨过三个神识等级才增加一栏。
    return max(1, (level + 2) // 3)


def grant_qi_experience(
    player: Player, opportunity_gain: float, location_efficiencies: dict[str, float],
) -> dict[str, float]:
    """主修与辅修各自按源权重吸收气经验，战斗/炼体槽不参与。"""
    from .building_rules import qi_multiplier
    cave_multiplier = qi_multiplier(player)
    gains = {source: 0.0 for source in QI_SOURCE_NAMES}
    if opportunity_gain <= 0:
        return gains
    for technique in (player.technique, player.support_technique):
        if technique is None:
            continue
        for source, weight in technique.sources.items():
            gained = float(opportunity_gain) * weight * max(0.0, float(location_efficiencies.get(source, 0.0))) * cave_multiplier
            from .cultivation_experience import grant_qi_mastery
            grant_qi_mastery(player, source, gained)
            gains[source] += gained
    return gains


def opportunity_multiplier(
    player: Player, concentrations: dict[str, float] | None = None,
    *, allow_untrained: bool = False,
) -> float:
    """原有效率保持独立，最后仅为当前主修乘上所在界面的气环境倍率。"""
    from .soul_rules import wandering
    if player.nascent_state.get('stagnant'):
        return 0.
    root_efficiency = root_definition(player.spirit_root)["efficiency"]
    if (player.technique is None and not allow_untrained
            or player.technique is not None and not can_player_practice_technique(player, player.technique)):
        return 0.0
    main_bonus = (
        player.technique.opportunity_bonus * technique_scale(player.technique, "opportunity_bonus")
        * (1 + max(0.0, float(player.sage_effects.get("technique_learning_multiplier", 0.0))))
    ) if player.technique else 0.0
    from .system.crafted_artifact_rules import crafted_artifact_bonuses
    item_bonus = (
        sum(item.opportunity_bonus * item.quantity for item in player.inventory if 'dungeon_restorative' not in item.tags)
        + player.natal_artifact_opportunity_bonus
        + crafted_artifact_bonuses(player)["opportunity_efficiency"]
    )
    inner_multiplier = (1 + main_bonus) * (1 + item_bonus)
    return (
        root_efficiency * inner_multiplier
        * (technique_environment_multiplier(player.technique, player.world, concentrations) if player.technique else 1.0)
        * ghost_opportunity_multiplier(player)
        * modifier(player, "opportunity_efficiency", 1.0)
        * (1 + max(0.0, float(player.sage_effects.get("opportunity_multiplier", 0.0))))
        * (0.8 if player.concubine_status else 1.0)
        * (1.25 if wandering(player) else 1.0)
    )


from .technique_affinity import (root_definition, root_elements, can_practice_technique,
    player_affinities, _affinities_allow_technique, can_player_practice_technique)


def technique_affinity_display(technique: Technique) -> str:
    if len(technique.required_affinities) > 1:
        return "、".join(TECHNIQUE_ELEMENT_NAMES[root] for root in technique.required_affinities) + "（须全部具备）"
    return TECHNIQUE_ELEMENT_NAMES[technique.element]


def roll_lifespan(player: Player, rng: random.Random) -> int | None:
    span = realm(player).lifespan
    if span is None:
        if player.path == "monster":
            player.monster_lifespan_scaled = True
        return None
    multiplier = int(WORLD_SYSTEMS.get("monster_cultivation", {}).get("lifespan_multiplier", 3)) if player.path == "monster" else 1
    if player.path == "monster":
        player.monster_lifespan_scaled = True
    return rng.randint(*span) * multiplier


def add_item(player: Player, item_id: str | Item, quantity: int = 1) -> None:
    instance = item_id if isinstance(item_id, Item) else None
    if instance is not None:
        item_id = instance.id
    if item_id == 'immortal_trace':
        player.immortal_traces += max(0, int(quantity))
        return
    for item in player.inventory:
        if item.id == item_id:
            item.quantity += quantity
            return
    source = instance if instance is not None else ITEM_CATALOG[item_id]
    player.inventory.append(Item(**source.to_dict() | {"quantity": quantity}))


def remove_item(player: Player, item_id: str, quantity: int = 1) -> bool:
    for item in player.inventory:
        if item.id == item_id and item.quantity >= quantity:
            item.quantity -= quantity
            if item.quantity == 0:
                player.inventory.remove(item)
                if player.ghost_attachment and player.ghost_attachment.get('item_id') == item.id:
                    reconcile_ghost_attachment(player)
            return True
    # A refined equipment instance keeps its original item type, but costs
    # still consume actual units. Ordinary successful removals stay above.
    matching=[i for i in player.inventory if i.id==item_id or i.artifact_origin_id==item_id]
    if not any(i.artifact_origin_id==item_id for i in matching) or sum(i.quantity for i in matching)<quantity:
        return False
    remaining=quantity
    for item in matching:
        amount=min(item.quantity,remaining);item.quantity-=amount;remaining-=amount
        if item.quantity==0:
            player.inventory.remove(item)
            if player.ghost_attachment and player.ghost_attachment.get('item_id')==item.id:
                reconcile_ghost_attachment(player)
        if remaining==0:return True
    return False


def has_item(player: Player, item_id: str, quantity: int = 1) -> bool:
    total=0
    for item in player.inventory:
        if item.id==item_id or item.artifact_origin_id==item_id:
            total+=item.quantity
            if total>=quantity:return True
    return False


def intrinsic_resource_breakdown(player: Player) -> dict[str, Any]:
    result = {}
    for key, maximum, intrinsic in (
        ('hp', max_hp(player), effective_intrinsic_hp(player)),
        ('mp', max_mp(player), effective_intrinsic_mp(player) * spirit_root_mana_multiplier(player)),
    ):
        capacity = min(maximum, max(0.0, intrinsic))
        ratio = min(1.0, max(0.0, getattr(player, key) / max(1, maximum)))
        result[key] = {'maximum': capacity, 'current': capacity * ratio,
                       'share': capacity / max(1, maximum)}
    return result


def public_player(player: Player) -> dict[str, Any]:
    ensure_technique_set(player)
    data = player.to_dict()
    from .traits import public as public_traits
    data["traits"] = public_traits(player)
    from .reputation import assess
    data["renown"] = player.renown
    data["renown_breakdown"] = assess(player)
    data.pop("renown_records", None)
    from .character_skins import appearance as skin_appearance, public as public_skins
    appearance = skin_appearance(player)
    data['visual_actor'] = appearance['static'] if appearance else None
    data['character_skins'] = public_skins(player)
    from .system.divine_lights import visual_lights
    data['visual_lights'] = visual_lights(player, player=True)
    data["world_age"] = player.age
    data["age"] = current_body_age(player)
    data.pop("ghost_core_state", None)
    # Adaptation counters are deliberately hidden: the player sees acquired
    # life experiences, never another bar to grind.
    data.pop("monster_adaptation_progress", None)
    data.pop("monster_lifespan_scaled", None)
    # 心魔是规则层状态，普通界面不可见；引擎仅在 Debug 投影中显式加入。
    data.pop("heart_demon", None)
    concentrations = world_qi_concentrations(player.world)
    current_qi_levels = qi_levels(player)
    conversion_config = WORLD_SYSTEMS.get("immortal_power_conversion", {})
    conversion_total = max(1, int(conversion_config.get("stages", 5)))
    conversion_stage = conversion_total if player.immortal_power_converted else min(
        conversion_total, max(0, player.immortal_conversion_stage),
    )
    conversion_unit_years = max(1, int(conversion_config.get("time_unit_years", 100)))
    conversion_min_gap = max(1, int(conversion_config.get("min_gap_units", 10)))
    elapsed_conversion_units = (
        max(0, (player.age - player.immortal_conversion_last_age) // conversion_unit_years)
        if player.immortal_conversion_last_age is not None else 0
    )
    current_conversion_chance = (
        min(0.98, float(conversion_config.get("base_chance", 0.10))
            + float(conversion_config.get("chance_per_unit", 0.02)) * (elapsed_conversion_units - conversion_min_gap))
        if elapsed_conversion_units >= conversion_min_gap and not player.immortal_power_converted else 0.0
    )
    uses_immortal_resource = (WORLD_SYSTEMS['world_profiles'].get(player.world, {}).get('tier', 1) >= 3
                              and (player.world == 'celestial' or player.immortal_power_converted))
    native_energy = WORLD_SYSTEMS.get('upper_voisinages', {}).get('worlds', {}).get(player.world) if player.realm_index >= 9 else None

    def public_technique(technique: Technique | None, environment_active: bool) -> dict[str, Any] | None:
        if technique is None:
            return None
        from .combat_attributes import label
        from .traits import MASTERY, definition, grant
        from .content_registry import source_trait
        result = dict(technique.__dict__)
        result["damage_display"] = label(technique.damage_profile)
        trait = MASTERY.get(technique.id)
        threshold = TECHNIQUE_MAX_LEVEL
        if not trait and (recipe := source_trait("technique", technique.id)):
            trait, threshold = recipe.key, recipe.threshold
        if trait and technique.level + 1 == threshold:
            preview = copy.deepcopy(player.trait_state)
            allowed = grant(preview, trait, technique.id)
            displaced = set(player.trait_state.get("owned", {})) - preview["owned"].keys()
            result["mastery_preview"] = f"Lv.{threshold} " + ("可凝成" if allowed else "因冲突无法凝成") + definition(trait)[0]
            if displaced:
                result["mastery_preview"] += "，覆盖" + "、".join(definition(k)[0] for k in sorted(displaced))
        result['affinity_requirement_display'] = technique_affinity_display(technique)
        result['root_requirement_met'] = can_player_practice_technique(player, technique)
        result['special_effect_description'] = technique_special_effect(technique)
        result['description'] = result['special_effect_description']
        level_multiplier = technique.level_multiplier
        effect_multiplier = technique_scale(technique)
        for field_name in (
            "opportunity_bonus", "hp_bonus", "mp_bonus", "combat_bonus", "divine_sense_bonus",
        ):
            base_value = float(getattr(technique, field_name))
            result[f"base_{field_name}"] = base_value
            result[field_name] = base_value * technique_scale(technique, field_name)
        result["base_body_breakthrough_bonus"] = float(technique.body_breakthrough_bonus)
        result["body_breakthrough_bonus"] = float(technique.body_breakthrough_bonus) * technique.stat_multiplier("body_breakthrough_bonus")
        capacity, space = transformation_technique_limits(technique)
        result["base_transformation_capacity"] = technique.transformation_capacity
        result["base_transformation_space"] = technique.transformation_space
        result["transformation_capacity"] = capacity
        result["transformation_space"] = space
        if technique.level < TECHNIQUE_MAX_LEVEL:
            next_level = copy.copy(technique)
            next_level.level += 1
            evolve_technique(next_level)
            result["next_level_gains"] = {
                key: float(getattr(technique, key)) * (technique_scale(next_level, key) - technique_scale(technique, key))
                for key in ("opportunity_bonus", "hp_bonus", "mp_bonus", "combat_bonus", "divine_sense_bonus")
            }
            result["next_level_gains"]["body_breakthrough_bonus"] = technique.body_breakthrough_bonus * (
                next_level.stat_multiplier("body_breakthrough_bonus") - technique.stat_multiplier("body_breakthrough_bonus"))
            next_capacity, next_space = transformation_technique_limits(next_level)
            result["next_level_gains"].update(transformation_capacity=next_capacity-capacity,
                                              transformation_space=next_space-space)
        result.update(
            growth_name=technique.growth_name,
            growth_multipliers={key: technique.stat_multiplier(key) for key in ("opportunity_bonus", "hp_bonus", "mp_bonus", "combat_bonus", "divine_sense_bonus", "body_breakthrough_bonus", "transformation_capacity")},
            level_multiplier=level_multiplier,
            effect_multiplier=effect_multiplier,
            max_level=TECHNIQUE_MAX_LEVEL,
            upgrade_copies=technique_copy_count(player, technique.id, technique.level),
            universal_copies=universal_manuals.count(player, technique),
            universal_cost=universal_manuals.cost(technique),
            universal_name=(universal_manuals.name(technique.path, technique.grade, technique.level) if universal_manuals.supported(technique) else "对应道途玉简"),
            manuals_by_level=[
                {"level": level, "quantity": quantity}
                for level in range(1, TECHNIQUE_MAX_LEVEL + 1)
                if (quantity := technique_copy_count(player, technique.id, level)) > 0
            ],
            can_upgrade=(
                technique.level < TECHNIQUE_MAX_LEVEL
                and not promotion_reason(player, technique.id, technique.level + 1)
                and (not technique.id.endswith(':concordance') or technique.id.startswith('dungeon:'))
                and (technique_copy_count(player, technique.id, technique.level) > 0
                     or (universal_manuals.supported(technique) and universal_manuals.count(player, technique) >= universal_manuals.cost(technique)))
            ),
            effective_karma_multiplier=effective_technique_karma_multiplier(technique),
            doctrine_fusion=technique.id.endswith(':concordance') and not technique.id.startswith('dungeon:'),
            source_names=[QI_SOURCE_NAMES[source] for source in technique.sources],
            source_display="、".join(
                QI_SOURCE_NAMES[source] + (f" {weight:.0%}" if len(technique.sources) > 1 else "")
                for source, weight in technique.sources.items()
            ),
            environment_active=environment_active,
            environment_multiplier=(
                round(technique_environment_multiplier(technique, player.world), 4)
                if environment_active else None
            ),
            combat_requirement_display=combat_requirement_display(technique.combat_requirements),
            combat_requirement_met=combat_requirement_met(technique.combat_requirements, current_qi_levels),
            immortal_power_met=(not technique.requires_immortal_power or player.immortal_power_converted),
            body_requirement_met=player.body_training >= int(technique.required_body_training),
        )
        return result

    data.update(
        gender_name="女" if player.gender == "female" else "男",
        realm_id=realm(player).id,
        realm_name=stage_name(player),
        opportunity_required=opportunity_required(player),
        opportunity_unbounded=opportunity_unbounded(player),
        cultivation_ranks=public_ranks(player, player=True),
        intrinsic_resources=intrinsic_resource_breakdown(player),
        max_hp=max_hp(player),
        max_mp=max_mp(player),
        combat_power=combat_power(player),
        expected_combat_power=recommended_combat_power(player.realm_index, player.layer),
        npc_expected_combat_power=expected_combat_power(player.realm_index, player.layer),
        combat_power_assessment=combat_power_assessment(player),
        effective_karma=round(effective_karma(player), 1),
        karma_factor=(
            0.0 if player.path == "demonic" else
            (KARMA_FACTORS[player.technique.path] * effective_technique_karma_multiplier(player.technique))
            * max(0.0, 1.0 - float(player.sage_effects.get("karma_effect_reduction", 0.0)))
            if player.technique else 1.0
        ),
        path_name=PATH_NAMES[player.path],
        spirit_root_name=root_definition(player.spirit_root)["name"],
        spirit_root_tier=root_definition(player.spirit_root)["tier"],
        spirit_root_efficiency=root_definition(player.spirit_root)["efficiency"],
        spirit_root_mana_multiplier=spirit_root_mana_multiplier(player),
        cultivation_efficiency=round(opportunity_multiplier(player), 4),
        qi_mastery=[
            {
                "source": source,
                "name": QI_NAMES[source],
                "level": current_qi_levels[source],
                "experience": round(player.qi_experience.get(source, 0.0), 2),
                "level_experience": round(
                    player.qi_experience.get(source, 0.0) - qi_level_threshold(current_qi_levels[source]), 2,
                ),
                "next_level_experience": round(
                    qi_level_threshold(current_qi_levels[source] + 1) - qi_level_threshold(current_qi_levels[source]), 2,
                ),
            }
            for source in QI_SOURCE_NAMES
        ],
        qi_environment={
            "concentrations": concentrations,
            "display": [
                {"source": source, "name": name.removesuffix("源") + "气", "concentration": concentrations[source]}
                for source, name in QI_SOURCE_NAMES.items()
            ],
            "main_multiplier": (
                round(technique_environment_multiplier(player.technique, player.world), 4)
                if player.technique else None
            ),
            "body_multiplier": (
                round(technique_environment_multiplier(player.body_technique, player.world), 4)
                if player.body_technique else None
            ),
            "divine_sense_multiplier": (
                round(technique_environment_multiplier(player.divine_sense_technique, player.world), 4)
                if player.divine_sense_technique else None
            ),
        },
        spirit_root_elements=[AFFINITY_NAMES[element] for element in player_affinities(player)],
        additional_root_names=[AFFINITY_NAMES[element] for element in player.additional_roots],
        world_name=WORLD_SYSTEMS["world_names"].get(player.world, player.world),
        resource_name=native_energy['energy'] if native_energy else "仙灵力" if uses_immortal_resource else "MP",
        resource_kind=player.world if native_energy else "immortal" if uses_immortal_resource else "mana",
        immortal_power={
            "visible": player.world == "celestial",
            "converted": player.immortal_power_converted,
            "conversion_stage": conversion_stage,
            "conversion_total": conversion_total,
            "usable_ratio": round(conversion_stage / conversion_total, 4),
            "usable_max": round(max_mp(player) * conversion_stage / conversion_total, 2),
            "elapsed_units": elapsed_conversion_units,
            "minimum_gap_units": conversion_min_gap,
            "wait_units_remaining": max(0, conversion_min_gap - elapsed_conversion_units),
            "current_trigger_chance": round(current_conversion_chance, 4),
        },
        race_name=RACE_DEFINITIONS.get(player.race, {"name": player.race})["name"],
        lineage_race_name=RACE_DEFINITIONS.get(player.lineage_race or player.race, {"name":player.lineage_race or player.race})["name"],
        allegiance_race_name=RACE_DEFINITIONS.get(player.allegiance_race or player.lineage_race or player.race, {"name":player.allegiance_race or player.lineage_race or player.race})["name"],
        time_unit_years=int(WORLD_SYSTEMS["time_units"][str(player.realm_index)]),
        spirit_root_display=(
            root_definition(player.spirit_root)["name"]
            + (" · 后天补全：" + "、".join(AFFINITY_NAMES[element] for element in player.additional_roots)
               if player.additional_roots else "")
        ),
        technique_element_name=technique_affinity_display(player.technique) if player.technique else None,
        technique_slots={
            "main": public_technique(player.technique, True),
            "support": public_technique(player.support_technique, True),
            "body": public_technique(player.body_technique, True),
            "divine_sense": public_technique(player.divine_sense_technique, True),
            "transformation": public_technique(player.transformation_technique, False),
            "combat": [public_technique(technique, False) for technique in player.combat_techniques if technique.category == "spiritual"],
        },
        known_techniques=[
            public_technique(technique, False) | {
                "element_name": technique_affinity_display(technique),
                "compatible": (
                    can_player_practice_technique(player, technique)
                    and (not technique.requires_immortal_power or player.immortal_power_converted)
                    and player.body_training >= int(technique.required_body_training)
                ),
                "category_name": (
                    "炼体" if technique.category == "body" else
                    "神识" if technique.category == "divine_sense" else
                    "变身" if technique.category == "transformation" else "修仙"
                ),
            }
            for technique in player.known_techniques
        ],
        divine_sense={
            "level": divine_sense_level(player),
            "experience": round(player.divine_sense_experience, 2),
            "level_experience": round(player.divine_sense_experience, 2),
            "next_level_experience": round(divine_sense_breakthrough_cost(player), 2),
            "breakthrough_ready": player.divine_sense_experience >= divine_sense_breakthrough_cost(player),
            "capacity": puppet_capacity(player),
            "used": len(player.puppets),
            "technique": public_technique(player.divine_sense_technique, True),
        },
    )
    return data
