"""Command and settlement regressions for ordinary and strategic wars."""

from collections import Counter
import random
from unittest.mock import patch
import pytest
from test_other_systems_audit_fixes import api
from test_strategic_dispatch import reserve_game
from test_strategic_war import own_campaign
from test_war_negotiation_fixes import deploy
from cultivation_life.content_registry import WORLD_SYSTEMS, RACE_DEFINITIONS
from cultivation_life.engine.composition.strategic_war import bind
from cultivation_life.system.strategic_war import lifecycle
from cultivation_life.system.war import requirements, occupancy, logistics, supply
from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.economy import organizations, depot
from cultivation_life.world_state import race_pair


def setup_war(e, voice=True, seed=9910):
    g = e._load(e.create_game('战局复核', 'none', 'dao', seed, preset_id='nascent')['id'])
    g.player.faction_id = 'tianjian'
    if not voice:
        g.player.realm_index = 3
    g.pending_event = None
    relation = e._war_relation(g, 'sect', 'tianjian', 'wanmo')
    e._set_diplomatic_relation(g, relation, 'war', 'tianjian', 'wanmo', 'sect', -75)
    w = g.wars[0]
    assert w['controller'] == ('player' if voice else 'ai')
    return g, w


def advance(e, g, w):
    rng = random.Random(11)
    for _ in range(60):
        e._advance_diplomacy_unit(g, rng)
        if w['status'] == 'ended':
            break
    assert w['status'] == 'ended' and w['logistics']['refunded']
    assert not occupancy.busy(g, g.sects['tianjian'])
    e._advance_wars_unit(g, rng)
    assert sum(r.event_id == 'SYS_WAR_PEACE' and r.state_diff.get('war_id') == w['id'] for r in g.history) == 1


def test_no_voice_player_finishes_ai_war(api):
    e, post = api
    g, w = setup_war(e, False)
    e.store.save(g)
    for completed in range(12):
        post(g.id, 'war-action', war_id=w['id'], expected_battles=completed, action='participate_round')
        if e.store.load(g.id).wars[0]['status'] != 'active':
            break
    g = e._load(g.id)
    w = g.wars[0]
    assert w['status'] != 'active'
    if w['status'] != 'ended':
        post(g.id, 'war-peace', status=400, war_id=w['id'], term='white_peace')
    advance(e, g, w)


@pytest.mark.parametrize('retreat', [False, True])
def test_leave_faction_hands_back_command(api, retreat):
    e, post = api
    g, w = setup_war(e)
    e.store.save(g)
    if retreat:
        post(g.id, 'war-action', war_id=w['id'], action='retreat')
    post(g.id, 'leave-faction')
    g = e._load(g.id)
    w = g.wars[0]
    assert g.player.faction_id is None and not e._player_has_war_voice(g, w)
    advance(e, g, w)
    assert w['controller'] == 'ai'


def test_no_player_supply_on_remote_order(api, monkeypatch):
    e, post = api
    g, w = setup_war(e)
    transfer_value(g, 'background:human', logistics.wallet(w, 'attacker'), 1000000, '验收军费')
    e.store.save(g)
    seen = []
    consume = supply.consume_battle

    def inspect(game, war, side):
        if side != 'attacker':
            return consume(game, war, side)
        npcs = Counter(n.realm_index for n in requirements.deployed_people(game, war, side))
        assert requirements.groups(game, war, side) == npcs
        npc_only = {'world': war['world'], 'logistics': {'sides': {side: {'realm_groups': dict(npcs)}}}}
        expected = requirements.energy(game, npc_only, side)
        key = logistics.wallet(war, side)
        before = balance(game, key)
        result = consume(game, war, side)
        actual = before - balance(game, key)
        seen.append((expected, actual))
        return result

    monkeypatch.setattr(supply, 'consume_battle', inspect)
    post(g.id, 'war-action', war_id=w['id'], expected_battles=w['battles'], action='round')
    assert seen and seen[0][0] == seen[0][1]


