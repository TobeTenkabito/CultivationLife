"""Read-only identity occupancy shared by ordinary people and civilian travel."""


def research_assignments(game):
    runtime = game.heavens_state.get('runtime') or {}
    rows = ([runtime['sea_echo']] if runtime.get('sea_echo') else []) + list(runtime.get('contacts', {}).values())
    return [(echo, echo[key]) for echo in rows for key in ('mission', 'freight', 'migration') if echo.get(key)]


def assignment_person(echo, row):
    return row.get('person_id', echo['visitor_id'])


_ANY_PERSON = object()


def _deployment_rows(game, exclude_war=None, target=_ANY_PERSON):
    runtime = game.heavens_state.get('runtime', {})
    for scope in game.economy_v2.get('administrations', {}).values():
        for unit in scope.get('garrison', {}).get('units', []):
            if target is not _ANY_PERSON and unit['person_id'] != target:
                continue
            if unit['phase'] not in {'home', 'lost'}:
                observed = (unit['phase'] == 'stationed' and game.player.world == scope['world']
                            and game.player.location_id == unit['destination'])
                yield unit['person_id'], {**unit, 'id': 'garrison:' + scope['id'],
                                          'scope': scope['id'], 'observed': observed}
    for outpost in runtime.get('outposts', {}).values():
        # Only the first active unit per person at each outpost participates
        # in the exclusion check, even if several journeys mention that person.
        seen = set()
        for unit in outpost['units']:
            identity = unit['person_id']
            if target is not _ANY_PERSON and identity != target:
                continue
            if unit['phase'] not in {'home', 'lost'} and identity not in seen:
                seen.add(identity)
                if not exclude_war or unit.get('war_id') != exclude_war:
                    yield identity, {**unit, 'observed': True, 'outpost_id': outpost['id']}
    for war in game.wars:
        if war.get('id') == exclude_war or not (war.get('strategic_war_id') or war.get('outpost_id')):
            continue
        if war.get('status') in {'active', 'peace_ready', 'withdrawing'}:
            for journeys in war.get('journeys', {}).values():
                for row in journeys:
                    if target is not _ANY_PERSON and row['person_id'] != target:
                        continue
                    if row['phase'] not in {'home', 'lost'}:
                        yield row['person_id'], {**row, 'war_id': war['id']}
    campaign = runtime.get('campaign')
    if campaign:
        for unit in campaign['units']:
            if target is not _ANY_PERSON and unit['person_id'] != target:
                continue
            if unit['phase'] not in {'home', 'lost'}:
                yield unit['person_id'], unit
    frontier = runtime.get('frontier')
    if frontier and frontier['status'] == 'active':
        yield frontier['person_id'], frontier


def _assignment_rows(game, exclude_war=None, target=_ANY_PERSON):
    for scope in game.economy_v2.get('administrations', {}).values():
        for case in scope.get('protocols', {}).get('cases', []):
            if target is not _ANY_PERSON and case.get('reviewer') != target:
                continue
            if case['stage'] == 'reviewing':
                yield case.get('reviewer'), dict(id=case['id'], phase='review')
    agendas = game.economy_v2.get('institution_agendas', {}).get('scopes', {})
    for row in agendas.values():
        job = row.get('job')
        if job and (target is _ANY_PERSON or job['person'] == target):
            yield job['person'], job
    for key, row in agendas.items():
        if target is _ANY_PERSON or row.get('delegate') == target:
            yield row.get('delegate'), dict(id='institution-delegate:' + key, phase='institution')
    westward = game.yaochi_state.get('westward', {})
    lesson = westward.get('project')
    if lesson and lesson.get('kind') == 'guidance':
        yield lesson.get('teacher'), dict(id='guidance:' + lesson['id'], phase='guidance')
    chapter = westward.get('purple_east', {}).get('work')
    if chapter:
        yield chapter.get('companion'), dict(id='purple-east:celestial:cloud-palace', phase='purple_east')
    visit = westward.get('antiquity', {}).get('active')
    if visit:
        yield visit.get('companion'), dict(id=visit['id'], phase='antiquity')
    for estate in game.economy_v2.get('estates', {}).values():
        steward = estate.get('operating_lease', {}).get('steward')
        if (target is _ANY_PERSON and steward is not None) or target == steward:
            yield steward, dict(id=estate['id'], phase='garden')
    for entry in westward.get('fair', {}).get('entries', []):
        if entry['status'] == 'active':
            yield entry.get('opponent'), dict(id=entry['id'], phase='fair')
    bureaus = game.heavenly_court.get('bureaus', {})
    for job in bureaus.get('jobs', []):
        if job['status'] == 'active':
            if job['person'] != 'player':
                yield job['person'], job
            if job['offer'].get('operation') == 'rescue' and job['offer']['target'] != 'player':
                yield job['offer']['target'], job
    for case in bureaus.get('inquiries', []):
        if case['status'] == 'active' and case['stage'] in {'review', 'execute'}:
            yield case.get('reviewer'), dict(id=case['id'], phase='review')
    yield from _deployment_rows(game, exclude_war, target)
    for key in ('ruins', 'mirror'):
        survey = game.heavens_state.get('runtime', {}).get(key, {}).get('survey')
        if survey and survey['status'] == 'active':
            yield survey['person_id'], survey
    for echo, mission in research_assignments(game):
        if mission['status'] == 'active':
            yield assignment_person(echo, mission), mission


