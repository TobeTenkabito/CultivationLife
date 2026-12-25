"""Bounded visual identities, read-only and independent of combat/randomness."""
from hashlib import sha256

from .relationship_records import find_person
from .visual_selection import select_assets
from .character_visuals import character_appearance

MIRROR_VARIANTS = frozenset({'heart_demon', 'heavenly_demon', 'corpse_self', 'corpse_primal', 'corpse_superego'})
HUNT_BEAST_ASSETS = {'裂岩妖狼': 'hunt-rock-wolf', '青翎灵鹫': 'hunt-jade-eagle',
                     '噬金妖猿': 'hunt-gold-ape', '碧甲刀螳': 'hunt-jade-mantis'}


def beast_asset(name):
    return HUNT_BEAST_ASSETS.get(name) or beast_kind(name)


def beast_kind(name):
    if any(word in name for word in ('鹰', '鹫', '鸟', '禽', '鹏', '鹤', '鸦', '隼')):
        return 'avian'
    if any(word in name for word in ('虫', '螳', '蝎', '蛛', '蜂', '蛾', '蝶', '蚁', '蝉')):
        return 'insect'
    if any(word in name for word in ('虎', '狼', '熊', '豹', '狮', '兽', '猿', '鹿', '牛')):
        return 'quadruped'
    return ('avian', 'quadruped', 'insect')[int.from_bytes(sha256(name.encode()).digest()[:2], 'big') % 3]


def _gender(value, identity):
    return value if value in {'male', 'female'} else ('male', 'female')[sha256(identity.encode()).digest()[2] % 2]


DUELISTS = {
    ('dao', 'male'): ('reed-sword', 'stone-gauntlet', 'red-gourd', 'tortoise-shield', 'copper-abacus', 'pine-zither', 'wheelwright'),
    ('dao', 'female'): ('lotus-pike', 'frost-flute', 'silver-thread', 'crane-whisk', 'jade-rings', 'rain-umbrella'),
    ('demonic', 'male'): ('raven-banner',), ('demonic', 'female'): ('twin-hooks',),
    ('ghost', 'female'): ('moth-lantern', 'clay-seal'),
    ('confucian', 'male'): ('ink-brush',), ('confucian', 'female'): ('silk-fan',),
    ('buddhist', 'male'): ('bell-monk',),
}

# Extra appearances for group scenes share a painted sheet but keep the
# demonic attack and guard choreography in their own replay declarations.
DEMONIC_ALTERNATES = {
    'male': ('copper-abacus', 'red-gourd', 'stone-gauntlet'),
    'female': ('silver-thread', 'jade-rings', 'rain-umbrella'),
}

COMPANION_ART = {'male': 'duelist-companion-pine', 'female': 'duelist-companion-apricot'}
HUMANOID_ART = ('mechanical-puppet', 'mechanical-bastion', 'mechanical-crane')
CORPSE_ART = {'male': ('corpse-male', 'corpse-marshal'), 'female': ('corpse-female', 'corpse-lotus')}


def _ordered_art(choices, identity):
    """Stable first choice for a lone unit. The shared selector resolves duplicates."""
    offset = int.from_bytes(sha256(identity.encode()).digest()[:2], 'big') % len(choices)
    return choices[offset:] + choices[:offset]


def _human_assets(path, gender, identity, *, companion=False, adult=True):
    faction = 'demonic' if path == 'demonic' else 'dao'
    if adult:
        designs = DUELISTS.get((path, gender), DUELISTS[faction, gender])
        pool = ['duelist-' + key for key in _ordered_art(designs, identity)]
        if path == 'demonic':
            pool.extend('duelist-demonic-' + key for key in DEMONIC_ALTERNATES[gender])
        elif len(designs) < 4:
            pool.extend('duelist-' + key for key in DUELISTS['dao', gender] if key not in designs)
        if companion and path == 'dao':
            pool.insert(0, COMPANION_ART[gender])
        return pool
    pool = [f"{faction}-{i}-{'m' if gender == 'male' else 'f'}" for i in _ordered_art((1, 2, 3), identity)]
    if faction == 'dao':
        if companion:
            pool.insert(0, f'companion-{gender}')
        else:
            pool.append(f'companion-{gender}')
    return pool


