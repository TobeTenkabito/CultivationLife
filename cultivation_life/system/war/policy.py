"""System wars cannot cross world tiers; explicit player action is exempt."""
from ...content_registry import WORLD_SYSTEMS, RACE_DEFINITIONS


def side_score(war, side):
    """Stored scores are signed from the attacker's perspective."""
    score = float(war.get('war_score', 0))
    return -score if side == 'defender' else score


def retreat_award(war, retreating_side):
    # Only the opponent's existing advantage survives withdrawal or a rout.
    return min(100., max(20., -side_score(war, retreating_side)))


def demand_cost(term, base_cost, rules, *, ally):
    if ally and term not in {'white_peace', 'destroy_outpost'}:
        return int(round(base_cost * float(rules.get('ally_term_cost_multiplier', 1.25))))
    return base_cost


def strategic_conflicts(game, first, second):
    """Original opposite commitments remain binding through total settlement."""
    result=[]
    for row in game.strategic_war_state.get('wars',[]):
        if row['status']=='ended':continue
        sides={c['org']['id']:c['side'] for c in row['commitments']}
        if first in sides and second in sides and sides[first]!=sides[second]:
            result.append(row)
    return result


def reinforcement_error(game, war, side, identity):
    """Ordinary reinforcements must respect all enemy truces and existing orders."""
    from ...world_state import race_pair
    from .occupancy import busy, organization, participant_ids
    if (not war or war.get('kind') != 'sect' or war.get('status') != 'active'
            or war.get('strategic_war_id') or war.get('outpost_id')):
        return '盟军只能加入仍在交战的普通宗门战局'
    org = organization(game, identity)
    if not org or org.extinct or org.world != war['world'] or org.kind == 'institution':
        return '盟军须为同界存续的宗门或家族'
    if identity in participant_ids(war) or busy(game, org, exclude_war=war):
        return '盟军已参战或尚有未结束的军令'
    enemy = 'defender' if side == 'attacker' else 'attacker'
    for member in war['coalitions'][enemy]:
        rival = member['id']
        relation = game.sect_relations.get(race_pair(identity, rival), {})
        if (game.player.age < int(relation.get('truce_until_age', 0))
                or game.diplomacy_unit < max(int(relation.get('truce_until_unit', 0)),
                                             int(relation.get('war_truce_until_unit', 0)))):
            return '仍受和约停战约束的宗门不能借盟军身份参战'
        if strategic_conflicts(game, identity, rival):
            return '种族战争尚未收束，不能借独立盟军身份另开同案交锋'
    return ''


def third_parties(game, war):
    from .occupancy import participant_ids
    excluded = participant_ids(war)
    if war['kind'] == 'race':
        return [{'id': key, 'name': row['name']} for key, row in RACE_DEFINITIONS.items()
                if war['world'] in row.get('worlds', []) and key not in excluded]
    return [{'id': org.id, 'name': org.name} for org in game.sects.values()
            if org.kind == 'sect' and org.world == war['world'] and not org.extinct and org.id not in excluded]


def can_intervene(game, war, kind, identity):
    return bool(kind == 'sect' and war and war.get('world') == game.player.world
                and not reinforcement_error(game, war, 'defender', identity))


def system_war_allowed(game, kind, attacker, defender):
    def tiers(identity):
        if kind == 'race':
            worlds = RACE_DEFINITIONS.get(identity, {}).get('worlds', [])
        else:
            entity = game.sects.get(identity)
            if game.family and game.family.id == identity:
                entity = game.family
            worlds = [entity.world] if entity else []
        return {WORLD_SYSTEMS['world_profiles'][world]['tier'] for world in worlds
                if world in WORLD_SYSTEMS['world_profiles'] and WORLD_SYSTEMS['world_profiles'][world]['tier'] > 0}
    return bool(tiers(attacker) & tiers(defender))
