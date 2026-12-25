"""Whole-organization campaign occupancy, shared by every military entry."""


def require_ordinary_entry(store, game_id, war_id, expected_revision):
    # Reject a frontier command before ordinary load preparation can adopt
    # markets or rewrite unrelated state in an otherwise rejected request.
    game = store.load(game_id)
    # HTTP and debug callers must supply the revision from the rendered page.
    # Direct engine commands without a page operate on the current save.
    if expected_revision is not None and (not expected_revision or expected_revision != game.updated_at):
        raise ValueError('战局已变化，本次指令未执行，请核对最新战况后重新下令')
    war = next((w for w in game.wars if w.get('id') == war_id), {})
    if war.get('outpost_id'):
        raise ValueError('驻地战役须通过诸天开拓原军令入口办理')
    if war.get('kind') == 'race':
        raise ValueError('旧族战待接续，请先在战争统筹页处理原案')


def participant_ids(war):
    return {war.get('attacker_id'), war.get('defender_id')} | {
        r['id'] for rows in war.get('coalitions', {}).values() for r in rows
    } | set(war.get('roster_owner', {}).values())


def assigned_people(game):
    # Guests and members in the world registry need not be in org.npcs.
    return {identity for war in game.wars if war.get('status') in {'active', 'peace_ready', 'withdrawing'}
            for roster in war.get('roster', {}).values() for identity in roster}


def require_releasable(game, identity):
    if identity in assigned_people(game):
        raise ValueError('该成员仍在参战名册中，战事结束并撤回后方可除名')


def organization(game, identity):
    return game.family if game.family and game.family.id == identity else game.sects.get(identity)


def busy(game, org, *, managed_only=False, exclude_war=None, exclude_garrison=None, individual_service=False):
    members = {n.id for n in org.npcs}
    for scope in game.economy_v2.get('administrations',{}).values():
        if individual_service or scope['id']==exclude_garrison:continue
        if any(u['phase'] not in {'home','lost'} and (u['person_id'] in members or u.get('organization')==org.id)
               for u in scope.get('garrison',{}).get('units',[])):
            return True
    for war in game.wars:
        if war is exclude_war:
            continue
        if managed_only and not (war.get('strategic_war_id') or war.get('outpost_id')):
            continue
        unfinished = war.get('status') in {'active', 'peace_ready', 'withdrawing'} or any(
            j.get('phase') not in {'home', 'lost'}
            for rows in war.get('journeys', {}).values() for j in rows)
        if not unfinished:
            continue
        if org.id in participant_ids(war):
            return True
        if any(members.intersection(roster) for roster in war.get('roster', {}).values()):
            return True
        if war.get('kind') == 'race' and org.world == war.get('world') and org.allegiance_race in participant_ids(war):
            return True
    return False
