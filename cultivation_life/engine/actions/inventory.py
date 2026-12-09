from __future__ import annotations

from ...system.path_modifiers import adjusted_cost

import copy
import math
from typing import Any
from ...content_identifiers import canonical_content_id
from ...content_registry import (
    restricted_acquisition,
    natural_market_acquisition_allowed,
    ITEM_CATALOG,
    REALMS,
    TECHNIQUE_CATALOG,
    TECHNIQUE_ELEMENT_NAMES,
    TRANSFORMATION_CATALOG,
    WORLD_SYSTEMS,
)
from ...models import HistoryRecord
from ...rules import (
    add_item,
    assign_technique,
    has_item,
    acquire_technique,
    max_hp,
    max_mp,
    breakthrough_opportunity_required,
    realm,
    remove_item,
    merge_technique_copies,
    upgrade_known_technique,
)
from ...system.transformation_system import (
    absorption_gain,
    ensure_transformation_state,
    form_stat_progress,
    forms_are_incompatible,
    transformation_technique_limits,
)
from ...runtime import now_iso
from ...guixu_items import recovery_profile
from ...system.ghost_system import (
    ensure_ghost_cultivation_state,
    ghost_cultivation_active,
    grant_intrinsic_growth,
)
from ..dependencies import InventoryDependencies


