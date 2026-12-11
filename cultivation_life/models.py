from __future__ import annotations

import copy
import math
from .snapshot_copy import copy_plain_data
from .authored_technique_schema import validate_library as validate_authored_library
from dataclasses import InitVar, asdict, dataclass, field, fields
from typing import Any

from .generated_event_schema import decode_state as decode_generated_event_state
from .trial_site_schema import decode_state as decode_trial_site_state
from .building_schema import decode_state as decode_building_state, bind_context as bind_buildings
from .version import BASE_GAME_VERSION
from .save_schema import SAVE_SCHEMA_VERSION
from .content_identifiers import DEFAULT_TECHNIQUE_ID, normalize_content_references
from .relationship_schema import normalize_relationship_document
from .relationship_records import bind_relationship, bind_relationships
from .npc_custody import bind_custody, detain_person
from .npc_body_schema import validate as validate_npc_body
from .npc_mana_schema import validate as validate_npc_mana
from .npc_technique_schema import normalize as normalize_npc_levels
from .duel_technique_schema import validate_ids as validate_duel_ids
from .system.heavens.schema import decode_state as decode_heavens_state, validate_state as validate_heavens_state, validate_references as validate_heavens_references


@dataclass(frozen=True)
class RealmDef:
    id: str
    name: str
    layers: int
    base_power: float
    opportunity_base: int
    lifespan: tuple[int, int] | None
    kill_threshold: float


@dataclass
class Item:
    id: str
    name: str
    quantity: int = 1
    combat_bonus: float = 0.0
    hp_bonus: int = 0
    mp_bonus: int = 0
    permanent_intrinsic_hp_bonus: float = 0.0
    permanent_intrinsic_mp_bonus: float = 0.0
    opportunity_bonus: float = 0.0
    root_grant: str | None = None
    breakthrough_bonus: float = 0.0
    breakthrough_scope: str | None = None
    trial_restore_hp: float = 0.0
    trial_restore_mp: float = 0.0
    recovery_hp_limit: float | None = None
    recovery_mp_limit: float | None = None
    tribulation_damage_reduction: float = 0.0
    passive_breakthrough_bonus: float = 0.0
    passive_breakthrough_max_realm: int | None = None
    conception_bonus: float = 0.0
    plant_id: str | None = None
    plant_years: int | None = None
    plant_quality: float | None = None
    plant_kind: str | None = None
    plant_value: int | None = None
    transformation_form_id: str | None = None
    transformation_source: str | None = None
    transformation_purity: float = 0.0
    erosion_growth_multiplier: float = 1.0
    cultivation_efficiency_multiplier: float = 1.0
    # Combination-forged artifacts are ordinary unique inventory equipment.
    # Their full immutable recipe/result remains in crafted_artifacts; this ID
    # links the bag entry without flattening generated rules into Item fields.
    crafted_artifact_id: str | None = None
    # Duplicate technique inheritances are ordinary stackable bag items.  The
    # first copy remains the single canonical entry in known_techniques.
    technique_id: str | None = None
    technique_level: int | None = None
    # Stable source tier of the original classic (练气=1 … 大乘=8).
    # This is independent from the manual's synthesised Lv.1–9 quality.
    technique_origin_realm_index: int | None = None
    description: str = ""
    tags: list[str] = field(default_factory=list)
    force_tier: int = 1
    combat_interventions: list[dict[str, Any]] = field(default_factory=list)

    # Independent immortal quality belongs to this real equipment instance.
    artifact_origin_id: str | None = None
    immortal_grade: int | None = None

    damage_profile: dict[str, float] | None = None

    def __post_init__(self):
        if self.damage_profile is not None or set(self.tags) & {"artifact", "equipment"}:
            from .combat_attributes import profile_for
            self.damage_profile = profile_for(self)
        for value in (self.recovery_hp_limit,self.recovery_mp_limit):
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0):
                raise ValueError('灵药恢复上限无效')
        if self.immortal_grade is not None and (type(self.immortal_grade) is not int or not 1 <= self.immortal_grade <= 5):
            raise ValueError('仙器品阶无效')
        if self.artifact_origin_id is not None and not isinstance(self.artifact_origin_id,str):
            raise ValueError('仙器原始物品编号无效')

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> Item:
        return cls(**normalize_content_references(value))


@dataclass
class Technique:
    id: str = DEFAULT_TECHNIQUE_ID
    path: str = "dao"
    name: str = "引气诀"
    element: str = "neutral"
    grade: int = 1
    level: int = 1
    opportunity_bonus: float = 0.0
    hp_bonus: float = 0.0
    mp_bonus: float = 0.0
    combat_bonus: float = 0.0
    karma_multiplier: float = 1.0
    category: str = "spiritual"
    body_breakthrough_bonus: float = 0.0
    body_bonus_max_layer: int | None = None
    sources: dict[str, float] = field(default_factory=dict)
    combat_requirements: dict[str, Any] = field(default_factory=dict)
    divine_sense_bonus: float = 0.0
    transformation_capacity: int = 0
    transformation_space: int = 0
    initial_transformations: list[str] = field(default_factory=list)
    requires_immortal_power: bool = False
    immortal_power_cost: float = 0.0
    required_body_training: int = 0
    possession_limit_bonus: int = 0
    ignore_possession_limit: bool = False
    growth_preference: str = "balanced"
    doctrine_id: str | None = None
    spirit_voisinage_id: str | None = None
    effective_worlds: list[str] = field(default_factory=list)
    force_tier: int = 1
    combat_interventions: list[dict[str, Any]] = field(default_factory=list)
    authored_buffs: list[dict[str, Any]] = field(default_factory=list)
    required_affinities: list[str] = field(default_factory=list)
    description: str = ""
    combat_effect: dict[str, Any] = field(default_factory=dict)

    damage_profile: dict[str, float] | None = None

    def active_in(self, world: str) -> bool:
        return not self.effective_worlds or world in self.effective_worlds

    def __post_init__(self) -> None:
        from .combat_attributes import profile_for, catalog_profile
        self.damage_profile = catalog_profile(self) if self.damage_profile is None and self.id.startswith("TECH_") else profile_for(self)
        # Early personal manuals already taught to the player saved all three
        # practice bonuses as zero. Recover only those missing recipe values.
        if self.id.startswith("NPC1T_") and self.opportunity_bonus == self.hp_bonus == self.mp_bonus == 0:
            from .generators.npc_possessions import definition
            recipe = definition(self.id)
            self.opportunity_bonus = recipe["opportunity_bonus"]
            self.hp_bonus = recipe["hp_bonus"]
            self.mp_bonus = recipe["mp_bonus"]
        # The first expedition recipe omitted this required field. Complete
        # only that identifiable recipe when materializing its Technique;
        # frozen loot stats, seed and identity are never regenerated.
        if (self.id.startswith('dungeon:') and (':reward:' in self.id or ':bonus:' in self.id)
                and (self.id.endswith(':manual:1') or self.id.endswith(':concordance'))
                and self.path=='dao' and self.grade>=9 and self.category=='spiritual'
                and self.requires_immortal_power and self.immortal_power_cost==0):
            self.immortal_power_cost=.08
        from .authored_technique_schema import validate_buffs
        validate_buffs(self.authored_buffs)
        if not isinstance(self.description, str) or len(self.description) > 4000:
            raise ValueError('功法描述文本无效')
        if not isinstance(self.combat_effect, dict):
            raise ValueError('功法效果须为固定数据对象')
        if self.combat_effect:
            from .technique_effect_schema import validate_effect
            self.combat_effect = validate_effect(self.combat_effect)
        self.level = max(1, min(9, int(self.level)))
        from .technique_evolution import evolve
        evolve(self)
        # 旧存档与未显式标注的内容按道统补齐先天“源”；一旦写入存档，
        # sources 就成为功法自身的固定数据，不随角色所在界面改变。
        if not self.sources:
            source = {
                "demonic": "demon",
                "monster": "monster",
                "ghost": "yin",
            }.get(self.path, "spirit")
            self.sources = {source: 1.0}
        else:
            self.sources = {str(source): float(weight) for source, weight in self.sources.items()}
        if not self.combat_requirements:
            threshold = {1: 0, 2: 3, 3: 5, 4: 8, 5: 12, 6: 17, 7: 23, 8: 30}.get(self.grade, 30)
            leaves = [
                {"source": {"id": source, "op": ">=", "level": threshold}}
                for source in self.sources
            ]
            self.combat_requirements = leaves[0] if len(leaves) == 1 else {"any": leaves}

    @property
    def level_multiplier(self) -> float:
        return {
            1: 1.0, 2: 1.1, 3: 1.2, 4: 1.3, 5: 1.4, 6: 1.5,
            7: 1.8, 8: 2.4, 9: 3.0,
        }[self.level]

    @property
    def growth_name(self) -> str:
        preference = self.category if self.category != "spiritual" else self.growth_preference
        return {"balanced": "均衡", "main": "主修", "support": "辅修", "combat": "战斗",
                "body": "炼体", "divine_sense": "神识", "transformation": "变化"}.get(preference, "均衡")

    def stat_multiplier(self, stat: str) -> float:
        """Level one always retains its base; specialized arts use their own curves."""
        progress = self.level_multiplier - 1.0
        preference = self.category if self.category != "spiritual" else self.growth_preference
        weights = {
            "main": {"opportunity_bonus": 1.8, "hp_bonus": .6, "mp_bonus": .8, "combat_bonus": .5},
            "support": {"opportunity_bonus": .6, "hp_bonus": 1.6, "mp_bonus": 1.8, "combat_bonus": .5},
            "combat": {"opportunity_bonus": .4, "hp_bonus": .5, "mp_bonus": .6, "combat_bonus": 2.2},
        }
        if preference in weights:
            return 1.0 + progress * weights[preference].get(stat, .7)
        if preference in {"body", "divine_sense", "transformation"}:
            specialized = {
                "body": {"body_breakthrough_bonus", "hp_bonus"},
                "divine_sense": {"divine_sense_bonus"},
                "transformation": {"transformation_capacity", "transformation_space"},
            }[preference]
            if stat in specialized:
                # Continuous, category-specific progression, independent of the generic thresholds.
                steps = self.level - 1
                rate, acceleration = {"body": (.20, .016), "divine_sense": (.26, .025),
                                      "transformation": (.18, .012)}[preference]
                return 1.0 + rate * steps + acceleration * steps * steps
            return 1.0 + .35 * progress
        return self.level_multiplier