def _team_visuals(game, target, hero, player_units=None):
    """Read the actual deployed units only; never synthesize extra combatants."""
    puppets = {str(row.get('id')): row for row in game.player.puppets}
    party = {str(row.get('npc_id') or row.get('id')): row for row in game.player.party}
    allies = {str(row.get('npc_id') or f'story-ally-{i}'): row for i, row in enumerate(target.get('player_allies', []))}
    members = target.get('members') or [dict(target, id=target.get('npc_id') or 'enemy-0',
        name=target.get('target_name', '未知对手'), kind='beast' if target.get('combat_type') == 'beast' else 'cultivator')]
    enemy = [dict(row, id=str(row.get('npc_id') or f'enemy-{i}')) for i, row in enumerate(members)]
    own = [vars(row) if not isinstance(row, dict) else row for row in player_units] if player_units is not None else [
        dict(id='player', name=game.player.name, kind='player', power=1, integrity=1)]
    pools, requests = [], []
    teams, counts = {}, {}
    for side, rows in [('hero', own), ('npc', enemy)]:
        eligible = [row for row in rows if float(row.get('integrity', 1)) > 0 and float(row.get('power', 1)) > 0]
        counts[side] = len(eligible)
        team = []
        for row in eligible[:12]:
            key, kind = str(row['id']), str(row.get('kind', 'cultivator'))
            facts = {**allies.get(key, {}), **party.get(key, {}), **puppets.get(key, {}), **row}
            source_id = str(facts.get('source_npc_id') or facts.get('npc_id') or
                            (row.get('name', target.get('target_name', key)) if key.startswith('enemy-') else key))
            person = find_person(game, source_id, include_inactive=True) if kind != 'player' else None
            cached = next((entry.get('npc') or {} for entry in game.encounter_npc_cache if str(entry.get('id')) == source_id), {}) if person is None else {}
            path = person.path if person else cached.get('path', facts.get('path', target.get('path', 'dao')))
            original_gender = person.gender if person else cached.get('gender', facts.get('gender', target.get('gender', target.get('target_gender')) if side == 'npc' and len(rows) == 1 else None))
            gender = _gender(original_gender, source_id)
            variant = facts.get('visual_variant', target.get('visual_variant')) if side == 'npc' and target.get('combat_type') == 'trial' else None
            if variant in MIRROR_VARIANTS:
                pool = [hero]
                gender = (game.player.ghost_host_body or {}).get('gender', game.player.gender)
                if hero.endswith('-shared'):
                    gender = None
            elif kind == 'player':
                pool = [hero]
                gender = hero.rsplit('-', 1)[1]
                if gender == 'shared':
                    gender = None
            elif kind == 'mechanical':
                from .puppet_content import FORMS
                form = facts.get('form', 'humanoid')
                pool = ([f'mechanical-{form}'] if form in FORMS and form != 'humanoid'
                        else _ordered_art(HUMANOID_ART, key))
                gender = None
            elif kind == 'corpse':
                pool = _ordered_art(CORPSE_ART[gender], source_id)
            elif kind == 'beast':
                pool = [beast_asset(str(row.get('name', target.get('target_name', '妖兽'))))]
                gender = None
            else:
                age = person.age if person else cached.get('age', facts.get('age', target.get('age', 18)))
                race = person.race if person else cached.get('race', facts.get('race', target.get('race', 'human')))
                pool = _human_assets(path, gender, source_id or str(row.get('name', '')),
                                     companion=kind in {'companion', 'living'}, adult=race == 'human' and age >= 18)
                appearance = character_appearance(person or {**facts, **cached, 'path':path, 'gender':gender,
                    'race':cached.get('race', facts.get('race', target.get('race', 'human')))}, role='npc')
                if appearance:
                    pool = [appearance['combat']]
            member = dict(id=key[:96], kind=kind, gender=gender,
                name=str(row.get('name', '无名参战者'))[:64],
                weight=round(max(.001, float(row.get('power', 1)) * float(row.get('integrity', 1))), 4))
            if variant in MIRROR_VARIANTS:
                member['visual_variant'] = variant
            elif kind == 'clone':
                member['visual_variant'] = 'clone'
            from .system.divine_lights import visual_lights
            lights = (visual_lights(game.player, player=True) if kind == 'player' or variant in MIRROR_VARIANTS
                      else visual_lights(person or cached or facts) if kind not in {'mechanical', 'corpse'} else [])
            if lights:
                member['visual_lights'] = lights
            team.append(member)
            pools.append(pool)
            requests.append(member)
        teams[side] = team
    for member, asset in zip(requests, select_assets(pools)):
        member['asset'] = asset
    return teams, counts


