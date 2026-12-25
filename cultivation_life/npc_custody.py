"""Explicit life/custody/roster transitions, without gameplay or engine imports.

Held people leave free simulation containers but retain their identity. Only
kill_person may end their life; release never revives or copies a stale snapshot.
"""
from __future__ import annotations

import copy

from .relationship_records import bind_relationship, find_person
from .relationship_schema import person_seed


def is_free(person):
    if isinstance(person, dict):
        return bool(person.get('alive', True) and person.get('roster_state', 'active') == 'active')
    return bool(person.alive and person.roster_state == 'active')


def sync_offspring(game, npc):
    # Family growth records still have their own lifecycle. Never let that
    # snapshot re-enrol a held/dead person or undo a release.
    for child in game.player.offspring:
        if str(child.get('id')) == npc.id:
            child.update(npc.to_dict())


def sync_carried_location(game, location_id):
    """Follow a local move without changing custody, roster or world."""
    for npc in game.inactive_npcs.values():
        custody = npc.custody or {}
        if (npc.alive and npc.roster_state == 'held' and npc.world == game.player.world
                and custody.get('holder_id') == game.id and custody.get('kind') != 'second_nascent'):
            npc.location_id = location_id
            sync_offspring(game, npc)


def family_rosters(scene):
    """Freeze existing membership before changing the free spatial roster."""
    if 'families' in scene:
        return scene['families']
    return [dict(id=scene['id'] + f'_family_{i}', name=scene['name'][:2] + surname + '氏家族',
                 location_id=scene['locations'][i + 1]['id'],
                 member_ids=scene.get('npc_ids', [])[i::2])
            for i, surname in enumerate(('林', '陆'))]


def _detach_spatial(game, npc):
    origins = []
    for identity, scene in game.spatial_state.get('instances', {}).items():
        ids = scene.get('npc_ids', [])
        if npc.id in ids:
            if scene.get('kind') == 'lost':
                scene.setdefault('families', family_rosters(scene))
            origins.append({'container': 'spatial', 'id': identity, 'index': ids.index(npc.id)})
            ids[:] = [entry for entry in ids if entry != npc.id]
    return origins


def _detach(game, npc):
    origins = _detach_spatial(game, npc)
    for field in ('world_npcs', 'notable_npcs', 'relationship_npcs'):
        registry = getattr(game, field)
        if npc.id in registry:
            del registry[npc.id]
            origins.append({'container': field})
    for kind, group in [('family', game.family), *[('sect', sect) for sect in game.sects.values()]]:
        if group is None:
            continue
        positions = [index for index, entry in enumerate(group.npcs) if entry.id == npc.id]
        if positions:
            origins.append({'container': kind, 'id': group.id, 'index': positions[0]})
            group.npcs[:] = [entry for entry in group.npcs if entry.id != npc.id]
    game.encounter_npc_cache[:] = [row for row in game.encounter_npc_cache if row.get('id') != npc.id]
    game.player.party[:] = [row for row in game.player.party if row.get('id') != npc.id]
    # Preserve original office provenance before political preparation clears it.
    for sect in game.sects.values():
        if sect.kind != 'sect' or sect.extinct or npc.world != sect.world:
            continue
        if npc.faction_id != sect.id and not any(o.get('container') == 'sect' and o.get('id') == sect.id for o in origins):
            continue
        record = game.intrigue_state.get('factions', {}).get(f'sect:{sect.id}', {})
        positions = record.get('positions', {})
        if (npc.id == positions.get('guest_elder')
                or any(row.get('npc_id') == npc.id for row in record.get('guests', []))
                or npc.id in game.intrigue_state.get('npc_prisons', {})):
            continue
        was_leader = positions.get('leader') == npc.id if 'leader' in positions else npc.title in {'掌门', '宗主'}
        if origins and was_leader:
            origins[0]['leader_sect_id'] = sect.id
            break
    return origins