@dataclass(frozen=True)
class TransformationForm:
    id: str
    name: str
    description: str
    stat_multipliers: dict[str, float]
    realm_index: int = 8
    layer: int = 1
    traits: tuple[str, ...] = ()
    trait_descriptions: tuple[str, ...] = ()
    trait_purity_requirements: tuple[float, ...] = ()
    incompatible_with: tuple[str, ...] = ()


@dataclass
class SectNpc:
    id: str
    name: str
    title: str
    realm_index: int
    layer: int
    age: int
    lifespan: int | None
    spirit_root: str = ""
    cultivation_progress: float = 0.0
    path: str = "dao"
    race: str = "human"
    world: str = "human"
    departed_age: int | None = None
    departure_reason: str | None = None
    alive: bool = True
    death_reason: str | None = None
    affinity: float | None = None
    treasure_item_id: str | None = None
    treasure_looted: bool = False
    # Combat loadout is distinct from the valuable treasure/drop slot.
    main_technique_id: str | None = None
    main_technique_level: int = 1
    technique_levels: dict[str, int] = field(default_factory=dict)
    technique_slots: dict[str, str] = field(default_factory=dict)
    duel_technique_ids: list[str] | None = None
    ordinary_mana: dict[str, Any] | None = None
    combat_artifact_id: str | None = None
    combat_factor: float = 1.0
    faction_id: str | None = None
    next_tribulation_age: int | None = None
    tribulation_count: int = 0
    tribulation_power: float | None = None
    notorious: bool = False
    notoriety: int = 0
    encountered_player: bool = False
    wounds: int = 0
    gender: str = ""
    # Some cultivators deliberately present a lower realm.  The real realm
    # remains authoritative for combat and simulation; these two fields only
    # describe the disguise seen by insufficient divine sense.
    concealed_realm_index: int | None = None
    concealed_layer: int | None = None
    family_traits: dict[str, Any] = field(default_factory=dict)
    family_combat_bonus: float = 0.0
    body_training: int | None = None
    immortal_body_level: int = 0
    body_attainments: dict[str, dict[str, int]] = field(default_factory=dict)
    divine_sense_rank: int | None = None
    monster_species_id: str | None = None
    asura_route: str | None = None
    social_profile: dict[str, Any] | None = None
    # Optional, versioned cultivation facts. Voisinage definitions live in content,
    # while coverage, initiative and active fields exist only during a battle.
    transcendence: dict[str, Any] | None = None
    # Life is independent of free simulation membership and player custody.
    roster_state: str = 'active'
    custody: dict[str, Any] | None = None
    roster_origin: list[dict[str, Any]] = field(default_factory=list)
    # Actual location when a local activity requires one; legacy NPCs remain unspecified.
    location_id: str | None = None
    roaming_years: int = 0

    # Paid medicinal extension is bounded across this NPC's lifetime. It is
    # personal tolerance, not an economic wallet or a copied supply inventory.
    economic_lifespan_bonus: float = 0.0
    economic_provision_year: int | None = None
    spirit_state: dict[str, Any] = field(default_factory=dict)

    trait_state: dict[str, Any] | None = None
    birth_seed: InitVar[int | None] = None
    loadout_version: int = 0

    @property
    def reputation(self) -> int:
        from .reputation import npc_reputation
        return npc_reputation(self.id, self.tribulation_count)

    def __post_init__(self, birth_seed=None) -> None:
        if type(self.loadout_version) is not int or self.loadout_version not in (0, 1):
            raise ValueError('人物行装版本无效')
        from .traits import birth, validate as validate_traits
        if self.trait_state is None:
            self.trait_state = {} if birth_seed is None else birth(birth_seed, self.id)
        validate_traits(self.trait_state)
        from .soul_rules import validate_spirit
        if type(self.roaming_years) is not int or self.roaming_years < 0:
            raise ValueError('人物游历年数无效')
        self.spirit_state = validate_spirit(self.spirit_state)
        self.technique_levels = normalize_npc_levels(self.technique_levels, self.main_technique_id, self.main_technique_level, self.family_traits)
        if self.loadout_version:
            from .generators.npc_possessions import ARTIFACT, MANUAL, PATTERN
            if self.duel_technique_ids is None:
                raise ValueError('人物行装缺少斗法书目')
            key = self.combat_artifact_id
            if key is not None and (not isinstance(key, str) or
                    key.startswith("NPC1") and not (key.startswith(ARTIFACT) and PATTERN.fullmatch(key))):
                raise ValueError('人物法宝记录无效')
            if any(k.startswith("NPC1") and not (k.startswith(MANUAL) and PATTERN.fullmatch(k)) for k in self.technique_levels):
                raise ValueError('人物功法记录无效')
        self.duel_technique_ids = validate_duel_ids(self.duel_technique_ids, uninitialized=True)
        self.ordinary_mana = validate_npc_mana(self.ordinary_mana)
        if self.duel_technique_ids and any(key not in self.technique_levels for key in self.duel_technique_ids):
            raise ValueError('人物斗法功法尚未习得')
        if not isinstance(self.technique_slots, dict) or set(self.technique_slots) - {'support','combat','body','sense','transformation'} or any(k not in self.technique_levels for k in self.technique_slots.values()):
            raise ValueError('人物功法配置无效')
        if (type(self.economic_lifespan_bonus) not in (int, float)
                or not math.isfinite(self.economic_lifespan_bonus)
                or not 0 <= self.economic_lifespan_bonus <= 320
                or (self.economic_provision_year is not None and
                    (type(self.economic_provision_year) is not int or self.economic_provision_year < 0))):
            raise ValueError('无效人物供养记录')
        if self.roster_state not in {'active', 'held', 'retired'}:
            raise ValueError('无效人物名册状态')
        if self.path == "monster" and not self.monster_species_id:
            from .ancestry import stable_species
            self.monster_species_id = stable_species(self.id or self.name)
        if self.gender not in {"male", "female"}:
            identity = self.id or self.name
            self.gender = "female" if sum(ord(char) for char in identity) % 2 else "male"

    def to_dict(self, *, compact=False) -> dict[str, Any]:
        if compact and type(self) is SectNpc:
            # Only declared fields belong on disk. Runtime attributes can point back to a session.
            result = {}
            for name, default in _NPC_DISK_FIELDS:
                value = getattr(self, name)
                if value is default or (type(value) in (dict, list) and type(value) is type(default) and not value):
                    continue
                if name != 'technique_levels':
                    result[name] = value if type(value) in _NPC_SCALARS else copy_plain_data(value)
        else:
            result = asdict(self)
        result['technique_levels'] = normalize_npc_levels(self.technique_levels,self.main_technique_id,self.main_technique_level,self.family_traits)
        if self.location_id is None:
            result.pop('location_id', None)
        if not self.loadout_version:
            result.pop('loadout_version')
        if not self.roaming_years:
            result.pop('roaming_years')
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> SectNpc:
        validate_npc_body(value.get("body_attainments", {}))
        # The constructor validates the complete trait ledger. An explicit null
        # in a save is invalid, even though new births accept None as a sentinel.
        if 'trait_state' not in value:
            return cls(**value, trait_state={})
        if value['trait_state'] is None:
            raise ValueError('特质记录字段无效')
        return cls(**value)


