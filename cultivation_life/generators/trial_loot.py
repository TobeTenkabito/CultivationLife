"""Seeded trial reward definitions at the supplied combat benchmark."""
import hashlib
import random

from ..generated_loot_schema import validate_reward


def generate_rewards(seed, world, number, realm, path, names, power):
    rng = random.Random(f'{seed}:relic:v1:{world}:{number}')
    rewards = []
    families = [rng.choice(['technique', 'artifact']), rng.choice(['treasure', 'item', 'technique', 'artifact'])]
    for slot, family in enumerate(families):
        quality = rng.choice(['上品', '极品', '绝品'])
        scale = {'上品': 1.2, '极品': 1.45, '绝品': 1.7}[quality]
        name = rng.choice(names['prefix']) + rng.choice(names[family])
        identity = hashlib.sha256(f'{seed}:{world}:{number}:{slot}:relic1'.encode()).hexdigest()[:24]
        amount = max(1., round(power * rng.uniform(.12, .2) * scale, 2))
        if family == 'technique':
            stats = dict(combat_bonus=amount, opportunity_bonus=round(realm*rng.uniform(.3,.7)*scale,2))
            stats['hp_bonus'] = max(.1,round(amount*rng.uniform(.2,.5),2))
            stats['mp_bonus'] = max(.1,round(amount*rng.uniform(.2,.5),2))
        elif family == 'artifact':
            stats = dict(combat_power=amount)
            stats[rng.choice(['max_hp','max_mp'])] = round(amount*rng.uniform(.3,.6),2)
        elif family == 'treasure':
            stats = dict(combat_bonus=round(amount*.7,2), hp_bonus=max(1,round(amount*.25)))
        else:
            stats = {rng.choice(['permanent_intrinsic_hp_bonus','permanent_intrinsic_mp_bonus']):max(1,round(amount*.2))}
        row = dict(kind='technique' if family == 'technique' else 'item', content_id='RELIC_'+identity,
                   name=name, tier=realm, roll=dict(family=family,path=path,quality=quality,stats=stats))
        if family in {"technique", "artifact", "treasure"}:
            from ..combat_attributes import profile_for
            row["damage_profile"] = profile_for(row)
        validate_reward(row); rewards.append(row)
    return rewards