@pytest.mark.parametrize('deadline', ['war_truce_until_unit', 'truce_until_unit'])
def test_truce_covers_allied_entry(api, deadline):
    e, post = api
    g, w = setup_war(e)
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='alliance', affinity=100.0)
    e.store.save(g)
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')
    g = e._load(g.id)
    assert g.wars[0]['status'] == 'ended'
    pact = e._war_relation(g, 'sect', 'tianjian', 'wanmo')
    assert pact['war_truce_until_unit'] > g.diplomacy_unit
    for field in ('war_truce_until_unit', 'truce_until_unit'):
        if field != deadline:
            pact.pop(field, None)
    g.player.faction_id = 'puti'
    w = e._start_war(g, 'sect', 'puti', 'wanmo', initiated_by_player=True)
    e.store.save(g)
    assert not any(a['id'] == 'tianjian' for a in e.get_game(g.id)['war_system']['wars'][0]['callable_allies'])
    post(g.id, 'war-action', status=400, war_id=w['id'], action='call_allies', ally_id='tianjian')
    assert 'tianjian' not in e._coalition_ids(e.store.load(g.id).wars[-1], 'attacker')
    g.diplomacy_unit = pact[deadline]
    assert any(a['id'] == 'tianjian' for a in e._allied_powers(g, w, 'attacker'))


def test_strategic_dissolution_reports_last_withdrawal(api):
    from cultivation_life.system.sect_tasks import state

    e, _ = api
    g, row, _, _ = reserve_game(e)
    sect = g.sects['taixuan']
    w = next(w for w in g.wars if w['attacker_id'] == sect.id)
    assert len(w['coalitions']['attacker']) == 1
    board = state.ensure(g, sect)
    board['dissolve_pending'] = True
    state.event(g, sect, 'dissolution', '长期欠薪，山门解散。')
    e._annual_sect_update(g, random.Random(2))
    assert sect.extinct
    e.store.save(g)
    g = e._load(g.id)
    row = g.strategic_war_state['wars'][0]
    w = next(c for c in g.wars if c['id'] == w['id'])
    obj = next(o for o in row['objectives'] if o['campaign_id'] == w['id'])
    assert obj['status'] == 'completed' and obj['result'] == -1
    assert row['receipts'][w['id']]['terminal'] and w['campaign_phase'] == 'returning'
    assert not w['logistics'].get('refunded')


def test_ally_who_is_a_defensive_guest_cannot_fight_self(api, monkeypatch):
    e, post = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', True)
    g = e._load(e.create_game('客卿参战', 'none', 'dao', 9910, preset_id='nascent')['id'])
    g.player.faction_id = 'tianjian'
    g.pending_event = None
    guest = g.sects['puti'].npcs[0]
    e._ensure_intrigue_faction(g, 'sect', 'wanmo')['guests'].append(
        dict(npc_id=guest.id, name=guest.name, defense_required=True, offense_opt_in=False)
    )
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='alliance', affinity=100.0)
    w = e._start_war(g, 'sect', 'tianjian', 'wanmo', initiated_by_player=True)
    assert guest.id in w['roster']['defender']
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='call_allies', ally_id='puti')
    g = e._load(g.id)
    w = g.wars[0]
    assert 'puti' in e._coalition_ids(w, 'attacker')
    forces = [{n.id for n in e._available_warriors(g, w, s)} for s in ('attacker', 'defender')]
    assert not forces[0] & forces[1]
    assert guest.id in forces[1] and w['roster_owner'][guest.id] == 'wanmo'


def test_two_ordinary_wars_do_not_share_soldiers(api, monkeypatch):
    e, _ = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)
    g, w = setup_war(e)
    e.store.save(g)
    with patch.object(e, '_vote_probability', return_value=1.0), pytest.raises(ValueError, match='不能另开战役'):
        e.propose_sect_diplomacy(g.id, 'puti', 'war')
    g = e._load(g.id)
    assert len(g.wars) == 1 and g.wars[0]['id'] == w['id']
    assert g.sect_relations.get(race_pair('tianjian', 'puti'), {}).get('status') != 'war'


