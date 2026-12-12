"""NPC learning and slots refer to the existing person, never a combat clone."""
import copy
from ..content_registry import TECHNIQUE_CATALOG
from ..models import Technique
from ..npc_technique_schema import normalize
from ..rules import can_practice_technique
from .combat.npc_lifecycle import read


def levels(npc):
    return normalize(read(npc,'technique_levels',{}),read(npc,'main_technique_id'),read(npc,'main_technique_level',1),read(npc,'family_traits',{}))


def _fixed_template(identity):
    if identity and identity.startswith('NPC1T_'):
        from .npc_gear import manual_template
        return manual_template(identity)
    return TECHNIQUE_CATALOG.get(identity)


def _local_book(game, identity):
    manual = getattr(game, "dungeon_state", {}).get("manuals", {}).get(identity)
    if manual:
        return Technique(**copy.deepcopy(manual["book"]))
    library=getattr(game,'authored_techniques',{})
    row=library.get('own',{}).get(identity) or library.get('inherited',{}).get(identity)
    if row:
        return Technique(**copy.deepcopy(row['technique']))
    definition=game.doctrine_state.get('definitions',{}).get(str(identity).split(':manual:')[0],{})
    row=next((r for r in definition.get('manuals',[]) if r['id']==identity),None)
    return Technique(**copy.deepcopy(row)) if row else None


def resolve(game, identity):
    template = _fixed_template(identity)
    return copy.deepcopy(template) if template else _local_book(game, identity)


def learn(npc, book, level=1, slot=None):
    from ..authored_technique_schema import integer
    integer(level,1,9,'人物功法等级')
    if slot == 'combat' and (book.grade > read(npc, 'realm_index', 0) or book.category != 'spiritual'
                             or not can_practice_technique(npc, book)):
        raise ValueError('人物境界、灵根或功法类别不满足斗法配置')
    facts=levels(npc)
    if level > facts.get(book.id, 0) and (level == 9 or book.id not in TECHNIQUE_CATALOG):
        from ..rules import settle_technique_trait
        learned = copy.copy(book)
        learned.level = level
        settle_technique_trait(npc, learned)
    facts[book.id]=max(facts.get(book.id,1),level)
    def write(key,value):
        if isinstance(npc,dict):npc[key]=value
        else:setattr(npc,key,value)
    write('technique_levels',facts)
    if slot=='main' or book.id==read(npc,'main_technique_id'):
        write('main_technique_id',book.id);write('main_technique_level',facts[book.id])
    if slot and slot!='main':
        slots=dict(read(npc,'technique_slots',{}))
        previous = slots.get(slot)
        slots[slot]=book.id;write('technique_slots',slots)
        selected = read(npc, 'duel_technique_ids')
        if slot == 'combat' and selected is not None and book.id not in selected:
            selected = list(selected)
            if previous in selected:
                selected[selected.index(previous)] = book.id
            elif len(selected) < 7:
                selected.append(book.id)
            else:
                selected[-1] = book.id
            write('duel_technique_ids', selected)
    if slot and (book.id.startswith('TECH_AUTHORED_') or read(npc,'family_traits',{}).get('authored_combat_bonuses',{}).get(slot)):
        from ..rules import technique_scale
        traits=read(npc,'family_traits',{})
        bonuses=traits.setdefault('authored_combat_bonuses',{})
        learned=copy.copy(book);learned.level=facts[book.id]
        bonus=learned.combat_bonus*technique_scale(learned) if book.id.startswith('TECH_AUTHORED_') and book.category=='spiritual' else 0
        if bonus!=bonuses.get(slot,0):
            write('family_combat_bonus',read(npc,'family_combat_bonus',0)+(bonus-bonuses.get(slot,0)))
        bonuses[slot]=bonus
        write('family_traits',traits)


def equipped(game,npc):
    facts=levels(npc)
    slots={'main':read(npc,'main_technique_id'),**read(npc,'technique_slots',{})}
    result=[]
    for slot,identity in slots.items():
        if not identity or identity not in facts:continue
        book=resolve(game,identity)
        if not book or not can_practice_technique(npc,book):continue
        from ..technique_evolution import evolve
        book.level=facts[identity];evolve(book)
        if book.grade>read(npc,'realm_index',0):continue
        if book.required_body_training>int(read(npc,'body_training',0) or 0):continue
        if book.requires_immortal_power and (read(npc,'transcendence',{}) or {}).get('conversion',0)<1:continue
        book.level=facts[identity];result.append((slot,book))
    return result


def family_combat_bonus(npc):
    """Exclude recorded specialty-book bonuses without rewriting family history."""
    bonuses=read(npc,'family_traits',{}).get('authored_combat_bonuses',{})
    slots={'main':read(npc,'main_technique_id'),**read(npc,'technique_slots',{})}
    obsolete=0.
    for slot,amount in bonuses.items():
        book=TECHNIQUE_CATALOG.get(slots.get(slot))
        if slot in {'body','sense','divine_sense','transformation'} or book and book.category!='spiritual':
            obsolete+=amount
    return read(npc,'family_combat_bonus',0)-obsolete


def public(game,npc):
    facts=levels(npc)
    rows=[]
    for identity,level in facts.items():
        t = _fixed_template(identity) or _local_book(game, identity)
        if t:rows.append(dict(id=identity,name=t.name,level=level))
    return rows
