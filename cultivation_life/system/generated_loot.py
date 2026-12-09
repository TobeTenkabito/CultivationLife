"""Seeded bespoke loot, granted through existing inventory, learning and artifact ports."""
import copy

from ..generators import trial_loot
from ..generated_loot_schema import validate_reward
from ..content_registry import source_trait_note
from ..models import Item, Technique
from ..rules import expected_combat_power, add_item, learn_technique
from .crafting_system import store_crafted_artifact


def generate_rewards(seed, world, number, realm, path, names):
    power = expected_combat_power(realm, 5)
    return trial_loot.generate_rewards(seed, world, number, realm, path, names, power)


def grant(game, reward):
    validate_reward(reward)
    roll, tier = reward['roll'], reward['tier']
    stats = copy.deepcopy(roll['stats'])
    identity, name = reward['content_id'], reward['name']
    labels = {'combat_bonus':'战力','combat_power':'战力','hp_bonus':'气血','max_hp':'气血','mp_bonus':'法力','max_mp':'法力','opportunity_bonus':'机缘','permanent_intrinsic_hp_bonus':'永久气血','permanent_intrinsic_mp_bonus':'永久法力'}
    description = roll['quality'] + '遗泽：' + '、'.join(f'{labels[k]} +{v:g}' for k,v in stats.items())
    force_tier = 2 if tier >= 9 else 1
    if roll['family'] == 'technique':
        learn_technique(game.player, Technique(id=identity, name=name, path=roll['path'], grade=tier,
            damage_profile=reward.get("damage_profile"), force_tier=force_tier, element='neutral', growth_preference='combat', **stats))
    elif roll['family'] == 'artifact':
        artifact = dict(id=identity, name=name, quality='excellent', quality_name=roll['quality'],
            quality_multiplier=1., mold_id='relic', mold_name='上古遗宝', creator_name='前代修士',
            creator_id='ancient', created_year=game.player.age, scaling_realm_index=tier,
            scaling_realm_name='', scaling_benchmarks={}, materials=[], material_effects=[],
            allocations={}, designed_stats=copy.deepcopy(stats), actual_stats=stats, combat_effects=[],
            anchor_value=max(100,round(sum(stats.values())*10)), mold_rule_description='古修遗下的道韵，随器而存。',
            description=description,is_natal=False,force_tier=force_tier,damage_profile=reward.get('damage_profile'))
        store_crafted_artifact(game.player, artifact)
        for item in game.player.inventory:
            if item.id == identity: item.force_tier = force_tier
    else:
        consumable = roll['family'] == 'item'
        item = Item(id=identity,name=name,damage_profile=reward.get('damage_profile'),force_tier=force_tier,description=description,
            tags=['generated_loot', 'pill' if consumable else 'equipment', f'grade:{tier}'],**stats)
        add_item(game.player,item)
    note = ""
    if roll["family"] in {"technique", "artifact", "treasure"}:
        kind = "technique" if roll["family"] == "technique" else "artifact"
        note = source_trait_note(kind, identity)
    return f'获得{roll["quality"]}遗泽“{name}”。' + note