def test_draw_cannot_become_vassal_victory(api, monkeypatch):
    e, post = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)
    g, w = setup_war(e)
    w['morale'] = dict(attacker=1.0, defender=1.0)
    for s in ('attacker', 'defender'):
        account = logistics.wallet(w, s)
        transfer_value(g, account, 'background:human', balance(g, account), '测试双边断供')
        w['logistics']['sides'][s]['items'].clear()
        org = g.sects[w[s + '_id']]
        key = depot.treasury(g, org)
        transfer_value(g, key, 'background:human', balance(g, key), '测试无力增援')
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], expected_battles=w['battles'], action='round')
    g = e._load(g.id)
    w = g.wars[0]
    assert w['status'] == 'peace_ready' and w['winner'] is None and w['war_score'] == 0
    post(g.id, 'war-peace', status=400, war_id=w['id'], term='vassal', concede=True)
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')
    ended = e.store.load(g.id).wars[0]
    assert ended['status'] == 'ended' and ended['winner'] is None


def test_outdated_enemy_offer_is_not_permanently_stuck(api):
    e, post = api
    g, w = setup_war(e)
    w['war_score'] = -40
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    g = e._load(g.id)
    w = g.wars[0]
    who = next(d['target_id'] for d in w['peace_offer']['demands'] if d['term'] == 'execute')
    npc = e._find_npc(g, who)
    npc.alive = False
    npc.death_reason = '寿终'
    e.store.save(g)
    accept = dict(war_id=w['id'], action='accept_ai_peace')
    post(g.id, 'war-action', **accept)
    g = e.store.load(g.id)
    updated = g.wars[0]['peace_offer']
    assert g.wars[0]['status'] == 'peace_ready' and updated['revision'] == 1
    assert all(d['target_id'] != who for d in updated['demands'])
    post(g.id, 'war-action', status=400, **accept)
    assert e.store.load(g.id).wars[0]['status'] == 'peace_ready'
    post(g.id, 'war-action', offer_revision=1, **accept)
    ended = e.store.load(g.id).wars[0]
    assert ended['status'] == 'ended' and ended['peace_terms'] == updated['demands']
    post(g.id, 'war-action', status=400, offer_revision=1, **accept)


def test_ordinary_refund_rounding_goes_only_to_contributors(api, monkeypatch):
    e, post = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)
    g, w = setup_war(e)
    others = [
        s
        for s in g.sects.values()
        if s.world == 'human' and s.kind == 'sect' and not s.extinct and s.id not in {'tianjian', 'wanmo'}
    ]
    assert len(others) >= 2
    for ally in others[:2]:
        e._add_war_participant(g, w, 'attacker', ally.id, 'tianjian')
    pool = logistics.entities(g, w, 'attacker')
    for org in pool:
        organizations.register(g, 'sect', org.id, org.world)
    wallet = logistics.wallet(w, 'attacker')
    transfer_value(g, wallet, 'background:human', balance(g, wallet), '清空隔离战役原余额')
    for org in pool[:2]:
        transfer_value(g, 'background:human', depot.treasury(g, org), 2, '测试原宗门拨款')
        transfer_value(g, depot.treasury(g, org), wallet, 2, '测试真实出资')
    transfer_value(g, wallet, 'background:human', 1, '测试开支')
    w['logistics']['sides']['attacker']['contributions'] = {org.id: 2 for org in pool[:2]}
    e.store.save(g)
    g = e._load(g.id)
    before = {org.id: balance(g, depot.treasury(g, org)) for org in pool}
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')
    g = e._load(g.id)
    diff = {org.id: balance(g, depot.treasury(g, org)) - before[org.id] for org in pool}
    assert g.wars[0]['status'] == 'ended'
    assert diff[pool[-1].id] == 0 and sum(diff.values()) == 3


