"""Version-one portable NPC item and manual recipes. IDs freeze the original roll."""
from hashlib import sha256
import re

ARTIFACT = 'NPC1A_'
MANUAL = 'NPC1T_'
PATHS = ('dao', 'demonic', 'monster', 'ghost', 'buddhist', 'confucian', 'asura')
ELEMENTS = ('metal', 'wood', 'water', 'fire', 'earth', 'wind', 'thunder', 'yin', 'yang')
STEMS = tuple('听泉 渡荻 拂柳 寒汀 穿林 照雪 鸣沙 承露 宿鹭 卷涛 风篁 衔星 飞霜 栖月 云岫 断虹 沉璧 抚松 叠嶂 绛河 探梅 横塘 疏桐 归舟'.split())
WEAPONS = tuple('剑 环 铃 印 镜 尺 轮 针 珠 扇 钩 索'.split())
BOOKS = tuple('行气诀 摧锋篇 步虚经 回潮录 护脉法 振罡诀 游身谱 蕴息篇'.split())
PATTERN = re.compile(r'NPC1([AT])_([0-9a-f]{32})_([1-9]|1[0-2])_([0-6])_([0-9]{1,16})')


def identity(prefix, rng, grade, path, benchmark, owner_id):
    # Manuals scale again with the owner's actual proficiency. The magnitude is
    # frozen in the ID so a gift or a later balance change cannot reroll it.
    low, high = (.14, .26) if prefix == MANUAL else (.10, .20)
    power = max(1, round(benchmark * rng.uniform(low, high) * 100))
    token = sha256(f'{owner_id}/{rng.getrandbits(128):032x}'.encode()).hexdigest()[:32]
    return f'{prefix}{token}_{grade}_{PATHS.index(path)}_{power}'


def definition(key):
    match = PATTERN.fullmatch(key)
    if not match:
        raise ValueError('人物随身物品配方无效')
    kind, token, grade, path, power = match.groups()
    data = bytes.fromhex(token)
    elemental = ELEMENTS[data[1] % len(ELEMENTS)]
    name = STEMS[data[0] % len(STEMS)]
    base = dict(id=key, combat_bonus=int(power) / 100, damage_profile={elemental: 1.})
    if kind == 'A':
        return dict(base, name=name + WEAPONS[data[2] % len(WEAPONS)],
                    tags=['equipment', 'artifact'], force_tier=2 if int(grade) >= 9 else 1)
    role = data[3] % 3
    effect = dict(version=3, generator_version=3, identity=key, category='spiritual',
                  payload=('finite_shield', 'bound_breach', 'interruptible_restore')[role],
                  trigger=('paid_preparation', 'actual_outgoing', 'actual_incoming')[role],
                  delivery='next_window', covenant='confirm_later', clauses=[],
                  clause=('护脉', '破罡', '回息')[role], signature=sha256(key.encode()).hexdigest(),
                  resource='mana', prestige=False, strength_bp=500, ward_bp=100, cost_bp=200,
                  cooldown=1, uses=2, duration=2)
    rank = int(grade)
    return dict(base, name=name + BOOKS[data[2] % len(BOOKS)], grade=rank, path=PATHS[int(path)],
                opportunity_bonus=.03 * rank, hp_bonus=.04 * rank, mp_bonus=.05 * rank,
                element='neutral', growth_preference='combat', combat_effect=effect)