# Structure 13 readers already supply these defaults. Keep identity, life,
# location world, learned levels and the validated trait ledger explicit.
_NPC_EMPTY_FIELDS = {'technique_slots': {}, 'family_traits': {}, 'body_attainments': {},
                     'roster_origin': [], 'spirit_state': {}}
_NPC_ZERO_FIELDS = {'tribulation_count', 'notorious', 'notoriety', 'encountered_player',
                    'wounds', 'immortal_body_level', 'treasure_looted'}
_NPC_REQUIRED = object()
_NPC_DISK_FIELDS = tuple((f.name, f.default if f.name in _NPC_ZERO_FIELDS
                          or (f.default is None and f.name != 'trait_state')
                          else _NPC_EMPTY_FIELDS.get(f.name, _NPC_REQUIRED)) for f in fields(SectNpc))
_NPC_SCALARS = frozenset((str, int, float, bool, type(None)))


@dataclass
class SectState:
    id: str
    name: str
    world: str = "human"
    npcs: list[SectNpc] = field(default_factory=list)
    description: str = ""
    path: str = "dao"
    extinct: bool = False
    founded_by_player: bool = False
    founder_player_id: str | None = None
    pressure: int = 0
    kind: str = "sect"
    founded_by_npc: bool = False
    founder_npc_id: str | None = None
    allegiance_race: str | None = None
    location_id: str | None = None
    player_founded_site: bool = False
    # Local organizational inheritance; these books stay with the original entity.
    heritage: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        from .organization_heritage_schema import validate
        validate(self.heritage)

    def to_dict(self, *, compact_npcs=False) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "world": self.world,
            "npcs": [npc.to_dict(compact=compact_npcs) for npc in self.npcs],
            "description": self.description, "path": self.path, "extinct": self.extinct,
            "founded_by_player": self.founded_by_player, "founder_player_id": self.founder_player_id,
            "pressure": self.pressure,
            "kind": self.kind, "founded_by_npc": self.founded_by_npc,
            "founder_npc_id": self.founder_npc_id,
            "allegiance_race": self.allegiance_race,
            "location_id": self.location_id,
            "player_founded_site": self.player_founded_site,
            "heritage": copy.deepcopy(self.heritage),
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> SectState:
        return cls(
            id=value["id"],
            name=value["name"],
            world=value.get("world", "human"),
            npcs=[SectNpc.from_dict(npc) for npc in value.get("npcs", [])],
            description=value.get("description", ""),
            path=value.get("path", "dao"),
            extinct=bool(value.get("extinct", False)),
            founded_by_player=bool(value.get("founded_by_player", False)),
            founder_player_id=value.get("founder_player_id"),
            pressure=int(value.get("pressure", 0)),
            kind=str(value.get("kind", "sect")),
            founded_by_npc=bool(value.get("founded_by_npc", False)),
            founder_npc_id=value.get("founder_npc_id"),
            allegiance_race=value.get("allegiance_race"),
            location_id=value.get("location_id"),
            player_founded_site=bool(value.get("player_founded_site", value.get("founded_by_player", False))),
            heritage=copy_plain_data(value.get('heritage', {})),
        )