def transfer_free_person(game, npc, faction=None, *, preserve_family=False):
    """Move the original free roster entry; keep its physical address and life."""
    if not is_free(npc):
        return False
    # An external sect appointment belongs to the person, not to a second roster.
    if (preserve_family and game.family and not game.family.extinct
            and any(member is npc for member in game.family.npcs)):
        npc.faction_id = faction.id if faction and faction is not game.family else None
        sync_offspring(game, npc)
        return True
    # A change of faction is not detention: preserve party, scene and encounter
    # references, and remove only competing authoritative person containers.
    for field in ('world_npcs', 'notable_npcs', 'relationship_npcs'):
        getattr(game, field).pop(npc.id, None)
    for group in [game.family, *game.sects.values()]:
        if group is not None:
            group.npcs[:] = [entry for entry in group.npcs if entry.id != npc.id]
    # The family roster is the membership record. Only a sect occupies the job slot.
    npc.faction_id = faction.id if faction and faction.kind == 'sect' else None
    if faction is not None:
        faction.npcs.append(npc)
    else:
        game.notable_npcs[npc.id] = npc
    sync_offspring(game, npc)
    return True


def detain_person(game, seed, npc_type, *, kind='prisoner'):
    if kind not in {'prisoner', 'concubine', 'living_puppet', 'second_nascent', 'external_avatar'}:
        raise ValueError('未知人物拘禁状态')
    identity = str(seed.get('npc_id') or seed.get('id') or '')
    npc = find_person(game, identity, include_inactive=True)
    if npc is None:
        child = next((row for row in game.player.offspring if str(row.get('id')) == identity), None)
        cached = next((row.get('npc') for row in game.encounter_npc_cache if str(row.get('id')) == identity), None)
        npc = npc_type(**person_seed(child or cached or seed, game.player.world))
    if not npc.alive:
        raise ValueError('已经陨落的人物不能被拘禁或复活')
    if npc.roster_state == 'retired':
        raise ValueError('该人物已经退出当前名册')
    if npc.roster_state == 'held' and (npc.custody or {}).get('holder_id') != game.id:
        raise ValueError('此人不受你控制')
    if npc.roster_state != 'held':
        npc.roster_origin = _detach(game, npc)
    else:
        # Adopt existing structure-10 held references without creating a person.
        npc.roster_origin.extend(_detach_spatial(game, npc))
    npc.roster_state = 'held'
    npc.custody = {'kind': kind, 'holder_id': game.id,
                   'since_age': (npc.custody or {}).get('since_age', game.player.age)}
    npc.death_reason = None
    game.inactive_npcs[npc.id] = npc
    sync_offspring(game, npc)
    return bind_relationship(game, dict(seed, id=npc.id, npc_id=npc.id), npc_type)


def release_person(game, identity, *, affinity=None, at_player=False):
    npc = find_person(game, str(identity), include_inactive=True)
    if npc is None or npc.roster_state != 'held' or (npc.custody or {}).get('holder_id') != game.id:
        raise ValueError('此人不在你的拘禁名册中')
    if not npc.alive:
        raise ValueError('已经陨落的人物不能释放为活人')
    # Personal releases happen where the carrier is now. Remote campaign
    # releases retain their own address and must not teleport to the player.
    if at_player:
        if npc.world != game.player.world:
            raise ValueError('受控人物不在当前界面，无法当面释放')
        release_scene = game.spatial_state.get('instances', {}).get(game.spatial_state.get('current'))
        address = release_scene.get('location_id') if release_scene and npc.world in {'lost', 'rift'} else game.player.location_id
        if not address or (npc.world in {'lost', 'rift'} and
                (not release_scene or (release_scene.get('kind') == 'lost') != (npc.world == 'lost'))):
            raise ValueError('当前缺少有效释放地点')
        npc.location_id = address
    npc.roster_origin.extend(_detach_spatial(game, npc))
    scene = game.spatial_state.get('instances', {}).get(game.spatial_state.get('current'))
    in_scene = scene is not None and npc.world == game.player.world and npc.world in {'lost', 'rift'}
    restored = False
    # Restore the former roster only when it still belongs to this world.
    for origin in npc.roster_origin:
        kind = origin['container']
        if in_scene:
            continue
        if kind in {'world_npcs', 'notable_npcs'}:
            getattr(game, kind)[npc.id] = npc
            restored = True
        elif kind in {'sect', 'family'}:
            group = game.family if kind == 'family' else game.sects.get(origin.get('id'))
            if group and not group.extinct and group.id == origin.get('id') and group.world == npc.world:
                group.npcs.insert(min(int(origin.get('index', len(group.npcs))), len(group.npcs)), npc)
                restored = True
    if not restored:
        if in_scene:
            original_scene = next((o for o in npc.roster_origin
                                   if o['container'] == 'spatial' and o.get('id') == scene['id']), None)
            # An ordinary resident surveying this same instance still owns its
            # original registry responsibility after release. Other instances
            # keep the existing local relationship roster rule.
            if original_scene and any(o['container'] == 'world_npcs' for o in npc.roster_origin):
                game.world_npcs[npc.id] = npc
            else:
                game.relationship_npcs[npc.id] = npc
            if scene.get('kind') == 'lost':
                scene.setdefault('families', family_rosters(scene))
            ids = scene.setdefault('npc_ids', [])
            ids.insert(min(int(original_scene.get('index', len(ids))), len(ids)) if original_scene else len(ids), npc.id)
            if not original_scene:
                npc.faction_id = None
        else:
            game.notable_npcs[npc.id] = npc
        faction = game.sects.get(npc.faction_id or '')
        if not in_scene and (faction is None or faction.extinct or faction.world != npc.world):
            npc.faction_id = None
    game.inactive_npcs.pop(npc.id, None)
    npc.roster_state, npc.custody, npc.roster_origin = 'active', None, []
    if affinity is not None:
        npc.affinity = affinity
    sync_offspring(game, npc)
    return npc


