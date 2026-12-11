"""Spatial membership references share the ordinary authoritative NPC registry."""
from .relationship_records import find_person
from .npc_custody import family_rosters


def bind(game, npc_type):
    for scene in game.spatial_state.get('instances', {}).values():
        if 'npcs' not in scene:
            continue
        ids = scene.setdefault('npc_ids', [])
        for row in scene.pop('npcs'):
            identity = row['id']
            if find_person(game, identity, include_inactive=True) is None:
                game.relationship_npcs[identity] = npc_type.from_dict(row)
            if identity not in ids:
                ids.append(identity)


def people(game, scene=None):
    scene = scene or game.spatial_state.get('instances', {}).get(game.spatial_state.get('current')) or {}
    return [npc for identity in scene.get('npc_ids', [])
            if (npc := find_person(game, identity, include_inactive=True)) is not None
            and npc.roster_state == 'active'
            and npc.world == ('lost' if scene.get('kind') == 'lost' else 'rift')]


def instance_of(game, identity):
    instances = game.spatial_state.get('instances')
    if not instances:
        return None
    owner = next((key for key, scene in instances.items()
                  if identity in scene.get('npc_ids', [])), None)
    if owner is None:
        return None
    npc = find_person(game, identity, include_inactive=True)
    if npc is not None and (npc.roster_state != 'active' or npc.world not in {'lost', 'rift'}):
        return None
    return owner


def accessible(game, person, *, assignments=None):
    """Same 'lost' world code is insufficient: instances cannot contact each other."""
    identity = person.get('npc_id', person.get('id')) if isinstance(person, dict) else person.id
    if assignments is None:
        from .person_assignments import research_assignment
        assignment = research_assignment(game, identity)
    else:
        assignment = assignments.get(identity)
    if assignment:
        location = person.get('location_id') if isinstance(person, dict) else person.location_id
        scene = game.spatial_state.get('instances', {}).get(game.spatial_state.get('current'), {})
        player_location = scene.get('location_id', game.player.location_id) if game.player.world in {'lost', 'rift'} else game.player.location_id
        if assignment['phase'] not in {'studying', 'settling'} or location != player_location:
            return False
    world = person.get('world') if isinstance(person, dict) else person.world
    owner = instance_of(game, identity)
    current = game.spatial_state.get('current') if game.player.world in {'lost', 'rift'} else None
    return world == game.player.world and owner == current


def contact_blocked(game, npc):
    from .npc_custody import is_free
    if not is_free(npc) or npc.custody or npc.id in game.intrigue_state.get('npc_prisons', {}) or not accessible(game, npc):
        return '此人不在当前界面或空间，或不在自由名册'
    p = game.player
    if (not p.alive or game.pending_event or game.active_trial or p.imprisonment or p.ghost_captor
            or (game.guixu_state.get('player_session') or {}).get('trapped')):
        return '请先结束当前事件、战斗或拘禁'
    return ''


def require_access(game, person):
    if not person or accessible(game, person):
        return
    identity = person.get('npc_id', person.get('id')) if isinstance(person, dict) else getattr(person, 'id', None)
    from .person_assignments import research_assignment
    if research_assignment(game, identity):
        raise ValueError('此人正在访学途中或不在当前接待地点')
    spatial = game.player.world in {'lost', 'rift'} or instance_of(game, identity)
    if spatial:
        raise ValueError('此人不在当前空间，无法与外界或其他失落界面交互')
    raise ValueError('此人不在当前界面，无法当面往来或交付物品')