def _first_by_person(rows):
    result = {}
    for identity, row in rows:
        if identity is not None:
            result.setdefault(identity, row)
    return result


def deployment_index(game):
    return _first_by_person(_deployment_rows(game))


def assignment_index(game):
    """Local to one roster traversal. Actions must resolve current assignments anew."""
    return _first_by_person(_assignment_rows(game))


def deployment_assignment(game, identity, *, exclude_war=None):
    return next((row for person, row in _deployment_rows(game, exclude_war, identity) if person == identity), None)


def research_assignment(game, identity, *, exclude_war=None):
    return next((row for person, row in _assignment_rows(game, exclude_war, identity) if person == identity), None)


def travelling(mission):
    return bool(mission and mission['phase'] in {'gathering', 'outbound', 'transport', 'returning',
                                                'homeward', 'local_outbound', 'local_return', 'campaign'})


def in_transit(game, identity):
    return travelling(research_assignment(game, identity))


def require_unassigned(game, identity):
    active = game.dungeon_state.get('active')
    site = game.dungeon_state.get('instances', {}).get(active, {})
    if any(r['npc_id'] == identity and r['state'] in {'joined','hostile'} for r in site.get('roles', {}).values()):
        raise ValueError('此人正在副本内同行或交战，不能同时安排其他职责')
    if deployment_assignment(game, identity):
        raise ValueError('此人已有先遣部署，结束前不能另行安排关系或同行职责')
    if research_assignment(game, identity):
        raise ValueError('此人已有访学行程，返乡前不能另行安排关系或同行职责')


def route_occupied(game, source, destination, *, exclude=None):
    from .system.heavens.definitions import default_site
    from .regional_context import task_active
    # A personal crossing that already reserved the lane keeps it when an NPC
    # finishes studying and queues its return during that same world year.
    runtime = game.heavens_state.get('runtime') or {}
    for task in runtime.get('tasks', []):
        if task['status'] not in {'reserved', 'running', 'paused'} or task['action'] not in {'visit_depart', 'visit_return'}:
            continue
        from .system.heavens.definitions import VISIT_DESTINATIONS
        a, b = default_site(task['target_id']).world, default_site(VISIT_DESTINATIONS[task['target_id']]).world
        if task['action'] == 'visit_return':
            a, b = b, a
        if (source, destination) == (a, b):
            return exclude != game.id
    for echo, mission in research_assignments(game):
        if assignment_person(echo, mission) == exclude or mission['status'] != 'active' or mission['phase'] in {'studying', 'settling'}:
            continue
        # A suspended foreign trip retains its person and escrow, but cannot
        # reserve a live lane forever and prevent entry into its owning world.
        # On entry it resumes behind any already reserved personal crossing.
        if not task_active(game, default_site(echo['id']).world):
            continue
        a, b = default_site(echo['id']).world, default_site(mission['destination']).world
        if mission['phase'] == 'returning':
            a, b = b, a
        if (source, destination) == (a, b):
            return True
    return False


def outpost_lane_holder(game, *, eligible=None, source=None, destination=None):
    """One civilian frontier lane; suspended foreign trips do not block entry."""
    from .regional_context import task_active
    from .system.heavens.outpost_definitions import is_target, ENDPOINTS
    from .npc_custody import is_free
    from .relationship_records import find_person
    runtime = game.heavens_state.get('runtime', {})
    def matches(row):
        return not source or {row.get('source'), row.get('destination')} == {source, destination}
    if any(is_target(t.get('target_id')) and t['action'] in {'outpost_depart', 'outpost_return'}
           and t['status'] in {'reserved', 'running', 'paused'}
           and matches(runtime.get('outposts', {}).get(t['target_id'], {})) for t in runtime.get('tasks', [])):
        return game.id
    candidates = []
    for row in runtime.get('outposts', {}).values():
        if not matches(row):
            continue
        for unit in row['units']:
            world = row['source'] if unit['phase'] == 'outbound' else row['destination']
            npc = find_person(game, unit['person_id'], include_inactive=True)
            if (unit['phase'] in {'outbound', 'returning'} and task_active(game, world) and npc and is_free(npc)
                    and (npc.world, npc.location_id) == (world, ENDPOINTS[world])
                    and npc.id not in game.intrigue_state.get('npc_prisons', {})
                    and (eligible is None or eligible(row, unit, npc))):
                candidates.append(unit)
    return min(candidates, key=lambda u: (-bool(u['progress']), u['wallet']))['person_id'] if candidates else None