def test_missing_race_blocks_personal_offense(api, monkeypatch):
    e, post = api
    g, row, w = own_campaign(e)
    deploy(e, g, w)
    e.store.save(g)
    monkeypatch.delitem(RACE_DEFINITIONS, row['defender'])
    g = e._load(g.id)
    from cultivation_life.system.strategic_war import rules

    assert row['defender'] not in rules.local_races(row['world'])
    shown = e.get_game(g.id)['war_system']['strategic']['wars'][0]
    c = next(c for c in shown['campaigns'] if c['id'] == w['id'])
    assert not c['can_participate']
    post(
        g.id,
        'strategic-war',
        status=400,
        action='participate_round',
        war_id=row['id'],
        campaign_id=w['id'],
        expected_revision=row['revision'],
        command_seq=1,
        command_id='absent-content',
    )
    saved = next(c for c in e._load(g.id).wars if c['id'] == w['id'])
    assert saved['battles'] == 0


@pytest.mark.parametrize('case', ['another_world', 'second_front', 'already_decided'])
def test_intervention_boundaries(api, case, monkeypatch):
    e, post = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', True)
    g, row, own = own_campaign(e)
    if case == 'second_front':
        w = next(w for w in g.wars if w.get('strategic_war_id') == row['id'] and w != own)
    elif case == 'another_world':
        w = e._start_war(g, 'sect', 'tianjian', 'wanmo', prepare_supplies=False)
    else:
        from cultivation_life.system.strategic_war.materialization import materialize

        source = materialize(bind(e), g, 'spirit', 'human', random.Random(811))
        other = materialize(bind(e), g, 'spirit', 'woodborn', random.Random(812))
        w = e._start_war(g, 'sect', source.id, other.id)
        w['morale']['defender'] = 0
        assert e._finish_war_by_morale(g, w)
    oid = g.player.faction_id
    assert oid not in e._coalition_ids(w, 'defender') + e._coalition_ids(w, 'attacker')
    e.store.save(g)
    view = e.get_game(g.id)
    section = next(s for s in view['intrigue_system']['sections'] if s['kind'] == 'sect')
    listed = any(t['id'] == w['id'] for t in section['war_targets'])
    assert not listed
    with patch.object(e, '_intrigue_vote_chance', return_value=(1.0, [])):
        post(
            g.id,
            'intrigue-resolution',
            status=400,
            kind='sect',
            resolution_type='intervene_war',
            target_id=w['id'],
            player_vote=True,
        )
    saved = e._load(g.id)
    actual = next(a for a in saved.wars if a['id'] == w['id'])
    assert oid not in e._coalition_ids(actual, 'defender')


def test_declaration_against_an_ally(api, monkeypatch):
    e, post = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)
    g, w = setup_war(e)
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='alliance', affinity=100.0)
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='call_allies', ally_id='puti')
    g = e._load(g.id)
    assert 'puti' in e._coalition_ids(g.wars[0], 'attacker')
    with patch.object(e, '_vote_probability', return_value=1.0), pytest.raises(ValueError, match='不能另开战役'):
        e.propose_sect_diplomacy(g.id, 'puti', 'war')
    g = e._load(g.id)
    status = g.sect_relations[race_pair('tianjian', 'puti')]['status']
    assert status == 'alliance' and 'puti' in e._coalition_ids(g.wars[0], 'attacker')


def test_available_local_sect_can_intervene(api, monkeypatch):
    e, post = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', True)
    g, w = setup_war(e)
    g.player.faction_id = 'puti'
    g.sects['puti'].founded_by_player = True
    e.store.save(g)
    section = next(s for s in e.get_game(g.id)['intrigue_system']['sections'] if s['kind'] == 'sect')
    assert w['id'] in {t['id'] for t in section['war_targets']}
    command = dict(kind='sect', resolution_type='intervene_war', target_id=w['id'], player_vote=True)
    with patch.object(e, '_intrigue_vote_chance', return_value=(1.0, [])):
        post(g.id, 'intrigue-resolution', **command)
    post(g.id, 'intrigue-resolution', status=400, **command)
    assert e._coalition_ids(e.store.load(g.id).wars[0], 'defender').count('puti') == 1