@dataclass
class Player:
    name: str
    spirit_root: str
    gender: str = "male"
    age: int = 16
    realm_index: int = 0
    layer: int = 1
    lifespan: int | None = 90
    monster_lifespan_scaled: bool = False
    opportunity: float = 0.0
    qi_experience: dict[str, float] = field(default_factory=lambda: {
        "spirit": 0.0, "demon": 0.0, "monster": 0.0, "yin": 0.0,
    })
    art_experience: dict[str, float] = field(default_factory=lambda: {
        "alchemy": 0.0, "refining": 0.0, "formation": 0.0,
        "talisman": 0.0, "spirit_control": 0.0,
    })
    spirit_field: dict[str, Any] = field(default_factory=lambda: {
        "reclaimed_qing": 0, "plots": [], "sequence": 0,
    })
    karma: float = 0.0
    sha_qi: int = 0
    heart_demon: float = 0.0
    hp: float = 100.0
    mp: float = 40.0
    permanent_intrinsic_hp_bonus: float = 0.0
    permanent_intrinsic_mp_bonus: float = 0.0
    path: str = "dao"
    technique: Technique | None = None
    support_technique: Technique | None = None
    combat_techniques: list[Technique] = field(default_factory=list)
    duel_technique_ids: list[str] = field(default_factory=list)
    trait_state: dict[str, Any] = field(default_factory=dict)
    known_techniques: list[Technique] = field(default_factory=list)
    additional_roots: list[str] = field(default_factory=list)
    secret_art_state: dict[str, Any] = field(default_factory=dict)
    inventory: list[Item] = field(default_factory=list)
    alive: bool = True
    death_reason: str | None = None
    body_training: int = 0
    body_progress: float = 0.0
    body_technique: Technique | None = None
    divine_sense_technique: Technique | None = None
    transformation_technique: Technique | None = None
    known_transformations: list[str] = field(default_factory=list)
    transformation_mastery: dict[str, dict[str, Any]] = field(default_factory=dict)
    transformation_loadouts: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    divine_sense_rank: int = 0
    divine_sense_experience: float = 0.0
    prisoners: list[dict[str, Any]] = field(default_factory=list)
    puppets: list[dict[str, Any]] = field(default_factory=list)
    asura_cultivation: dict[str, Any] = field(default_factory=dict)
    foreign_souls: list[dict[str, Any]] = field(default_factory=list)
    devouring_breakthrough_bonus: float = 0.0
    awaiting_body_breakthrough: bool = False
    body_breakthrough_pity: dict[str, int] = field(default_factory=dict)
    acquired_root: bool = False
    born_rootless: bool = False
    mortal_aspiration: str | None = None
    spouse: bool = False
    children: int = 0
    official_rank: int = 0
    military_merit: int = 0
    jianghu_reputation: int = 0
    awaiting_ascension: bool = False
    awaiting_major_breakthrough: bool = False
    awaiting_minor_breakthrough: bool = False
    active_breakthrough_aids: list[str] = field(default_factory=list)
    next_tribulation_age: int | None = None
    next_thunder_damage_reduction: float = 0.0
    immortal_power_converted: bool = False
    immortal_veins: dict[str, int] = field(default_factory=dict)
    immortal_vein_pity: dict[str, int] = field(default_factory=dict)
    immortal_traces: int = 0
    cultivation_ranks_schema: int = 2
    immortal_aperture: dict[str, Any] = field(default_factory=dict)
    world_voisinages: dict[str, Any] = field(default_factory=dict)
    spirit_voisinage_manual: str | None = None
    teleport_permissions: list[str] = field(default_factory=list)
    teleport_passes: dict[str, Any] = field(default_factory=dict)
    combat_plan: dict[str, Any] = field(default_factory=dict)
    tutorial_state: dict[str, Any] = field(default_factory=dict)
    immortal_trace_rng: int = 0
    immortal_body: dict[str, Any] = field(default_factory=dict)
    transcendence: dict[str, Any] | None = None
    immortal_conversion_stage: int = 0
    immortal_conversion_last_age: int | None = None
    immortal_conversion_paused_age: int | None = None
    immortal_conversion_checked_units: int = 0
    tribulation_count: int = 0
    tribulation_power: float | None = None
    faction_id: str | None = None
    faction_join_age: int | None = None
    faction_contribution: int = 0
    institution_affiliations: dict[str, dict[str, Any]] = field(default_factory=dict)
    faction_reward_preference: str | None = None
    faction_hp_bonus: float = 0.0
    faction_mp_bonus: float = 0.0
    faction_combat_bonus: float = 0.0
    # High-realm quick starts are authored against the base-game benchmark.
    # Keep that original loadout power so enabled DLC benchmark increases can
    # be applied dynamically rather than being baked into faction rewards.
    quick_start_base_combat_power: float = 0.0
    natal_artifact_hp_bonus: float = 0.0
    natal_origin_penalty: float = 0.0
    natal_artifact_mp_bonus: float = 0.0
    natal_artifact_combat_bonus: float = 0.0
    natal_artifact_opportunity_bonus: float = 0.0
    natal_artifact_tribulation_reduction: float = 0.0
    awaiting_spirit_realm_crossing: bool = False
    last_disciple_dispatch_age: int | None = None
    master: dict[str, Any] | None = None
    disciples: list[dict[str, Any]] = field(default_factory=list)
    dao_friends: list[dict[str, Any]] = field(default_factory=list)
    concubines: list[dict[str, Any]] = field(default_factory=list)
    concubine_status: dict[str, Any] | None = None
    concubine_breakthrough_bonus: float = 0.0
    concubine_rejection_aftermath: list[dict[str, Any]] = field(default_factory=list)
    concubine_escape_reputation: int = 0
    disciple_requests: list[dict[str, Any]] = field(default_factory=list)
    relationship_attempts: list[str] = field(default_factory=list)
    story_flags: list[str] = field(default_factory=list)
    milestones: dict[str, int] = field(default_factory=dict)
    world: str = "human"
    location_id: str | None = None
    race: str = "human"
    spirit_realm_attempted: bool = False
    infamy: float = 0.0
    infamy_by_scope: dict[str, float] = field(default_factory=dict)
    renown_records: dict[str, Any] = field(default_factory=dict)
    race_hostility_by_world: dict[str, dict[str, float]] = field(default_factory=dict)
    instant_action_ages: dict[str, int] = field(default_factory=dict)
    hostility: dict[str, float] = field(default_factory=dict)
    faction_warnings: list[str] = field(default_factory=list)
    imprisonment: dict[str, Any] | None = None
    party: list[dict[str, Any]] = field(default_factory=list)
    dao_companion: dict[str, Any] | None = None
    joint_companion_breakthrough: dict[str, Any] | None = None
    sealed_cultivation: dict[str, Any] | None = None
    offspring: list[dict[str, Any]] = field(default_factory=list)
    # Consumed by the next valid entwine interaction.  Kept separate from the
    # realm table so medicine can still work when natural conception is zero.
    next_companion_conception_bonus: float = 0.0
    guaranteed_progeny: bool = False
    breakthrough_pity: dict[str, int] = field(default_factory=dict)
    joint_spirit_crossing: dict[str, Any] | None = None
    joint_friend_crossing: list[dict[str, Any]] = field(default_factory=list)
    # Base-game secret arts. Concealment changes only outward perception;
    # suppression temporarily moves the live cultivation fields and keeps the
    # true realm snapshot here until the art is released.
    cultivation_concealment: dict[str, int] | None = None
    cultivation_suppression: dict[str, Any] | None = None
    lineage_race: str | None = None
    allegiance_race: str | None = None
    # Political race remains ``race``. These fields describe a monster
    # cultivator's biological lineage and are inert when the DLC is absent.
    monster_species_id: str | None = None
    monster_evolution_id: str | None = None
    monster_evolution_history: list[str] = field(default_factory=list)
    monster_adaptations: list[str] = field(default_factory=list)
    monster_adaptation_progress: dict[str, int] = field(default_factory=dict)
    monster_bloodline_imprints: list[str] = field(default_factory=list)
    # All DLC awakening IDs are recorded here for save/API compatibility.
    # Fixed registry traits resolve directly; generated IDs resolve through
    # monster_generated_bloodline_traits below. Both freeze with the DLC.
    monster_acquired_bloodline_traits: list[str] = field(default_factory=list)
    # V4.2+ complex traits are finite rule snapshots generated once at a major
    # evolution. Legacy fixed-ID pool traits remain in the field above.
    monster_generated_bloodline_traits: list[dict[str, Any]] = field(default_factory=list)
    # Base-game fallback traits are earned only when the bloodline DLC is
    # disabled.  They remain saved but inactive whenever that DLC is enabled.
    monster_general_traits: list[str] = field(default_factory=list)
    # V4 lineage deeds are explicit, auditable counters.  The custom lineage
    # document contains only the finite rule DSL and never executable code.
    monster_lineage_deeds: dict[str, int] = field(default_factory=dict)
    monster_custom_lineage_id: str | None = None
    monster_custom_lineage: dict[str, Any] | None = None
    # Optional ghost DLC state. These values remain serialized while the DLC is
    # disabled, allowing the whole ruleset to freeze and later resume exactly.
    ghost_intrinsic_hp_reference: float | None = None
    ghost_intrinsic_mp_reference: float | None = None
    ghost_intrinsic_hp_current: float | None = None
    ghost_intrinsic_mp_current: float | None = None
    ghost_soul_erosion_rate_pp: float = 0.0
    # Fraction of the next realm time unit already lived. Keeping this
    # normalized lets every time source share one clock across realm changes.
    ghost_soul_erosion_time_progress: float = 0.0
    ghost_wangsheng_energy: int = 0
    ghost_reincarnation_imprints: dict[str, int] = field(default_factory=dict)
    ghost_intrinsic_highwater_realm: int | None = None
    ghost_intrinsic_highwater_layer: int | None = None
    ghost_last_reincarnation_realm: int | None = None
    ghost_last_reincarnation_layer: int | None = None
    ghost_erosion_thresholds_seen: list[int] = field(default_factory=list)
    # V3 soul ecology.  These containers are deliberately append-only/defaulted
    # so pre-V3 saves migrate without changing the on-disk save layout.
    ghost_bound_souls: list[dict[str, Any]] = field(default_factory=list)
    ghost_soul_slots: dict[str, str] = field(default_factory=dict)
    ghost_attachment: dict[str, Any] | None = None
    ghost_captor: dict[str, Any] | None = None
    # Possession belongs to the base game.  The active Player fields describe
    # the current body; this snapshot keeps the original ghost core intact.
    ghost_core_state: dict[str, Any] | None = None
    ghost_host_body: dict[str, Any] | None = None
    possession_count: int = 0
    # Base-game combination crafting.  Materials are true instances so origin,
    # condition and spirit-plant age survive independently in old/new saves.
    crafting_materials: list[dict[str, Any]] = field(default_factory=list)
    crafted_artifacts: list[dict[str, Any]] = field(default_factory=list)
    equipped_crafted_artifact_ids: list[str] = field(default_factory=list)
    crafting_blueprints: list[dict[str, Any]] = field(default_factory=list)
    crafting_sequence: int = 0
    # Base-game nine-palace formation system. Presets remember only material
    # types; the active binding list holds the real occupied instances.
    formation_materials: list[dict[str, Any]] = field(default_factory=list)
    formation_loadouts: list[dict[str, Any]] = field(default_factory=list)
    active_formation_id: str | None = None
    formation_active_bindings: list[dict[str, Any] | None] = field(default_factory=list)
    formation_profile_cache: dict[str, Any] = field(default_factory=dict)
    formation_sequence: int = 0
    # V2 persistent arrays keep their exact material snapshots at a map
    # location. Repair supplies are consumable counts and never masquerade as
    # reusable nine-palace nodes.
    formation_ground_arrays: list[dict[str, Any]] = field(default_factory=list)
    formation_repair_supplies: dict[str, int] = field(default_factory=dict)
    formation_ground_sequence: int = 0
    # Optional Confucian-teaching DLC bonuses.  The authoritative doctrine
    # simulation lives on GameState; this compact cache lets base combat and
    # breakthrough rules consume the currently active effects.
    character_skins: dict[str, Any] = field(default_factory=dict)
    creation_insights: dict[str, Any] = field(default_factory=dict)
    body_energy: float = 100.0
    soul_energy: float = 100.0
    spirit_state: dict[str, Any] = field(default_factory=dict)
    nascent_state: dict[str, Any] = field(default_factory=dict)
    sage_effects: dict[str, float] = field(default_factory=dict)
    # 《圣人之道》内圣外王。等级实时由 haoran_exp 推导，不重复持久化。
    haoran_exp: float = 0.0
    refined_inheritances: dict[str, int] = field(default_factory=dict)
    outer_king_advance_uses: int = 0
    outer_king_combat_uses: int = 0
    outer_king_fixed_combat_power: float = 0.0
    talismans: list[dict[str, Any]] = field(default_factory=list)
    talisman_methods: list[str] = field(default_factory=list)
    talisman_sequence: int = 0

    @property
    def renown(self):
        from .reputation import assess
        return assess(self)['value']

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> Player:
        data = dict(normalize_content_references(value))
        from .reputation import decode_player
        decode_player(data)
        from .duel_technique_schema import validate_ids
        from .traits import validate as validate_traits
        data['trait_state'] = validate_traits(data.get('trait_state', {}))
        data['duel_technique_ids'] = validate_ids(data.get('duel_technique_ids', []))
        if set(data['duel_technique_ids']) - {row['id'] for row in data.get('combat_techniques', [])}:
            raise ValueError('斗法功法必须先成功装备为战斗功法')
        from .character_skin_schema import validate as validate_skins
        data['character_skins'] = validate_skins(data.get('character_skins', {}))
        from .authored_technique_schema import validate_insights
        data['creation_insights'] = validate_insights(data.get('creation_insights', {}))
        from .soul_rules import validate_spirit, validate_energy
        from .soul_schema import validate_nascent
        data['body_energy'] = validate_energy(data.get('body_energy', 100.0))
        data['soul_energy'] = validate_energy(data.get('soul_energy', 100.0))
        data['spirit_state'] = validate_spirit(data.get('spirit_state', {}))
        data['nascent_state'] = validate_nascent(data.get('nascent_state', {}), age=data.get('age', cls.age))
        for equipment in (data['nascent_state'].get('second') or {}).get('equipment', []):
            Item.from_dict(equipment)
        data['immortal_traces'] = max(0, int(data.get('immortal_traces', 0))) + sum(
            max(0, int(i.get('quantity', 0))) for i in data.get('inventory', []) if i.get('id') == 'immortal_trace')
        data['inventory'] = [i for i in data.get('inventory', []) if i.get('id') != 'immortal_trace']
        data['immortal_vein_pity'] = {str(k): max(0, int(v)) for k, v in data.get('immortal_vein_pity', {}).items()}
        from .cultivation_coordinates import validate_immortal_body
        data['immortal_body'] = validate_immortal_body(copy_plain_data(data.get('immortal_body', {})))
        from .body_mechanism_content import validate_state as validate_asura_body
        data['asura_cultivation'] = validate_asura_body(copy_plain_data(data.get('asura_cultivation',{})))
        data['world_voisinages'] = copy_plain_data(data.get('world_voisinages', {}))
        if data.get('cultivation_ranks_schema', 1) < 2:
            from .cultivation_coordinates import legacy_sense
            data['divine_sense_rank'] = legacy_sense(int(data.get('divine_sense_rank', 0)))
            data['cultivation_ranks_schema'] = 2
        data.setdefault('immortal_trace_rng', 0)
        data["gender"] = str(data.get("gender", "male"))
        if data["gender"] not in {"male", "female"}:
            data["gender"] = "male"
        data["concubines"] = [
            copy_plain_data(row) for row in data.get("concubines", []) if isinstance(row, dict)
        ]
        saved_concubine_status = data.get("concubine_status")
        data["concubine_status"] = (
            copy_plain_data(saved_concubine_status) if isinstance(saved_concubine_status, dict) else None
        )
        data["concubine_breakthrough_bonus"] = max(
            0.0, min(0.02, float(data.get("concubine_breakthrough_bonus", 0.0)))
        )
        data["concubine_rejection_aftermath"] = [
            copy_plain_data(row)
            for row in data.get("concubine_rejection_aftermath", []) if isinstance(row, dict)
        ]
        data["concubine_escape_reputation"] = max(0, int(data.get("concubine_escape_reputation", 0)))
        data["permanent_intrinsic_hp_bonus"] = max(0.0, float(data.get("permanent_intrinsic_hp_bonus", 0.0)))
        data["permanent_intrinsic_mp_bonus"] = max(0.0, float(data.get("permanent_intrinsic_mp_bonus", 0.0)))
        data["quick_start_base_combat_power"] = max(
            0.0, float(data.get("quick_start_base_combat_power", 0.0)),
        )
        for key in (
            "ghost_intrinsic_hp_reference", "ghost_intrinsic_mp_reference",
            "ghost_intrinsic_hp_current", "ghost_intrinsic_mp_current",
        ):
            saved = data.get(key)
            data[key] = max(0.0, float(saved)) if saved is not None else None
        data["ghost_soul_erosion_rate_pp"] = max(0.0, float(data.get("ghost_soul_erosion_rate_pp", 0.0)))
        data["ghost_soul_erosion_time_progress"] = max(
            0.0, float(data.get("ghost_soul_erosion_time_progress", 0.0)),
        )
        data["ghost_wangsheng_energy"] = max(0, int(data.get("ghost_wangsheng_energy", 0)))
        saved_imprints = data.get("ghost_reincarnation_imprints", {})
        data["ghost_reincarnation_imprints"] = {
            str(key): max(0, int(count))
            for key, count in saved_imprints.items()
            if str(key).isdigit()
        } if isinstance(saved_imprints, dict) else {}
        data["ghost_erosion_thresholds_seen"] = list(dict.fromkeys(
            int(value) for value in data.get("ghost_erosion_thresholds_seen", [])
        ))
        data["ghost_bound_souls"] = [
            copy_plain_data(row) for row in data.get("ghost_bound_souls", []) if isinstance(row, dict)
        ]
        data["ghost_soul_slots"] = {
            str(slot): str(soul_id) for slot, soul_id in data.get("ghost_soul_slots", {}).items()
        } if isinstance(data.get("ghost_soul_slots", {}), dict) else {}
        for key in ("ghost_attachment", "ghost_captor", "ghost_core_state", "ghost_host_body"):
            saved = data.get(key)
            data[key] = copy_plain_data(saved) if isinstance(saved, dict) else None
        data["possession_count"] = max(0, int(data.get("possession_count", 0)))
        data["crafting_materials"] = [
            copy_plain_data(row) for row in data.get("crafting_materials", []) if isinstance(row, dict)
        ]
        data["crafted_artifacts"] = [
            copy_plain_data(row) for row in data.get("crafted_artifacts", []) if isinstance(row, dict)
        ]
        known_artifact_ids = {str(row.get("id")) for row in data["crafted_artifacts"]}
        data["equipped_crafted_artifact_ids"] = list(dict.fromkeys(
            str(value) for value in data.get("equipped_crafted_artifact_ids", [])
            if str(value) in known_artifact_ids
        ))[:3]
        data["crafting_blueprints"] = [
            copy_plain_data(row) for row in data.get("crafting_blueprints", []) if isinstance(row, dict)
        ]
        data["crafting_sequence"] = max(
            int(data.get("crafting_sequence", 0)), len(data["crafted_artifacts"]), 0,
        )
        data["formation_materials"] = [
            copy_plain_data(row) for row in data.get("formation_materials", []) if isinstance(row, dict)
        ]
        data["formation_loadouts"] = [
            copy_plain_data(row) for row in data.get("formation_loadouts", []) if isinstance(row, dict)
        ]
        active_formation_id = data.get("active_formation_id")
        data["active_formation_id"] = str(active_formation_id) if active_formation_id else None
        data["formation_active_bindings"] = [
            copy_plain_data(row) if isinstance(row, dict) else None
            for row in data.get("formation_active_bindings", [])
        ][:9]
        saved_formation_profile = data.get("formation_profile_cache", {})
        data["formation_profile_cache"] = (
            copy_plain_data(saved_formation_profile) if isinstance(saved_formation_profile, dict) else {}
        )
        data["formation_sequence"] = max(
            int(data.get("formation_sequence", 0)), len(data["formation_loadouts"]), 0,
        )
        data["formation_ground_arrays"] = [
            copy_plain_data(row) for row in data.get("formation_ground_arrays", []) if isinstance(row, dict)
        ]
        data["formation_repair_supplies"] = {
            str(key): max(0, int(quantity))
            for key, quantity in data.get("formation_repair_supplies", {}).items()
            if int(quantity) > 0
        } if isinstance(data.get("formation_repair_supplies", {}), dict) else {}
        data["formation_ground_sequence"] = max(
            int(data.get("formation_ground_sequence", 0)), len(data["formation_ground_arrays"]), 0,
        )
        data["sage_effects"] = {
            str(key): float(value) for key, value in data.get("sage_effects", {}).items()
            if isinstance(value, (int, float))
        } if isinstance(data.get("sage_effects", {}), dict) else {}
        data["haoran_exp"] = max(0.0, float(data.get("haoran_exp", 0.0)))
        data["refined_inheritances"] = {
            str(technique_id): max(0, min(9, int(level)))
            for technique_id, level in data.get("refined_inheritances", {}).items()
        } if isinstance(data.get("refined_inheritances", {}), dict) else {}
        data["outer_king_advance_uses"] = max(0, int(data.get("outer_king_advance_uses", 0)))
        data["outer_king_combat_uses"] = max(0, int(data.get("outer_king_combat_uses", 0)))
        data["outer_king_fixed_combat_power"] = max(
            0.0, float(data.get("outer_king_fixed_combat_power", 0.0)),
        )
        saved_qi = data.get("qi_experience", {})
        data["qi_experience"] = {
            source: max(0.0, float(saved_qi.get(source, 0.0)))
            for source in ("spirit", "demon", "monster", "yin")
        }
        saved_arts = data.get("art_experience", {})
        data["art_experience"] = {
            art: max(0.0, float(saved_arts.get(art, 0.0)))
            for art in ("alchemy", "refining", "formation", "talisman", "spirit_control")
        }
        saved_field = data.get("spirit_field", {})
        data["spirit_field"] = {
            "reclaimed_qing": max(0, int(saved_field.get("reclaimed_qing", 0))),
            "plots": list(saved_field.get("plots", [])),
            "sequence": max(0, int(saved_field.get("sequence", 0))),
        }
        if 'owner' in saved_field:
            owner = saved_field['owner']
            if (not isinstance(owner, dict) or not isinstance(owner.get('world'), str)
                    or not owner['world'] or not isinstance(owner.get('location_id'), str)
                    or not owner['location_id']
                    or (owner.get('instance_id') is not None and not isinstance(owner['instance_id'], str))
                    or (owner['world'] in {'lost', 'rift'} and not owner.get('instance_id'))):
                raise ValueError('灵田的地理归属损坏，保留原存档')
            data['spirit_field']['owner'] = dict(owner)
            data['spirit_field']['settled_year'] = int(saved_field['settled_year'])
        data.setdefault("lineage_race", data.get("race", "human"))
        data.setdefault("allegiance_race", data.get("race", "human"))
        data["monster_evolution_history"] = list(dict.fromkeys(map(str, data.get("monster_evolution_history", []))))
        data["monster_adaptations"] = list(dict.fromkeys(map(str, data.get("monster_adaptations", []))))
        data["monster_adaptation_progress"] = {
            str(key): max(0, int(count))
            for key, count in data.get("monster_adaptation_progress", {}).items()
        }
        data["monster_bloodline_imprints"] = list(dict.fromkeys(map(str, data.get("monster_bloodline_imprints", []))))
        data["monster_acquired_bloodline_traits"] = list(dict.fromkeys(
            map(str, data.get("monster_acquired_bloodline_traits", []))
        ))
        data["monster_generated_bloodline_traits"] = [
            copy_plain_data(row) for row in data.get("monster_generated_bloodline_traits", [])
            if isinstance(row, dict)
        ]
        data["monster_general_traits"] = list(dict.fromkeys(map(str, data.get("monster_general_traits", []))))
        data["monster_lineage_deeds"] = {
            str(key): max(0, int(count))
            for key, count in data.get("monster_lineage_deeds", {}).items()
        } if isinstance(data.get("monster_lineage_deeds", {}), dict) else {}
        saved_lineage = data.get("monster_custom_lineage")
        data["monster_custom_lineage"] = copy_plain_data(saved_lineage) if isinstance(saved_lineage, dict) else None
        saved_lineage_id = data.get("monster_custom_lineage_id")
        if not saved_lineage_id and isinstance(data["monster_custom_lineage"], dict):
            saved_lineage_id = data["monster_custom_lineage"].get("id")
        data["monster_custom_lineage_id"] = str(saved_lineage_id) if saved_lineage_id else None
        data["next_companion_conception_bonus"] = max(
            0.0, min(0.95, float(data.get("next_companion_conception_bonus", 0.0)))
        )
        saved_concealment = data.get("cultivation_concealment")
        from .secret_art_schema import decode_state as decode_secret_arts
        data['secret_art_state'] = decode_secret_arts(data.get('secret_art_state'))
        data["cultivation_concealment"] = (
            {
                "realm_index": max(0, int(saved_concealment.get("realm_index", 0))),
                "layer": max(1, int(saved_concealment.get("layer", 1))),
            }
            if isinstance(saved_concealment, dict) else None
        )
        saved_suppression = data.get("cultivation_suppression")
        data["cultivation_suppression"] = (
            copy_plain_data(saved_suppression) if isinstance(saved_suppression, dict) else None
        )
        technique = data.get("technique")
        data["technique"] = Technique(**technique) if technique else None
        if "path" not in data:
            data["path"] = data["technique"].path if data["technique"] else "dao"
        if "born_rootless" not in data:
            data["born_rootless"] = data.get("spirit_root") == "none"
        support = data.get("support_technique")
        data["support_technique"] = Technique(**support) if support else None
        body = data.get("body_technique")
        data["body_technique"] = Technique(**body) if body else None
        sense = data.get("divine_sense_technique")
        data["divine_sense_technique"] = Technique(**sense) if sense else None
        transformation = data.get("transformation_technique")
        data["transformation_technique"] = Technique(**transformation) if transformation else None
        if data["transformation_technique"]:
            data["transformation_technique"].initial_transformations = []
        data["known_transformations"] = list(dict.fromkeys(map(str, data.get("known_transformations", []))))
        data["transformation_mastery"] = {
            str(form_id): {
                "purity": max(0.0, min(1.0, float(progress.get("purity", 0.0)))),
                "stats": {
                    stat: max(0.0, min(1.0, float(progress.get("stats", {}).get(stat, progress.get("purity", 0.0)))))
                    for stat in ("might", "guard", "mobility", "sense", "sustain", "breach")
                },
                "material_id": str(progress.get("material_id", "")),
                "source_type": str(progress.get("source_type", "unknown")),
            }
            for form_id, progress in data.get("transformation_mastery", {}).items()
            if isinstance(progress, dict)
        }
        data["transformation_loadouts"] = {
            str(technique_id): {
                "stored": list(dict.fromkeys(map(str, loadout.get("stored", [])))),
                "active": list(dict.fromkeys(map(str, loadout.get("active", [])))),
            }
            for technique_id, loadout in data.get("transformation_loadouts", {}).items()
            if isinstance(loadout, dict)
        }
        data["divine_sense_experience"] = max(0.0, float(data.get("divine_sense_experience", 0.0)))
        data["divine_sense_rank"] = max(0, int(data.get("divine_sense_rank", 0)))
        data["prisoners"] = list(data.get("prisoners", []))
        data["puppets"] = list(data.get("puppets", []))
        data["foreign_souls"] = list(data.get("foreign_souls", []))
        data["devouring_breakthrough_bonus"] = max(0.0, float(data.get("devouring_breakthrough_bonus", 0.0)))
        data["next_thunder_damage_reduction"] = max(0.0, min(0.75, float(data.get("next_thunder_damage_reduction", 0.0))))
        data["immortal_power_converted"] = bool(data.get("immortal_power_converted", False))
        data["immortal_conversion_stage"] = max(0, min(5, int(data.get("immortal_conversion_stage", 0))))
        last_conversion_age = data.get("immortal_conversion_last_age")
        data["immortal_conversion_last_age"] = int(last_conversion_age) if last_conversion_age is not None else None
        data["immortal_conversion_checked_units"] = max(0, int(data.get("immortal_conversion_checked_units", 0)))
        data["combat_techniques"] = [Technique(**entry) for entry in data.get("combat_techniques", [])]
        data["known_techniques"] = [Technique(**entry) for entry in data.get("known_techniques", [])]
        for known in data["known_techniques"]:
            if known.category == "transformation":
                known.initial_transformations = []
        data["inventory"] = [Item.from_dict(item) for item in data.get("inventory", [])]
        mirrored_artifact_ids = {
            str(item.crafted_artifact_id) for item in data["inventory"] if item.crafted_artifact_id
        }
        for artifact in data["crafted_artifacts"]:
            artifact_id = str(artifact.get("id", ""))
            if not artifact_id or artifact_id in mirrored_artifact_ids:
                continue
            description = str(artifact.get("description", "")).strip()
            if not description:
                effect_text = "；".join(
                    str(row.get("description", "")).strip()
                    for row in artifact.get("material_effects", [])
                    if isinstance(row, dict) and str(row.get("description", "")).strip()
                )
                description = (
                    f"{artifact.get('quality_name', '')}{artifact.get('mold_name', '组合式法宝')}，"
                    "原有炼制属性、胎模规则与材料词条均按旧档保留。"
                    + (f" 材料器纹：{effect_text}" if effect_text else "")
                )
                artifact["description"] = description
            data["inventory"].append(Item(
                id=artifact_id,
                name=str(artifact.get("name", "无名法宝")),
                quantity=1,
                crafted_artifact_id=artifact_id,
                artifact_origin_id=artifact.get("artifact_origin_id"),
                description=description,
                tags=["artifact", "equipment", "crafted_artifact"],
            ))
            mirrored_artifact_ids.add(artifact_id)
        return cls(**data)


