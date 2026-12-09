"""Version-one, source-seeded traits. Recipes carry no mutable battle state."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256

from ..damage_weaves import FIVE, LABELS


# Keep the order stable: these tables also interpret traits in saved battles.
MOTIFS = (
    "惊鸿 折柳 过隙 流萤 掠水 翻燕 游隼 斜月 飞絮 疏影 渡鸦 回雪".split(),
    "裂帛 断潮 开山 叩玉 飞矢 穿云 啄木 奔泉 碎星 挑灯 鸣镝 击筑".split(),
    "卧松 蛰龙 沉舟 寒砧 盘根 悬磬 埋锋 孤城 枯井 卷甲 深潭 听雨".split(),
)
ENDINGS = (
    "换步 凌波 借风 越涧 回身 旋踵 逐影 蹑空 渡江 趁隙".split(),
    "续脉 生津 还春 调息 养元 回阳 拢气 弥伤 润骨 归息".split(),
    "蓄锋 扣弦 藏刃 振铎 叠浪 开弓 聚芒 凝锋 引弦 贯石".split(),
)
RELIC_MOTIFS = "流珠 叠翠 青冥 玉髓 苍梧 断虹 绛河 丹砂 古篆 回澜 蟠螭 霜叶 长庚 宿雨 寒汀 曳星 潮生 照水 落霞 云岫".split()
RELIC_ENDINGS = (
    "分流 双响 并蒂 歧光 并照 双弦 叠彩 分汐".split(),
    "映甲 随形 同辉 合璧 返照 应声 和鸣 借色".split(),
    "探隙 择锋 寻脉 试玉 问津 听罅 辨微 寻径".split(),
    "逆流 截脉 破关 折阵 穿垒 扣隘 解环 叩门".split(),
)
TRIGGERS = ("普通交锋失去先手", "普通攻击使对手受创", "受到普通攻击并受创")
FAMILIES = ("应变身法", "应变息法", "应变锋诀")
PREFIX = "insight_v1_"
RELIC_PREFIX = "engraving_v1_"


@dataclass(frozen=True)
class Recipe:
    key: str
    name: str
    rarity: str
    rank: int
    threshold: int
    trigger: int
    effect: int
    elements: tuple

    @property
    def description(self):
        if self.threshold:
            outcome = ("随后两轮内，下次普通交锋身法提高 20%",
                       "轮末恢复 3 个百分点肉身完整度",
                       "随后两轮内，下次普通攻击增伤 15%")[self.effect]
            return f"{TRIGGERS[self.trigger]}时，{outcome}。每战最多发动{self.rank}次。"
        a, b = (LABELS[e] for e in self.elements)
        return ("出手时，将主伤害的三成平分为" + a + "、" + b + "两属。",
                "自身有护身属性时，将主伤害的三成转为自身护身属性。",
                f"在{a}、{b}两属间探查敌方抗性，将主伤害的三成引向抗性较低的一属；相同时取{a}。",
                "对手以五行护身时，将主伤害的三成转为克制其护身的属性。")[self.effect]


@lru_cache(maxsize=4096)
def roll(kind, identity):
    if not isinstance(identity, str) or not identity:
        return None
    digest = sha256(f"source-trait/v1/{kind}/{identity}".encode()).digest()
    if int.from_bytes(digest[:4], "big") % 100 >= 35:
        return None
    prefix = PREFIX if kind == "technique" else RELIC_PREFIX
    return decode(prefix + digest[4:14].hex())


@lru_cache(maxsize=4096)
def decode(key):
    if not isinstance(key, str):
        return None
    book = key.startswith(PREFIX)
    if not book and not key.startswith(RELIC_PREFIX):
        return None
    token = key[len(PREFIX if book else RELIC_PREFIX):]
    if len(token) != 20 or any(c not in "0123456789abcdef" for c in token):
        return None
    data = bytes.fromhex(token)
    rank = 1 + sum(data[0] >= cut for cut in (144, 220, 250))
    trigger = data[1] % len(TRIGGERS)
    effect = data[2] % (len(ENDINGS) if book else len(RELIC_ENDINGS))
    starts = MOTIFS[trigger] if book else RELIC_MOTIFS
    ends = (ENDINGS if book else RELIC_ENDINGS)[effect]
    elements = tuple(e for e in LABELS if e != "physical")
    i = data[5] % len(elements)
    j = (i + 1 + data[6] % (len(elements) - 1)) % len(elements)
    return Recipe(key, starts[data[3] % len(starts)] + ends[data[4] % len(ends)],
                  ("绿", "蓝", "紫", "橙")[rank-1], rank, (3, 5, 7, 9)[rank-1] if book else 0,
                  trigger, effect, (elements[i], elements[j]))


def combat_rule(recipe):
    trigger = "initiative_resolved" if recipe.trigger == 0 else "ordinary_after_damage"
    when = (dict(fact="event.first", op="eq", value=False) if recipe.trigger == 0 else
            dict(all=[dict(fact="role", op="eq", value=("attacker" if recipe.trigger == 1 else "defender")),
                      dict(fact="event.actual_loss", op="gt", value=0)]))
    if recipe.effect == 1:
        trigger = "round_end"
        if recipe.trigger:
            stat = "ordinary_dealt" if recipe.trigger == 1 else "ordinary_received"
            when = dict(fact="self." + stat, op="gt", value=0)
        action = dict(op="adjust", stat="body", value=.03)
        when = dict(all=[when, dict(fact="self.body", op="lt", value=1)])
    else:
        speed = recipe.effect == 0
        action = dict(op="status", key=recipe.name, delay=1, duration=2,
                      consume_on="ordinary_start" if speed else "ordinary_before_damage",
                      modifiers=[dict(channel="ordinary.mobility" if speed else "ordinary.dealt",
                                      value=.20 if speed else .15)])
    return dict(schema_version=3, source_id="特质·" + recipe.name, id=recipe.name, trigger=trigger,
                when=when, actions=[action], limits=dict(per_battle=recipe.rank))


def engraved_profile(recipe, profile, ward, own_ward, resistance):
    if recipe.effect == 0:
        targets = recipe.elements
    elif recipe.effect == 1:
        if not own_ward:
            return profile
        targets = (own_ward,)
    elif recipe.effect == 2:
        targets = (min(recipe.elements, key=resistance),)
    else:
        if ward not in FIVE:
            return profile
        targets = (FIVE[FIVE.index(ward) - 1],)
    source = max((e for e in LABELS if e in profile), key=profile.get)
    amount = profile[source] * .30
    result = dict(profile)
    result[source] -= amount
    for target in targets:
        result[target] = result.get(target, 0.) + amount / len(targets)
    return result