def combat_identity(game, target, *, player_units=None):
    """Snapshot the participants before deaths/possession can change identity."""
    player = game.player
    host = player.ghost_host_body or {}
    hero_path = 'demonic' if host.get('path', player.path) == 'demonic' else 'dao'
    hero_gender = host.get('gender', player.gender)
    hero_gender = hero_gender if hero_gender in {'male', 'female'} else 'male'
    natal = game.natal_artifact or {}
    artifact = next((a for a in player.crafted_artifacts if a.get('id') == natal.get('crafted_artifact_id')), None) if natal.get('crafted_artifact_id') else None
    hero = f'{hero_path}-{hero_gender}'
    from .character_skins import appearance as skin_appearance
    appearance = skin_appearance(player)
    if appearance and appearance.get('combat'):
        hero = appearance['combat']
    teams, counts = _team_visuals(game, target, hero, player_units)
    return dict(schema_version=2, hero=hero, **({'hero_form': appearance['static']} if appearance else {}),
                enemy=teams['npc'][0]['asset'] if teams['npc'] else None,
                teams=teams, team_counts=counts,
                natal_item_id=natal.get('item_id'), natal_mold_id=artifact.get('mold_id') if artifact else None)


def report_visuals(game, target, report, *, identity=None):
    domains = any(row.get('voisinage', {}).get('animation', {}).get('fields')
                  for row in report.get('rounds', []))
    if not any(row.get('ordinary_exchange') and row.get('initiative') in {'player', 'enemy'}
               for row in report.get('rounds', [])) and not domains:
        return None
    roster = report.get('player_roster')
    # Trial summaries intentionally expose only the player's name and power,
    # not BattleUnit IDs. Their authoritative participant is still the player.
    if not roster or not all('id' in row and 'kind' in row for row in roster):
        roster = None
    if identity is not None and not domains:
        return identity
    import copy
    visual = copy.deepcopy(identity) if identity is not None else combat_identity(game, target, player_units=roster)
    # Resumable trials project the frozen battle capabilities, never today's body.
    from .system.divine_lights import IDS
    profiles = {event['owner']: event.get('effects', {}) for row in report.get('rounds', [])
                for event in row.get('voisinage', {}).get('divine_lights', {}).get('events', [])
                if event.get('kind') == 'profile'}
    trial = game.active_trial or {}
    frozen = {row['id']: row.get('capabilities', {}).get('divine_lights', {})
              for row in trial.get('snapshot', {}).get('units', [])}
    for members in visual.get('teams', {}).values():
        for member in members:
            effects = frozen.get(member['id'], profiles.get(member['id']))
            if effects is not None:
                member.pop('visual_lights', None)
                lights = [key for key in IDS if effects.get(key)]
                if lights:
                    member['visual_lights'] = lights
    if domains:
        # Local presentation preferences and OS entropy never consume combat RNG.
        from .runtime import persistence_root
        from .ui_preferences import load_ui_preferences
        from secrets import choice
        defaults = dict(outline='mist', pattern='mist', palette='jade', control='rings', density=65)
        from .domain_styles import project, available, controls
        settings = project(load_ui_preferences(persistence_root()).get('voisinage_appearance', defaults), game.player.path)
        owners = dict.fromkeys(f['owner'] for row in report['rounds']
            for f in row.get('voisinage', {}).get('animation', {}).get('fields', []))
        existing = report.get('visual', {}).get('domains', {})
        def appearance(owner):
            if owner in existing:
                return existing[owner]
            if owner == 'player':
                return dict(settings)
            person = find_person(game, owner, include_inactive=True)
            member = next((r for r in target.get('members', []) if str(r.get('npc_id') or r.get('id')) == owner), {})
            path = person.path if person else member.get('path', target.get('path'))
            styles = [r['id'] for r in available(path)]
            return dict(defaults, palette=choice(('rose','peach','gold','lime','green','jade','cyan','blue',
                       'indigo','violet','lilac','pink')), outline=choice(styles), pattern=choice(styles),
                       control=choice([r['id'] for r in controls(path)]))
        visual['domains'] = {owner: appearance(owner) for owner in list(owners)[:64]}
    return visual