@dataclass
class HistoryRecord:
    event_id: str
    event_version: int
    age: int
    title: str
    choice_id: str | None
    result: str
    summary: str
    state_diff: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        # Scalar fields need no recursive dataclass traversal. Keep mutable values
        # detached so callers retain the same snapshot semantics as asdict.
        return {"event_id": self.event_id, "event_version": self.event_version,
                "age": self.age, "title": self.title, "choice_id": self.choice_id,
                "result": self.result, "summary": self.summary,
                "state_diff": copy.deepcopy(self.state_diff), "tags": list(self.tags)}


@dataclass
class GameState:
    id: str
    seed: int
    player: Player
    created_at: str
    updated_at: str
    rng_state: str = ""
    pending_event: dict[str, Any] | None = None
    generated_event_state: dict[str, Any] = field(default_factory=dict)
    trial_site_state: dict[str, Any] = field(default_factory=dict)
    dungeon_state: dict[str, Any] = field(default_factory=dict)
    history: list[HistoryRecord] = field(default_factory=list)
    sects: dict[str, SectState] = field(default_factory=dict)
    world_npcs: dict[str, SectNpc] = field(default_factory=dict)
    world_npc_template_ages: dict[str, int] = field(default_factory=dict)
    notable_npcs: dict[str, SectNpc] = field(default_factory=dict)
    relationship_npcs: dict[str, SectNpc] = field(default_factory=dict)
    inactive_npcs: dict[str, SectNpc] = field(default_factory=dict)
    encounter_npc_cache: list[dict[str, Any]] = field(default_factory=list)
    race_relations: dict[str, dict[str, Any]] = field(default_factory=dict)
    sect_relations: dict[str, dict[str, Any]] = field(default_factory=dict)
    story_trigger_attempts: dict[str, int] = field(default_factory=dict)
    family: SectState | None = None
    family_state: dict[str, Any] = field(default_factory=dict)
    player_bounties: list[dict[str, Any]] = field(default_factory=list)
    governance_actions: dict[str, int] = field(default_factory=dict)
    market_realm_index: int | None = None
    market_world: str | None = None
    market_location_id: str | None = None
    market_age: int | None = None
    market_offers: list[dict[str, Any]] = field(default_factory=list)
    economy_v2: dict[str, Any] = field(default_factory=dict)
    world_simulation: dict[str, Any] = field(default_factory=dict)
    map_journey: dict[str, Any] | None = None
    auction_state: dict[str, Any] = field(default_factory=dict)
    exchange_state: dict[str, Any] = field(default_factory=dict)
    exchange_sequence: int = 0
    merchant_state: dict[str, Any] = field(default_factory=dict)
    auction_sequence: int = 0
    debug_world_news: bool = False
    active_trial: dict[str, Any] | None = None
    diplomacy_unit: int = 0
    wars: list[dict[str, Any]] = field(default_factory=list)
    strategic_war_state: dict[str, Any] = field(default_factory=dict)
    upper_institutions: dict[str, Any] = field(default_factory=dict)
    spatial_state: dict[str, Any] = field(default_factory=dict)
    heavenly_court: dict[str, Any] = field(default_factory=dict)
    natal_artifact: dict[str, Any] = field(default_factory=dict)
    last_combat_report: dict[str, Any] | None = None
    ghost_parade: dict[str, Any] = field(default_factory=dict)
    # NPC arrays are compact, deterministic blueprints keyed by persistent NPC
    # id. They do not consume the player's material instances.
    npc_formations: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Optional politics and geographic territory freeze when the DLC is off.
    # Original faction resources remain the base game's authoritative treasury.
    intrigue_state: dict[str, Any] = field(default_factory=dict)
    # Additive DLC container: old saves default to an empty state and disabling
    # the package freezes it byte-for-byte.
    buddhist_state: dict[str, Any] = field(default_factory=dict)
    building_state: dict[str, Any] = field(default_factory=dict)
    sage_state: dict[str, Any] = field(default_factory=dict)
    # Optional Guixu Tide DLC state. All cycle, roster, treasure ownership and
    # active-session data lives under this one additive container so disabling
    # the package can freeze it without leaking state into unrelated systems.
    guixu_state: dict[str, Any] = field(default_factory=dict)
    # M0 remains empty until an explicit configuration command is committed.
    heavens_state: dict[str, Any] = field(default_factory=dict)
    # Optional Tianji artifact DLC state.  Generated definitions, knowledge,
    # unique-body ownership and sparse NPC holders are frozen together here.
    tianji_state: dict[str, Any] = field(default_factory=dict)
    doctrine_state: dict[str, Any] = field(default_factory=dict)
    mentorship_state: dict[str, Any] = field(default_factory=dict)
    authored_techniques: dict[str, Any] = field(default_factory=dict)
    yaochi_state: dict[str, Any] = field(default_factory=dict)
    monster_civilization_state: dict[str, Any] = field(default_factory=dict)
    settings: dict[str, bool] = field(default_factory=lambda: {
        "combat_popup": True,
        "achievement_popup": True,
        "auto_advance_player_wars": False,
        "guixu_event_popup": True,
        "court_election_popup": True,
        "silent_events": False,
        "economy_trust": False,
    })
    world_rules_version: int = 9
    created_with_game_version: str = BASE_GAME_VERSION
    last_saved_with_game_version: str = BASE_GAME_VERSION
    version: int = SAVE_SCHEMA_VERSION
    map_war_last_encounter_unit: int = -2
    npc_birth_counts: dict[str, int] = field(default_factory=dict)

    def next_npc_birth(self, origin: str) -> dict[str, Any]:
        """Allocate one reproducible roll for a newly created, dynamically identified NPC."""
        from .traits import birth
        index = self.npc_birth_counts.get(origin, 0)
        self.npc_birth_counts[origin] = index + 1
        return birth(self.seed, f"generated/{origin}/{index}")

    def __post_init__(self):
        if not isinstance(self.npc_birth_counts, dict) or any(
                not isinstance(k, str) or not k or type(v) is not int or v < 0
                for k, v in self.npc_birth_counts.items()):
            raise ValueError("人物出生计数无效")
        from .dungeon_schema import decode as decode_dungeons
        self.dungeon_state = decode_dungeons(self.dungeon_state)
        from .reputation import bind_scope
        bind_scope(self)
        self.building_state = decode_building_state(self.building_state)
        from .mentorship_schema import validate as validate_mentorship
        validate_mentorship(self.mentorship_state)
        validate_heavens_state(self.heavens_state)
        from .strategic_war_schema import validate_state as validate_strategic_war
        validate_strategic_war(self.strategic_war_state, self.wars)
        from .monster_civilization_content import validate_state
        validate_state(self.monster_civilization_state)
        # Runtime-only reference: no duplicated derived bonuses enter save data.
        self.player._modifier_context = self.buddhist_state
        bind_buildings(self)
        from .spatial_people import bind as bind_spatial_people
        bind_spatial_people(self, SectNpc)
        bind_custody(self, SectNpc)
        bind_relationships(self, SectNpc)
        validate_heavens_references(self)

    def link_relationship(self, seed):
        return bind_relationship(self, seed, SectNpc)

    def detain_person(self, seed, *, kind='prisoner'):
        return detain_person(self, seed, SectNpc, kind=kind)

    def to_dict(self, *, compact_npcs=False) -> dict[str, Any]:
        validate_heavens_state(self.heavens_state)
        from .mentorship_schema import validate as validate_mentorship
        validate_mentorship(self.mentorship_state)
        decode_building_state(self.building_state)
        from .strategic_war_schema import validate_state as validate_strategic_war
        validate_strategic_war(self.strategic_war_state, self.wars)
        validate_heavens_references(self)
        document = {
            "id": self.id,
            "seed": self.seed,
            "npc_birth_counts": dict(self.npc_birth_counts),
            "voisinage_schema": 1,
            "player": self.player.to_dict(),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "rng_state": self.rng_state,
            "pending_event": self.pending_event,
            "generated_event_state": decode_generated_event_state(self.generated_event_state),
            "trial_site_state": decode_trial_site_state(self.trial_site_state),
            "dungeon_state": copy_plain_data(self.dungeon_state),
            "history": [record.to_dict() for record in self.history],
            "sects": {sect_id: sect.to_dict(compact_npcs=compact_npcs) for sect_id, sect in self.sects.items()},
            "world_npcs": {npc_id: npc.to_dict(compact=compact_npcs) for npc_id, npc in self.world_npcs.items()},
            "world_npc_template_ages": self.world_npc_template_ages,
            "notable_npcs": {npc_id: npc.to_dict(compact=compact_npcs) for npc_id, npc in self.notable_npcs.items()},
            "relationship_npcs": {key: npc.to_dict(compact=compact_npcs) for key, npc in self.relationship_npcs.items()},
            "inactive_npcs": {key: npc.to_dict(compact=compact_npcs) for key, npc in self.inactive_npcs.items()},
            "encounter_npc_cache": self.encounter_npc_cache,
            "race_relations": self.race_relations,
            "sect_relations": self.sect_relations,
            "story_trigger_attempts": self.story_trigger_attempts,
            "family": self.family.to_dict(compact_npcs=compact_npcs) if self.family else None,
            "family_state": copy.deepcopy(self.family_state),
            "player_bounties": self.player_bounties,
            "governance_actions": self.governance_actions,
            "market_realm_index": self.market_realm_index,
            "market_world": self.market_world,
            "market_location_id": self.market_location_id,
            "market_age": self.market_age,
            "market_offers": self.market_offers,
            "economy_v2": self.economy_v2,
            "world_simulation": self.world_simulation,
            "map_journey": self.map_journey,
            "auction_state": self.auction_state,
            "exchange_state": self.exchange_state,
            "exchange_sequence": self.exchange_sequence,
            "merchant_state": self.merchant_state,
            "auction_sequence": self.auction_sequence,
            "debug_world_news": self.debug_world_news,
            "active_trial": self.active_trial,
            "diplomacy_unit": self.diplomacy_unit,
            "wars": self.wars,
            "strategic_war_state": copy.deepcopy(self.strategic_war_state),
            "upper_institutions": self.upper_institutions,
            "spatial_state": self.spatial_state,
            "heavenly_court": self.heavenly_court,
            "natal_artifact": self.natal_artifact,
            "last_combat_report": self.last_combat_report,
            "ghost_parade": self.ghost_parade,
            "npc_formations": self.npc_formations,
            "intrigue_state": self.intrigue_state,
            "buddhist_state": self.buddhist_state,
            "building_state": self.building_state,
            "sage_state": self.sage_state,
            "guixu_state": self.guixu_state,
            "heavens_state": decode_heavens_state(self.heavens_state),
            "tianji_state": self.tianji_state,
            "yaochi_state": self.yaochi_state,
            "monster_civilization_state": copy.deepcopy(self.monster_civilization_state),
            "doctrine_state": self.doctrine_state,
            "mentorship_state": self.mentorship_state,
            "authored_techniques": self.authored_techniques,
            "settings": self.settings,
            "map_war_last_encounter_unit": self.map_war_last_encounter_unit,
            "world_rules_version": self.world_rules_version,
            "created_with_game_version": self.created_with_game_version,
            "last_saved_with_game_version": self.last_saved_with_game_version,
            "version": self.version,
        }

        normalize_relationship_document(document)
        return document

    def __deepcopy__(self, memo):
        # Preview clones must not run document decoding or session preparation.
        clone = object.__new__(type(self))
        memo[id(self)] = clone
        for key, value in self.__dict__.items():
            setattr(clone, key, copy.deepcopy(value, memo))
        bind_relationships(clone, SectNpc, labels=getattr(self, '_relationship_labels', None))
        return clone

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> GameState:
        from .save_schema import schema_version, migration_path
        migration_path(schema_version(value))
        player_data = value.get("player")
        if not isinstance(player_data, dict) or "trait_state" not in player_data:
            raise ValueError("结构 13 人物缺少特质记录")
        from .combat_attributes import validate_profile
        slots = ("technique", "support_technique", "body_technique", "divine_sense_technique", "transformation_technique")
        books = [player_data.get(key) for key in slots]
        books.extend(player_data.get("combat_techniques", ()))
        books.extend(player_data.get("known_techniques", ()))
        for entry in books:
            if entry is not None:
                validate_profile(entry.get("damage_profile"))
        for item in player_data.get("inventory", ()):
            if {"equipment","artifact"}.intersection(item.get("tags", ())):
                validate_profile(item.get("damage_profile"))
        value = normalize_content_references(value)
        for entry in value.get("encounter_npc_cache", ()):
            raw = entry.get("npc", {})
            if "loadout_version" in raw:
                if raw.get("id") != entry.get("id"):
                    raise ValueError("遭遇人物身份不一致")
                SectNpc.from_dict(raw)
        from .reputation import decode_pending
        value['pending_event'] = decode_pending(value.get('pending_event'))
        from .economy_schema import validate_economy
        validate_economy(value.get('economy_v2', {}), value.get('merchant_state', {}), value)
        from .regional_schema import validate as validate_regional
        validate_regional(value)
        if not value.get("voisinage_schema"):
            from .system.combat.migration import migrate
            value = migrate(value)
        return cls(
            dungeon_state=copy_plain_data(value.get("dungeon_state", {})),
            id=value["id"],
            seed=value["seed"],
            player=Player.from_dict({"immortal_trace_rng": value["seed"], **value["player"]}),
            created_at=value["created_at"],
            updated_at=value["updated_at"],
            rng_state=value.get("rng_state", ""),
            pending_event=value.get("pending_event"),
            generated_event_state=decode_generated_event_state(value.get("generated_event_state", {})),
            trial_site_state=decode_trial_site_state(value.get("trial_site_state", {})),
            history=[HistoryRecord(**entry) for entry in value.get("history", [])],
            sects={sect_id: SectState.from_dict(sect) for sect_id, sect in value.get("sects", {}).items()},
            world_npcs={npc_id: SectNpc.from_dict(npc) for npc_id, npc in value.get("world_npcs", {}).items()},
            world_npc_template_ages={str(npc_id): int(age) for npc_id, age in value.get("world_npc_template_ages", {}).items()},
            notable_npcs={npc_id: SectNpc.from_dict(npc) for npc_id, npc in value.get("notable_npcs", {}).items()},
            relationship_npcs={key: SectNpc.from_dict(npc) for key, npc in value.get("relationship_npcs", {}).items()},
            inactive_npcs={key: SectNpc.from_dict(npc) for key, npc in value.get("inactive_npcs", {}).items()},
            encounter_npc_cache=list(value.get("encounter_npc_cache", [])),
            race_relations=dict(value.get("race_relations", {})),
            sect_relations=dict(value.get("sect_relations", {})),
            story_trigger_attempts={str(key): int(count) for key, count in value.get("story_trigger_attempts", {}).items()},
            family=SectState.from_dict(value["family"]) if value.get("family") else None,
            family_state=copy_plain_data(value.get("family_state", {})),
            player_bounties=list(value.get("player_bounties", [])),
            governance_actions={str(key): int(age) for key, age in value.get("governance_actions", {}).items()},
            market_realm_index=value.get("market_realm_index"),
            market_world=value.get("market_world"),
            market_location_id=value.get("market_location_id"),
            market_age=value.get("market_age"),
            market_offers=value.get("market_offers", []),
            economy_v2=copy_plain_data(value.get("economy_v2", {})),
            world_simulation=copy_plain_data(value.get("world_simulation", {})),
            map_journey=copy_plain_data(value.get("map_journey")),
            auction_state=dict(value.get("auction_state", {})),
            exchange_state=dict(value.get("exchange_state", {})),
            exchange_sequence=int(value.get("exchange_sequence", 0)),
            merchant_state=copy_plain_data(value.get("merchant_state", {})),
            auction_sequence=int(value.get("auction_sequence", 0)),
            debug_world_news=bool(value.get("debug_world_news", False)),
            active_trial=value.get("active_trial"),
            diplomacy_unit=int(value.get("diplomacy_unit", 0)),
            wars=list(value.get("wars", [])),
            strategic_war_state=copy_plain_data(value.get("strategic_war_state", {})),
            upper_institutions=copy_plain_data(value.get("upper_institutions", {})),
            spatial_state=copy_plain_data(value.get("spatial_state", {})),
            authored_techniques=validate_authored_library(copy_plain_data(value.get('authored_techniques', {}))),
            heavenly_court=dict(value.get("heavenly_court", {})),
            natal_artifact=dict(value.get("natal_artifact", {})),
            last_combat_report=value.get("last_combat_report"),
            ghost_parade=copy_plain_data(value.get("ghost_parade", {})),
            npc_formations={
                str(npc_id): copy_plain_data(formation)
                for npc_id, formation in value.get("npc_formations", {}).items()
                if isinstance(formation, dict)
            } if isinstance(value.get("npc_formations", {}), dict) else {},
            intrigue_state=copy_plain_data(value.get("intrigue_state", {}))
            if isinstance(value.get("intrigue_state", {}), dict) else {},
            buddhist_state=copy_plain_data(value.get("buddhist_state", {})) if isinstance(value.get("buddhist_state", {}), dict) else {},
            building_state=decode_building_state(value.get("building_state", {})),
            sage_state=copy_plain_data(value.get("sage_state", {}))
            if isinstance(value.get("sage_state", {}), dict) else {},
            guixu_state=copy_plain_data(value.get("guixu_state", {}))
            if isinstance(value.get("guixu_state", {}), dict) else {},
            heavens_state=decode_heavens_state(value.get("heavens_state", {})),
            tianji_state=copy_plain_data(value.get("tianji_state", {}))
            if isinstance(value.get("tianji_state", {}), dict) else {},
            yaochi_state=copy_plain_data(value.get('yaochi_state', {})) if isinstance(value.get('yaochi_state', {}), dict) else {},
            monster_civilization_state=copy_plain_data(value.get('monster_civilization_state', {})),
            doctrine_state=copy_plain_data(value.get("doctrine_state", {}))
            if isinstance(value.get("doctrine_state", {}), dict) else {},
            mentorship_state=copy_plain_data(value.get("mentorship_state", {})),
            settings={
                "combat_popup": bool(value.get("settings", {}).get("combat_popup", True)),
                "achievement_popup": bool(value.get("settings", {}).get("achievement_popup", True)),
                "auto_advance_player_wars": bool(value.get("settings", {}).get("auto_advance_player_wars", False)),
                "guixu_event_popup": bool(value.get("settings", {}).get("guixu_event_popup", True)),
                "court_election_popup": bool(value.get("settings", {}).get("court_election_popup", True)),
                "silent_events": bool(value.get("settings", {}).get("silent_events", False)),
                "economy_trust": bool(value.get("settings", {}).get("economy_trust", False)),
            },
            world_rules_version=value.get("world_rules_version", 1),
            map_war_last_encounter_unit=int(value.get("map_war_last_encounter_unit", -2)),
            created_with_game_version=str(value.get("created_with_game_version", "pre-1.0.0")),
            last_saved_with_game_version=str(value.get("last_saved_with_game_version", "pre-1.0.0")),
            version=value.get("version", 1),
            npc_birth_counts=copy_plain_data(value.get("npc_birth_counts", {})),
        )