def kill_person(game, identity, reason):
    npc = find_person(game, str(identity), include_inactive=True)
    if npc is None:
        return None
    npc.alive, npc.death_reason = False, reason
    if npc.roster_state == 'held':
        _detach_spatial(game, npc)
        npc.roster_state, npc.custody = 'retired', None
    game.player.party[:] = [row for row in game.player.party if row.get('id') != npc.id]
    sync_offspring(game, npc)
    return npc


def bind_custody(game, npc_type):
    """Register new in-memory records; existing authority always wins.

    Legacy false-death correction belongs only to the registered 7 -> 8 step.
    No save/load path is allowed to resurrect a dead authoritative NPC here.
    """
    for field in ('prisoners', 'concubines'):
        rows = getattr(game.player, field)
        stale = set()
        for index, row in enumerate(rows):
            if field == 'concubines' and row.get('source') != 'captive':
                continue
            identity = str(row.get('npc_id') or row.get('id') or '')
            npc = find_person(game, identity, include_inactive=True)
            kind = 'prisoner' if field == 'prisoners' else 'concubine'
            if npc is not None and npc.alive and npc.roster_state == 'held' and (
                    (npc.custody or {}).get('kind') != kind or (npc.custody or {}).get('holder_id') != game.id):
                # Drop only the invalid action reference; keep the original actor.
                stale.add(index)
                continue
            if npc is not None and (not npc.alive or npc.roster_state == 'retired'):
                rows[index] = bind_relationship(game, row, npc_type)
            else:
                rows[index] = detain_person(game, row, npc_type, kind=kind)
        if stale:
            rows[:] = [row for index, row in enumerate(rows) if index not in stale]


def settle_puppet_person(game, puppet, *, outcome, reason=''):
    """A puppet body has its own combat fields; its source person has one life."""
    identity = puppet.get('source_npc_id')
    npc = find_person(game, str(identity), include_inactive=True) if identity else None
    if npc is None or puppet.get('type') != 'living':
        return
    if outcome == 'released' and npc.alive and npc.roster_state == 'held':
        for key in ('realm_index', 'layer', 'body_training', 'immortal_body_level', 'divine_sense_rank', 'main_technique_id', 'main_technique_level', 'lifespan'):
            if key in puppet:
                setattr(npc, key, copy.deepcopy(puppet[key]))
        release_person(game, npc.id, at_player=True)
    elif outcome == 'dead':
        kill_person(game, npc.id, reason)


def retire_owned_people(game):
    """Permanent departure ends ownership without fabricating deaths/rewards."""
    for npc in game.inactive_npcs.values():
        if (npc.custody or {}).get('kind') == 'second_nascent':
            continue
        if npc.roster_state == 'held' and (npc.custody or {}).get('holder_id') == game.id:
            npc.roster_state, npc.custody = 'retired', None
            sync_offspring(game, npc)