def use_item(deps: InventoryDependencies, game_id: str, item_id: str) -> dict[str, Any]:
    from ...npc_development_content import definitions
    if item_id in definitions():
        raise ValueError('这是NPC培养专材，请在独立培养窗口选择对象后使用')
    item_id = canonical_content_id(item_id)
    game = deps._load(game_id)
    if not game.player.alive:
        raise ValueError("此生已经结束")
    item = ITEM_CATALOG.get(item_id)
    if item is None and item_id.startswith('SPATIAL_'):
        item = next((i for i in game.player.inventory if i.id==item_id and 'spatial_exclusive' in i.tags), None)
        if item is not None:
            if game.pending_event or game.active_trial:
                raise ValueError('请先处理当前事件或劫战')
            from ...rules import opportunity_required
            remove_item(game.player,item_id)
            deps._add_opportunity(game.player, opportunity_required(game.player)*.1)
            game.history.append(HistoryRecord('SYS_SPATIAL_CONSUME',1,game.player.age,'炼化空间资材',item_id,'consumed',
                f'炼化{item.name}，获得当前境界一成机缘。',{},['spatial','item']))
            deps.store.save(game)
            return deps.present(game)
    if item is None and item_id.startswith('RELIC_'):
        item = next((i for i in game.player.inventory if i.id == item_id and 'generated_loot' in i.tags), None)
    if item is None and item_id.startswith('dungeon:'):
        from ...dungeon_schema import all_rewards
        claimed = any(item_id in site['claims'] and any(r['id']==item_id and r['kind']=='pill' for r in all_rewards(site))
                      for site in game.dungeon_state.get('instances',{}).values())
        if claimed:item=next((i for i in game.player.inventory if i.id==item_id),None)
    if not item or not has_item(game.player, item_id):
        raise ValueError("物品不存在")
    from ...economy_content import specification
    economic=specification(item_id)
    if economic and economic['raw'] and economic['role'].startswith('core_'):
        economic = dict(economic, use='core')
    if economic and economic['use'] in {'healing','cultivation','longevity','breakthrough','core'}:
        if economic['grade']!=max(1,game.player.realm_index):
            raise ValueError('标准丹药须与当前真实境界同阶，不能以低阶丹药供养高阶修士')
    if game.player.cultivation_suppression and item.breakthrough_bonus > 0:
        raise ValueError("压制修为期间不能服用突破丹药")
    if ghost_cultivation_active(game.player) and item.breakthrough_bonus > 0:
        scope_type = str(item.breakthrough_scope or "").split(":", 1)[0]
        if game.player.realm_index < 4:
            raise ValueError("凝婴入体前，阴魂无法承受突破丹药；达到元婴期后方可服用当前境界适用的小境界丹药。")
        if scope_type == "major" and game.player.realm_index < 6:
            raise ValueError("炼虚以前魂婴尚不能借丹药跨越大境界；达到炼虚期后方可服用当前境界适用的大境界丹药。")
    if game.pending_event:
        if (game.active_trial or {}).get('snapshot'):
            raise ValueError('仙境劫战已经开始，不能在续战间隙补充物品；请继续当前交锋')
        if not game.active_trial or (item.trial_restore_hp <= 0 and item.trial_restore_mp <= 0):
            raise ValueError("当前事件中只能使用渡劫恢复道具")
        remove_item(game.player, item_id)
        hp_gain = max_hp(game.player) * float(item.trial_restore_hp)
        mp_gain = max_mp(game.player) * float(item.trial_restore_mp)
        game.player.hp = min(max_hp(game.player), game.player.hp + hp_gain)
        game.player.mp = min(max_mp(game.player), game.player.mp + mp_gain)
        game.history.append(HistoryRecord(
            "SYS_TRIAL_RECOVERY", 1, game.player.age, "劫中服药", item_id, "recovered",
            f"你在劫隙中使用{item.name}，恢复 HP {hp_gain:.0f}、MP {mp_gain:.0f}。",
            {"hp_gain": hp_gain, "mp_gain": mp_gain}, ["system", "item", "tribulation"],
        ))
    elif 'dungeon_medicine' in item.tags:
        from ...dungeon_medicines import consume
        summary=consume(game.player,item)
        game.history.append(HistoryRecord('SYS_CAVERN_PILL',1,game.player.age,'炼化遗丹',item.id,'consumed',summary,{},['item','dungeon']))
    elif item.id == "qilin_blessing_elixir":
        if game.player.guaranteed_progeny:
            raise ValueError("口服液的药力仍在，等待下一次有效缠绵即可")
        remove_item(game.player, item_id)
        game.player.guaranteed_progeny = True
        game.history.append(HistoryRecord(
            "SYS_GUARANTEED_PROGENY", 1, game.player.age, "英姿神武", item_id, "activated",
            f"你服下{item.name}：下一次有效缠绵必定诞下后代，无视境界不育，后代必为单灵根或变异灵根。",
            {}, ["system", "item", "family", "offspring"],
        ))
    elif item.conception_bonus > 0:
        companion = game.player.dao_companion
        if not companion or not companion.get("alive", True):
            raise ValueError("须先有一位仍在世的道侣，才能服用此类孕育丹药")
        if game.player.next_companion_conception_bonus > 0:
            raise ValueError("下一次缠绵的孕育药力尚未消散，不能重复服用")
        remove_item(game.player, item_id)
        bonus = min(0.95, float(item.conception_bonus))
        game.player.next_companion_conception_bonus = bonus
        game.history.append(HistoryRecord(
            "SYS_USE_CONCEPTION_PILL", 1, game.player.age, "服丹蕴嗣", item_id, "activated",
            f"你服下{item.name}，下一次与道侣缠绵时的孕育概率 +{bonus:.0%}。",
            {"bonus": bonus}, ["system", "item", "family", "offspring"],
        ))
    elif 'dungeon_restorative' in item.tags:
        remove_item(game.player,item_id)
        hp_gain=max_hp(game.player)*item.trial_restore_hp
        mp_gain=max_mp(game.player)*item.trial_restore_mp
        if item.recovery_hp_limit is not None:hp_gain=min(hp_gain,item.recovery_hp_limit)
        if item.recovery_mp_limit is not None:mp_gain=min(mp_gain,item.recovery_mp_limit)
        hp_gain=min(hp_gain,max(0,max_hp(game.player)-game.player.hp))
        mp_gain=min(mp_gain,max(0,max_mp(game.player)-game.player.mp))
        game.player.hp=min(max_hp(game.player),game.player.hp+hp_gain)
        game.player.mp=min(max_mp(game.player),game.player.mp+mp_gain)
        gain=deps._add_opportunity(game.player,item.opportunity_bonus)
        game.history.append(HistoryRecord('SYS_DUNGEON_RECOVERY',1,game.player.age,'服用探境灵药',
            item_id,'consumed',f'服下{item.name}，恢复气血、法力并获得 {gain:g} 机缘。',
            {'hp_gain':hp_gain,'mp_gain':mp_gain,'opportunity_gain':gain},['system','item','dungeon']))
    elif item.permanent_intrinsic_hp_bonus > 0 or item.permanent_intrinsic_mp_bonus > 0:
        player = game.player
        ensure_ghost_cultivation_state(player)
        hp_gain = max(0.0, float(item.permanent_intrinsic_hp_bonus))
        mp_gain = max(0.0, float(item.permanent_intrinsic_mp_bonus))
        remove_item(player, item_id)
        player.permanent_intrinsic_hp_bonus += hp_gain
        player.permanent_intrinsic_mp_bonus += mp_gain
        grant_intrinsic_growth(player, hp_gain, mp_gain)
        game.history.append(HistoryRecord(
            "SYS_USE_PERMANENT_INTRINSIC_PILL", 1, player.age, "本源新生", item_id, "strengthened",
            f"你服下{item.name}，永久获得本体 HP +{hp_gain:g}、MP +{mp_gain:g}；既有魂蚀损失没有恢复。",
            {"intrinsic_hp_gain": hp_gain, "intrinsic_mp_gain": mp_gain},
            ["system", "item", "pill", "intrinsic", "permanent"],
        ))
    elif "guixu_consumable" in item.tags:
        remove_item(game.player, item_id)
        recovery, opportunity = recovery_profile(item)
        hp_gain = max_hp(game.player) * recovery
        mp_gain = max_mp(game.player) * recovery
        opportunity_gain = REALMS[game.player.realm_index].opportunity_base * opportunity
        game.player.hp = min(max_hp(game.player), game.player.hp + hp_gain)
        game.player.mp = min(max_mp(game.player), game.player.mp + mp_gain)
        opportunity_gain = deps._add_opportunity(game.player, opportunity_gain)
        game.history.append(HistoryRecord(
            "SYS_USE_GUIXU_CONSUMABLE", 1, game.player.age, "服用归墟奇物", item_id, "consumed",
            f"你使用{item.name}，恢复 HP {hp_gain:.0f}、MP {mp_gain:.0f}，并获得机缘 {opportunity_gain:.1f}。",
            {"hp_gain": round(hp_gain, 1), "mp_gain": round(mp_gain, 1),
             "opportunity_gain": round(opportunity_gain, 1)},
            ["system", "item", "guixu", "consumable"],
        ))
    elif "guixu_tide" in item.tags and "spirit_plant" in item.tags:
        remove_item(game.player, item_id)
        recovery, opportunity = recovery_profile(item)
        hp_gain = max_hp(game.player) * recovery
        mp_gain = max_mp(game.player) * recovery
        opportunity_gain = REALMS[game.player.realm_index].opportunity_base * opportunity
        game.player.hp = min(max_hp(game.player), game.player.hp + hp_gain)
        game.player.mp = min(max_mp(game.player), game.player.mp + mp_gain)
        opportunity_gain = deps._add_opportunity(game.player, opportunity_gain)
        game.history.append(HistoryRecord(
            "SYS_REFINE_GUIXU_PLANT", 1, game.player.age, "炼化归墟灵植", item_id, "refined",
            f"你炼化{item.name}，恢复 HP {hp_gain:.0f}、MP {mp_gain:.0f}，并获得机缘 {opportunity_gain:.1f}。",
            {"hp_gain": round(hp_gain, 1), "mp_gain": round(mp_gain, 1),
             "opportunity_gain": round(opportunity_gain, 1)},
            ["system", "item", "guixu", "spirit_plant"],
        ))
    elif item.breakthrough_bonus > 0 and item.breakthrough_scope:
        paths={'dao','demonic','monster','ghost','buddhist','confucian'}.intersection(item.tags)
        if paths and game.player.path not in paths:raise ValueError('此丹与你所修道途不合')
        if 'celestial' in item.tags and (game.player.world != 'celestial' or game.player.sealed_cultivation):
            raise ValueError('仙家破境丹须在仙界、真实修为未受封印时服用')
        if game.player.path == "demonic":
            raise ValueError("魔修不能依靠突破丹药提高自身突破率；可将丹药用于培养傀儡或弟子")
        scope_type, source_text = item.breakthrough_scope.split(":", 1)
        if game.player.path == "monster" and scope_type == "major" and deps.bloodline_content_available():
            raise ValueError("妖修大境界由血脉条件与生命经历决定，突破丹药不会开启进化路线")
        if int(source_text) != game.player.realm_index:
            raise ValueError("这枚丹药不适用于当前境界")
        if scope_type == "major" and game.player.layer < realm(game.player).layers:
            raise ValueError("尚未抵达大境界瓶颈，不能提前服用此丹")
        if scope_type == "minor" and not (
            (game.player.awaiting_minor_breakthrough or (game.player.world == 'celestial' and game.player.realm_index >= 9))
            and deps._manual_breakthrough_kind(game.player) == 'minor'
            and game.player.opportunity >= breakthrough_opportunity_required(game.player)
        ):
            raise ValueError("此丹须满足本层冲关条件、备足机缘后服用；仙界还须贯通本层三脉")
        if item_id in game.player.active_breakthrough_aids:
            raise ValueError("本次冲关已经服用过同一种丹药")
        remove_item(game.player, item_id)
        game.player.active_breakthrough_aids.append(item_id)
        game.history.append(HistoryRecord(
            "SYS_USE_BREAKTHROUGH_PILL", 1, game.player.age, "服丹备关", item_id, "activated",
            f"你服下{item.name}，下次对应突破成功率 +{item.breakthrough_bonus:.0%}。",
            {"scope": item.breakthrough_scope, "bonus": item.breakthrough_bonus}, ["system", "item", "breakthrough"],
        ))
    elif item.root_grant:
        is_zique = item_id.startswith("zique_")
        is_moque = item_id.startswith("moque_")
        is_yaoque = item_id.startswith("yaoque_")
        is_mingque = item_id.startswith("mingque_")
        if is_zique and (game.player.world != "spirit" or game.player.realm_index < 5):
            raise ValueError("紫阙玉书须在灵界达到化神期后方能参悟")
        if is_moque and (game.player.world != "true_demon" or game.player.realm_index < 5):
            raise ValueError("魔阙天书须在真魔界达到化魔期后方能参悟")
        if is_yaoque and (game.player.world not in {"monster_realm", "phantom_underworld"} or game.player.realm_index < 5):
            raise ValueError("妖阙天书须在妖界或幻冥界达到化神期后方能参悟")
        if is_mingque and (game.player.world != "hell" or game.player.realm_index < 5):
            raise ValueError("冥阙魂书须在地狱界达到化神期后方能参悟")
        if not any((is_zique, is_moque, is_yaoque, is_mingque)) and game.player.realm_index < 4:
            raise ValueError("上面记载的法门或者材料不是你现阶段能集齐的")
        affinity = item.root_grant
        if affinity in game.player.additional_roots or affinity in deps._base_affinities(game.player):
            raise ValueError("你已经拥有对应灵根")
        remove_item(game.player, item_id)
        game.player.additional_roots.append(str(affinity))
        summary = f"你依《{item.name}》补全了{TECHNIQUE_ELEMENT_NAMES[str(affinity)]}灵根；原有灵根效率保持不变。"
        game.history.append(HistoryRecord(
            (
                "SYS_USE_MOQUE" if is_moque else "SYS_USE_ZIQUE" if is_zique
                else "SYS_USE_YAOQUE" if is_yaoque else "SYS_USE_MINGQUE" if is_mingque
                else "SYS_USE_JINQUE"
            ), 1, game.player.age,
            (
                "魔阙补灵" if is_moque else "紫阙补灵" if is_zique
                else "妖阙补灵" if is_yaoque else "冥阙补灵" if is_mingque
                else "补全天缺"
            ), item_id, "root_added", summary,
            {"additional_root": affinity}, ["system", "item", "root"],
        ))
    elif economic and economic['use'] == 'talisman':
        if game.active_trial or game.player.imprisonment or game.player.ghost_captor:
            raise ValueError('当前状态不能收入符箓')
        from ...common_talisman_content import product
        from ...system.talismans import receive
        remove_item(game.player, item_id)
        owned = receive(game.player, product(item_id, economic['world'], economic['grade'], economic['template'], item.name))
        game.history.append(HistoryRecord('SYS_COMMON_TALISMAN',1,game.player.age,'收入通用符箓',item_id,
            'received',f"将{item.name}收入符箓，可调用 {owned['uses']} 次，当前停用。",{},['system','item','talisman']))
    elif economic and economic['use'] in {'cultivation','longevity','core'}:
        from ...system.economy.state import ensure_state
        ensure_state(game)
        personal=game.economy_v2['personal']
        if economic['use']=='longevity':
            if game.player.lifespan is None:
                raise ValueError('当前境界已无自然寿元上限，无需延寿丹')
            span=REALMS[game.player.realm_index].lifespan
            if not span:raise ValueError('当前境界不适用延寿丹')
            cap=int(span[1]*.1)
            used=personal.get('longevity_used',0)
            gain=min(5,max(0,cap-used))
            if not gain:raise ValueError('累计延寿药力已达本境界上限，不能反复服丹无限延寿')
            game.player.lifespan+=gain;personal['longevity_used']=used+gain
            summary=f'服下{item.name}，寿元增加 {gain} 年。'
        else:
            if personal.get('medicine_year')==game.player.age:
                raise ValueError('本年养元药力尚未消化，请在时间推进后再服用')
            personal['medicine_year']=game.player.age
            if economic['use'] == 'core' and economic['role'] in {'core_blood', 'core_soul'}:
                field, maximum = ('hp', max_hp(game.player)) if economic['role'] == 'core_blood' else ('mp', max_mp(game.player))
                fixed = float(WORLD_SYSTEMS['common_core_effects'][field][economic['grade']-1])
                gain = max(0, min(maximum - getattr(game.player, field), fixed))
                setattr(game.player, field, getattr(game.player, field) + gain)
                summary=f'服下{item.name}，恢复 {field.upper()} {gain:.1f}。'
            else:
                amount = (float(WORLD_SYSTEMS['common_core_effects']['opportunity'][economic['grade']-1])
                          if economic['use'] == 'core' else REALMS[game.player.realm_index].opportunity_base*.02)
                gain=deps._add_opportunity(game.player,amount,apply_efficiency=economic['use'] != 'core')
                summary=f'服下{item.name}，获得机缘 {gain:.1f}。'
        remove_item(game.player,item_id)
        game.history.append(HistoryRecord('SYS_ECONOMIC_MEDICINE',1,game.player.age,'服用标准丹药',item_id,
            'consumed',summary,{'gain':gain},['system','item','economy']))
    elif (item_id == "healing_pill" or economic and economic['use']=='healing') and remove_item(game.player, item_id):
        restored = max(0, min(max_hp(game.player)-game.player.hp, max_hp(game.player) * (.12 if economic else .35)))
        mp_gain = max(0, min(max_mp(game.player)-game.player.mp, max_mp(game.player) * .06)) if economic else 0
        game.player.hp = min(max_hp(game.player), game.player.hp + restored)
        game.player.mp = min(max_mp(game.player), game.player.mp + mp_gain)
        game.history.append(HistoryRecord(
            "SYS_USE_ITEM", 1, game.player.age, "服用丹药", item_id, "healed",
            f"服下{item.name}，恢复 HP {restored:.0f}" + (f"、MP {mp_gain:.0f}" if economic else '') + '。',
            {"hp": round(restored, 1), "mp": round(mp_gain, 1)}, ["system", "item"],
        ))
    else:
        raise ValueError("该物品当前不能使用")
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def buy_market_offer(deps: InventoryDependencies, game_id: str, offer_id: str) -> dict[str, Any]:
    game = deps._load(game_id)
    if game.pending_event:
        raise ValueError("请先处理当前事件")
    if game.player.realm_index == 0:
        raise ValueError("凡人无法进入修仙坊市")
    offer = next((entry for entry in game.market_offers if entry["id"] == offer_id), None)
    if not offer or offer.get("sold"):
        raise ValueError("该货物已经售出或不在本期坊市")
    if restricted_acquisition(str(offer["kind"]), str(offer["content_id"])):
        raise ValueError("此物只能通过其专属来源获得，不能在坊市购买")
    if not natural_market_acquisition_allowed(str(offer["kind"]), str(offer["content_id"])):
        raise ValueError("该功法不在坊市直售范围，请通过其他途径获取")
    if offer.get("world", "human") != game.player.world:
        raise ValueError("此物不属于当前世界的坊市货池")
    from ...npc_development_content import definitions as training_materials, allowed as training_material_allowed
    if offer['content_id'] in training_materials() and not training_material_allowed(offer['content_id'],game.player.world):
        raise ValueError('该NPC专材未在当前界面开放投放')
    from ...system.economy.local_market import pay_shelf, shelf_price, require_access
    require_access(game)
    if offer.get('location_id') != game.player.location_id:
        raise ValueError('该货物不在当前地点')
    price = adjusted_cost(game, shelf_price(game, offer), "market")
    pay_shelf(game, offer, price)
    if offer["kind"] == "crafting_material":
        summary = deps._buy_crafting_material_offer(game, offer, price)
    elif offer["kind"] == "formation_material":
        summary = deps._buy_formation_material_offer(game, offer, price)
    elif offer["kind"] == "formation_supply":
        summary = deps._buy_formation_supply_offer(game, offer, price)
    elif offer["kind"] in {"item", "puppet_material", "talisman_material"}:
        add_item(game.player, offer["content_id"])
        summary = f"你在{offer['market_name']}支付 {price} 枚灵石，购得{offer['name']}。"
    else:
        learned = acquire_technique(game.player, TECHNIQUE_CATALOG[offer["content_id"]])
        destination = "已悟功法" if learned else "包裹，可用于升级"
        summary = f"你在{offer['market_name']}支付 {price} 枚灵石，购得《{offer['name']}》传承玉简，收入{destination}。"
    offer["sold"] = True
    offer["locked"] = False
    game.history.append(HistoryRecord(
        "SYS_MARKET_BUY", 1, game.player.age, "坊市交易", offer_id, "purchased", summary,
        {"spirit_stone": -price, "content_id": offer["content_id"]}, ["system", "market"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def equip_known_technique(deps: InventoryDependencies, game_id: str, technique_id: str, slot: str) -> dict[str, Any]:
    technique_id = canonical_content_id(technique_id)
    game = deps._load(game_id)
    if game.pending_event:
        raise ValueError("请先处理当前事件")
    if game.active_trial:
        raise ValueError("劫战尚未结束，无法调整功法")
    known = next((technique for technique in game.player.known_techniques if technique.id == technique_id), None)
    if not known:
        raise ValueError("你尚未掌握这部功法")
    if slot in {'duel', 'duel_remove'}:
        if not game.player.alive or game.player.imprisonment or game.active_trial:
            raise ValueError('当前状态无法调整斗法功法')
        from ...system.duel_techniques import select
        select(game.player, technique_id, remove=slot == 'duel_remove')
    else:
        assign_technique(game.player, copy.deepcopy(known), slot)
    slot_name = {
        "main": "主修", "support": "辅修", "combat": "战斗", "body": "炼体",
        "divine_sense": "神识", "transformation": "变身",
        "duel": "斗法", "duel_remove": "移出斗法",
    }.get(slot)
    if not slot_name:
        raise ValueError("未知功法槽位")
    game.history.append(HistoryRecord(
        "SYS_EQUIP_KNOWN_TECHNIQUE", 1, game.player.age, "重整功法", technique_id, "equipped",
        (f"你将《{known.name}》移出斗法功法。" if slot == 'duel_remove' else f"你将《{known.name}》配置为{slot_name}功法。"), {"slot": slot, "technique_id": technique_id},
        ["system", "technique"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def configure_trait(deps: InventoryDependencies, game_id, action, key):
    game = deps._load(game_id)
    p = game.player
    if game.pending_event or game.active_trial or not p.alive or p.imprisonment or p.ghost_captor:
        raise ValueError("当前状态无法调整特质")
    from ...traits import SPECIAL_EFFECTS, active, wash, mastery
    from ...combat_attributes import FIVE
    from ...system.combat_loadout import player_attributes
    if action == "wash":
        wash(p, key)
    elif action == "study":
        from ...system.trait_study import study
        study(game, p, key)
    elif action == "refine":
        trait = p.trait_state.get("mastery", {}).get(key)
        if not trait or key in active(p).get(trait, ()) or not mastery(p, key):
            raise ValueError("该来源未大成、已经凝成或与当前特质冲突")
    elif action == "ward" and key in player_attributes(game)["wards"]:
        p.trait_state["ward"] = key
    elif action == "flame" and key in FIVE and SPECIAL_EFFECTS["selectable_flame"] in active(p):
        p.trait_state["flame"] = key
    else:
        raise ValueError("当前无法采用这项特质配置")
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def upgrade_technique(deps: InventoryDependencies, game_id: str, technique_id: str) -> dict[str, Any]:
    technique_id = canonical_content_id(technique_id)
    game = deps._load(game_id)
    if game.pending_event or game.active_trial or not game.player.alive or game.player.imprisonment:
        raise ValueError("当前状态无法升级功法")
    known = next(
        (entry for entry in game.player.known_techniques if entry.id == technique_id), None,
    )
    if known is None:
        raise ValueError("你尚未掌握这部功法")
    technique_name = known.name
    old_level = known.level
    from ... import universal_manuals
    from ...rules import technique_copy_count
    row = game.dungeon_state.get('manuals', {}).get(technique_id)
    if row and row.get('study'):
        raise ValueError('请先完成正在进行的传承参悟')
    payment = (f'《{technique_name}》Lv.{old_level} 传承玉简 ×1'
        if technique_copy_count(game.player, technique_id, old_level) else
        f'{universal_manuals.name(known.path, known.grade, known.level)} ×1')
    prior = set(game.player.trait_state.get("owned", {}))
    previous_mastery = technique_id in game.player.trait_state.get("mastery", {})
    new_level = upgrade_known_technique(game.player, technique_id)
    from ...traits import active, definition
    outcome = ""
    if not previous_mastery and (key := game.player.trait_state.get("mastery", {}).get(technique_id)):
        owned = active(game.player)
        outcome = ("凝成" if key in owned else "特质冲突，未凝成") + definition(key)[0] + "。"
        displaced = prior - owned.keys()
        if displaced:
            outcome += "覆盖" + "、".join(definition(k)[0] for k in sorted(displaced)) + "。"
    if row:
        row['level'] = new_level
    game.history.append(HistoryRecord(
        "SYS_TECHNIQUE_UPGRADE", 1, game.player.age, "合参功法", technique_id, "upgraded",
        f"你消耗{payment}，将《{technique_name}》提升至 Lv.{new_level}。{outcome}",
        {"technique_id":technique_id, "level":[old_level, new_level]},
        ["system", "technique", "upgrade"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def merge_technique_manuals(
    deps: InventoryDependencies, game_id: str, technique_id: str, level: int,
) -> dict[str, Any]:
    technique_id = canonical_content_id(technique_id)
    game = deps._load(game_id)
    if game.pending_event or game.active_trial or not game.player.alive or game.player.imprisonment:
        raise ValueError("当前状态无法合成传承玉简")
    known = next(
        (entry for entry in game.player.known_techniques if entry.id == technique_id), None,
    )
    template = TECHNIQUE_CATALOG.get(technique_id)
    technique_name = known.name if known else (template.name if template else "无名功法")
    from ...universal_manuals import parse
    if parse(technique_id):
        technique_name = ITEM_CATALOG[technique_id].name.rsplit(" Lv.", 1)[0]
    new_level = merge_technique_copies(game.player, technique_id, int(level))
    game.history.append(HistoryRecord(
        "SYS_TECHNIQUE_MANUAL_MERGE", 1, game.player.age, "合炼玉简", technique_id, "merged",
        f"你将两份《{technique_name}》Lv.{level} 传承玉简合为一份 Lv.{new_level} 玉简。",
        {"technique_id":technique_id, "level":[int(level), new_level]},
        ["system", "technique", "manual", "merge"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def absorb_transformation_material(
    deps: InventoryDependencies, game_id: str, item_id: str, purify: bool = False, stat_id: str = "",
) -> dict[str, Any]:
    game = deps._load(game_id)
    player = game.player
    if player.path == "monster":
        raise ValueError("妖修不能炼化真灵素材进行变身；请通过血脉进化强化本体")
    if game.pending_event or not player.alive or player.imprisonment:
        raise ValueError("当前状态无法炼化真灵素材")
    item = next((entry for entry in player.inventory if entry.id == item_id and entry.quantity > 0), None)
    if not item or item.transformation_form_id not in TRANSFORMATION_CATALOG or item.transformation_purity <= 0:
        raise ValueError("行囊中没有可炼化的真灵素材")
    quantity = 2 if purify else 1
    if item.quantity < quantity:
        raise ValueError("提纯需要两份相同的真灵素材")
    form_id = str(item.transformation_form_id)
    ensure_transformation_state(player)
    progress = form_stat_progress(player, form_id)
    if stat_id not in progress:
        stat_id = min(progress, key=progress.get)
    current = progress[stat_id]
    if current >= 1 - 1e-9:
        raise ValueError("所选变身属性已经圆满，请改选其他属性")
    gain = absorption_gain(float(item.transformation_purity), purify)
    improved = min(1.0, current + gain)
    if not remove_item(player, item_id, quantity):
        raise ValueError("真灵素材数量不足")
    form = TRANSFORMATION_CATALOG[form_id]
    progress[stat_id] = improved
    mastery = player.transformation_mastery.setdefault(form_id, {})
    mastery.update({
        "stats": {key: round(value, 8) for key, value in progress.items()},
        "purity": round(sum(progress.values()) / len(progress), 8),
        "material_id": item_id,
        "source_type": f"提纯{item.transformation_source}" if purify else str(item.transformation_source),
    })
    if form_id not in player.known_transformations:
        player.known_transformations.append(form_id)
    ensure_transformation_state(player)
    action = "purified" if purify else "absorbed"
    verb = "合炼两份并提纯" if purify else "炼化"
    stat_name = {"might":"威能", "guard":"防护", "mobility":"身法", "sense":"神识", "sustain":"续航", "breach":"破法"}[stat_id]
    game.history.append(HistoryRecord(
        "SYS_TRANSFORMATION_MATERIAL", 1, player.age, "炼化真灵素材", item_id, action,
        f"你{verb}{item.name}，将{form.name}的{stat_name}圆满度由 {current:.2%} 提升至 {improved:.2%}。",
        {"form_id":form_id, "stat_id":stat_id, "old_progress":current, "new_progress":improved, "quantity":-quantity},
        ["system", "transformation", "true_spirit"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def batch_absorb_transformation_material(
    deps: InventoryDependencies, game_id: str, item_id: str, mode: str = "direct", stat_id: str = "",
) -> dict[str, Any]:
    game = deps._load(game_id)
    player = game.player
    if player.path == "monster":
        raise ValueError("妖修不能炼化真灵素材进行变身；请通过血脉进化强化本体")
    if game.pending_event or not player.alive or player.imprisonment:
        raise ValueError("当前状态无法炼化真灵素材")
    if mode not in {"direct", "purified"}:
        raise ValueError("未知的一键培养方式")
    item = next((entry for entry in player.inventory if entry.id == item_id and entry.quantity > 0), None)
    if not item or item.transformation_form_id not in TRANSFORMATION_CATALOG or item.transformation_purity <= 0:
        raise ValueError("行囊中没有可炼化的真灵素材")
    if mode == "purified" and item.quantity < 2:
        raise ValueError("一键合炼至少需要两份相同的真灵素材")
    form_id = str(item.transformation_form_id)
    ensure_transformation_state(player)
    progress = form_stat_progress(player, form_id)
    if stat_id not in progress:
        stat_id = min(progress, key=progress.get)
    current = progress[stat_id]
    if current >= 1 - 1e-9:
        raise ValueError("所选变身属性已经圆满，请改选其他属性")

    available = int(item.quantity)
    remaining = available
    consumed = 0
    pair_count = 0
    single_count = 0
    improved = current
    pair_bonus_active = mode == "purified" and available > 2
    direct_gain = absorption_gain(float(item.transformation_purity), False)
    pair_gain = absorption_gain(float(item.transformation_purity), True)
    if pair_bonus_active:
        pair_gain *= 1.30

    if mode == "purified":
        while remaining >= 2 and improved < 1 - 1e-9:
            improved = min(1.0, improved + pair_gain)
            remaining -= 2
            consumed += 2
            pair_count += 1
        if remaining and improved < 1 - 1e-9:
            improved = min(1.0, improved + direct_gain)
            remaining -= 1
            consumed += 1
            single_count += 1
    else:
        while remaining and improved < 1 - 1e-9:
            improved = min(1.0, improved + direct_gain)
            remaining -= 1
            consumed += 1
            single_count += 1

    if consumed <= 0 or not remove_item(player, item_id, consumed):
        raise ValueError("真灵素材数量不足")
    form = TRANSFORMATION_CATALOG[form_id]
    progress[stat_id] = improved
    mastery = player.transformation_mastery.setdefault(form_id, {})
    mastery.update({
        "stats": {key: round(value, 8) for key, value in progress.items()},
        "purity": round(sum(progress.values()) / len(progress), 8),
        "material_id": item_id,
        "source_type": f"批量合炼{item.transformation_source}" if mode == "purified" else f"批量炼化{item.transformation_source}",
    })
    if form_id not in player.known_transformations:
        player.known_transformations.append(form_id)
    ensure_transformation_state(player)
    stat_name = {"might":"威能", "guard":"防护", "mobility":"身法", "sense":"神识", "sustain":"续航", "breach":"破法"}[stat_id]
    process = (
        f"合炼 {pair_count} 组" + ("（每组额外提升 30%）" if pair_bonus_active else "")
        + (f"，并炼化余下 {single_count} 份" if single_count else "")
        if mode == "purified" else f"连续炼化 {single_count} 份"
    )
    game.history.append(HistoryRecord(
        "SYS_TRANSFORMATION_MATERIAL_BATCH", 1, player.age, "一键培养精魄", item_id,
        "batch_purified" if mode == "purified" else "batch_absorbed",
        f"你以{item.name}{process}，将{form.name}的{stat_name}圆满度由 {current:.2%} 提升至 {improved:.2%}。",
        {
            "form_id":form_id, "stat_id":stat_id, "old_progress":current,
            "new_progress":improved, "quantity":-consumed, "pairs":pair_count,
            "singles":single_count, "pair_bonus":0.30 if pair_bonus_active else 0.0,
        },
        ["system", "transformation", "true_spirit", "batch"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)


def manage_transformation(deps: InventoryDependencies, game_id: str, form_id: str, action: str) -> dict[str, Any]:
    game = deps._load(game_id)
    player = game.player
    if player.path == "monster":
        raise ValueError("妖修不能使用变身系统")
    if game.pending_event:
        raise ValueError("请先处理当前事件")
    if not player.transformation_technique:
        raise ValueError("请先配置一部变身功法")
    ensure_transformation_state(player)
    if form_id not in player.known_transformations or form_id not in TRANSFORMATION_CATALOG:
        raise ValueError("你尚未掌握这种变身")
    technique = player.transformation_technique
    loadout = player.transformation_loadouts[technique.id]
    stored, active = loadout["stored"], loadout["active"]
    capacity, space = transformation_technique_limits(technique)
    form = TRANSFORMATION_CATALOG[form_id]
    if action == "store":
        if form_id in stored:
            raise ValueError("该变身已经存入本功法")
        if len(stored) >= capacity:
            raise ValueError("该功法的变身容量已满")
        stored.append(form_id)
        summary = f"你将{form.name}存入《{technique.name}》。"
    elif action == "remove":
        if form_id not in stored:
            raise ValueError("该变身不在本功法中")
        if form_id in active:
            active.remove(form_id)
        stored.remove(form_id)
        summary = f"你从《{technique.name}》中移除{form.name}，所悟变身本身仍然保留。"
    elif action == "activate":
        if form_id not in stored:
            raise ValueError("需要先将该变身存入功法")
        if form_id in active:
            raise ValueError("该变身已经列入战斗预案")
        if len(active) >= space:
            raise ValueError("该功法的变身空间已满")
        conflict = next((other for other in active if forms_are_incompatible(form_id, other)), None)
        if conflict:
            raise ValueError(f"{form.name}与{TRANSFORMATION_CATALOG[conflict].name}互斥")
        active.append(form_id)
        summary = f"你将{form.name}列入自动战斗预案。"
    elif action == "deactivate":
        if form_id not in active:
            raise ValueError("该变身当前没有启用")
        active.remove(form_id)
        summary = f"你将{form.name}移出自动战斗预案。"
    elif action in {"promote", "demote"}:
        if form_id not in active:
            raise ValueError("只有已启用的变身可以调整权重顺序")
        index = active.index(form_id)
        target = index - 1 if action == "promote" else index + 1
        if not 0 <= target < len(active):
            raise ValueError("该变身已经位于权重顺序边界")
        active[index], active[target] = active[target], active[index]
        summary = f"你调整了{form.name}在融合预案中的权重顺序。"
    else:
        raise ValueError("未知变身管理操作")
    game.history.append(HistoryRecord(
        "SYS_TRANSFORMATION_MANAGE", 1, player.age, "调配变身", form_id, action,
        summary, {"technique_id": technique.id, "form_id": form_id, "action": action},
        ["system", "technique", "transformation"],
    ))
    game.updated_at = now_iso()
    deps.store.save(game)
    return deps.present(game)
