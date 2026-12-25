"""Ordinary war identity, victory credit, market and escrow regressions."""

import pytest

from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.economy.state import ensure_regional_market
from cultivation_life.system.faction_geography import war_site
from cultivation_life.system.war import logistics
from cultivation_life.system.war.state import in_enemy_service
from test_other_systems_audit_fixes import api
from test_war_scoring_and_depots import family_game
from test_war_settlement_regressions import setup_war


@pytest.fixture(autouse=True)
def no_vote(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


def appoint(e, g, sect):
    e._war_relation(g, 'sect', g.family.id, sect).update(status='alliance', affinity=100.)
    e.store.save(g)
    e.family_action(g.id, 'send_sect', {'npc_id': 'family_heir', 'sect_id': sect})
    return e._load(g.id)


def prepare(e, g, war, side):
    war.update(battles=2, war_score=100. if side == 'attacker' else -100., preliminary_resolved=True)
    for npc in e._available_warriors(g, war, side):
        npc.combat_factor = 10000000.
    e.store.save(g)


def clan_war(e, g, target='wanmo'):
    e.store.save(g)
    e.family_action(g.id, 'diplomacy', {'target_id': target, 'status': 'war'})
    g = e._load(g.id)
    return g, g.wars[-1]


def test_enemy_invitation_rejected_until_peace(api):
    e, post = api
    g = appoint(e, family_game(e), 'wanmo')
    war = e._start_war(g, 'sect', 'tianjian', 'wanmo', initiated_by_player=True)
    e.store.save(g)
    assert 'family_heir' in war['roster']['defender']
    assert e.get_game(g.id)['family']['roster'][0]['in_enemy_service']
    before = e.store._path(g.id).read_bytes()
    for endpoint in ('family-action', 'party'):
        error = post(g.id, endpoint, action='invite', npc_id='family_heir', status=400)
        assert '敌方参战' in error['error']
        assert e.store._path(g.id).read_bytes() == before
    post(g.id, 'war-peace', war_id=war['id'], term='white_peace')
    post(g.id, 'family-action', action='invite', npc_id='family_heir')
    assert e.store.load(g.id).player.party == [{'id': 'family_heir'}]


def test_enemy_service_respects_defensive_guest_obligations(api, monkeypatch):
    e, _ = api
    g, war = setup_war(e)
    g.player.faction_id = None
    faction = g.intrigue_state['factions']['sect:wanmo']
    faction['guests'] = [{'npc_id': 'player', 'defense_required': True}]
    enemy = war['roster']['attacker'][0]
    assert not in_enemy_service(g, enemy)
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', True)
    assert e._player_war_side(g, war) == 'defender'
    assert in_enemy_service(g, enemy)
    faction['guests'][0]['defense_required'] = False
    assert not in_enemy_service(g, enemy)


@pytest.mark.parametrize('action', ['participate_round', 'conquest'])
def test_prewar_companion_fights_only_for_opponent(api, action):
    e, post = api
    g = appoint(e, family_game(e), 'wanmo')
    post(g.id, 'family-action', action='invite', npc_id='family_heir')
    g = e._load(g.id)
    war = e._start_war(g, 'sect', 'tianjian', 'wanmo', initiated_by_player=True)
    war['escaped']['defender'] = [i for i in war['roster']['defender'] if i != 'family_heir']
    e.store.save(g)
    view = post(g.id, 'war-action', action=action, war_id=war['id'], expected_battles=0)
    if action == 'conquest':
        event = view['pending_event']
        post(g.id, 'choice', choice_id='fight', event_id=event['id'], vanguard_id=event['vanguard_id'])
    saved = e.store.load(g.id)
    report = saved.last_combat_report
    assert 'family_heir' not in {row['id'] for row in report['player_roster']}
    assert 'family_heir' in {row['id'] for row in report['enemy_roster']}
    assert saved.wars[0]['preliminary_resolved'] and not saved.pending_event


def test_annex_into_clan_allows_new_appointment_and_credits_victory(api):
    e, post = api
    g = family_game(e)
    e._war_relation(g, 'sect', g.family.id, 'puti').update(status='alliance', affinity=100.)
    g, w = clan_war(e, g)
    prepare(e, g, w, 'attacker')
    post(g.id, 'war-peace', war_id=w['id'], term='annex')
    saved = e._load(g.id)
    assert saved.player.milestones['annexed_faction'] == 1
    newcomers = [n for n in saved.family.npcs if n.id != 'family_heir']
    assert newcomers and all(n.faction_id is None for n in newcomers)
    identity = newcomers[0].id
    post(g.id, 'family-action', action='send_sect', sect_id='puti', npc_id=identity)
    assert e._find_npc(e._load(g.id), identity).faction_id == 'puti'


@pytest.mark.parametrize('term', ['annex', 'dissolve'])
def test_clan_defeat_preserves_neutral_job_and_never_awards_winner_credit(api, term):
    e, post = api
    g = appoint(e, family_game(e), 'puti')
    g, w = clan_war(e, g, 'tianjian')
    g.player.hostility['family:' + g.family.id] = 120.
    g.player.story_flags.append('released_faction_prison:family:' + g.family.id)
    prepare(e, g, w, 'defender')
    post(g.id, 'war-peace', war_id=w['id'], term=term, concede=True)
    saved = e._load(g.id)
    assert saved.family.extinct and saved.player.offspring[0]['faction_id'] == 'puti'
    assert [s.id for s in saved.sects.values() for n in s.npcs if n.id == 'family_heir'] == ['puti']
    assert 'family_heir' not in saved.notable_npcs
    assert not {'annexed_faction', 'dissolved_former_jailer', 'dissolved_wanted_power'} & saved.player.milestones.keys()


def test_preexisting_clan_marker_does_not_block_or_replace_a_real_job(api):
    e, post = api
    g = family_game(e)
    for sect in ('wanmo', 'puti'):
        e._war_relation(g, 'sect', g.family.id, sect).update(status='alliance', affinity=100.)
    g.family.npcs[0].faction_id = g.family.id
    g.player.offspring[0]['faction_id'] = g.family.id
    e.store.save(g)
    post(g.id, 'family-action', action='send_sect', npc_id='family_heir', sect_id='puti')
    error = post(g.id, 'family-action', action='send_sect', npc_id='family_heir', sect_id='wanmo', status=400)
    assert '已经在宗门任职' in error['error']
    saved = e.store.load(g.id)
    assert saved.family.npcs[0].faction_id == saved.player.offspring[0]['faction_id'] == 'puti'


def test_clan_victory_credits_wanted_and_former_jailer(api):
    e, post = api
    g, w = clan_war(e, family_game(e))
    g.player.hostility['sect:wanmo'] = float(WORLD_SYSTEMS['faction_conflict']['wanted_threshold']) + 20
    g.player.story_flags.append('released_faction_prison:sect:wanmo')
    prepare(e, g, w, 'attacker')
    post(g.id, 'war-peace', war_id=w['id'], term='dissolve')
    milestones = e.store.load(g.id).player.milestones
    assert milestones['dissolved_former_jailer'] == milestones['dissolved_wanted_power'] == 1


@pytest.mark.parametrize('term,expected', [
    ('annex', (0, 1946, 195)), ('dissolve', (0, 0, 195)), ('white_peace', (1946, 0, 195)),
])
def test_refund_original_shares_and_historical_side(api, term, expected):
    e, post = api
    g, w = setup_war(e)
    e._add_war_participant(g, w, 'attacker', 'puti', 'tianjian')
    wallet = logistics.wallet(w, 'attacker')
    transfer_value(g, 'background:human', wallet, 2141, '军费结余')
    w['logistics']['sides']['attacker']['contributions'] = {'tianjian': 10000, 'puti': 1000}
    prepare(e, g, w, 'defender')
    if term == 'annex':
        post(g.id, 'war-action', war_id=w['id'], action='retreat')
        post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    else:
        post(g.id, 'war-peace', war_id=w['id'], term=term, concede=term != 'white_peace')
    saved = e.store.load(g.id)
    assert saved.wars[0]['peace_term'] == term and balance(saved, wallet) == 0
    assert tuple(balance(saved, 'organization:sect:' + i) for i in ('tianjian', 'wanmo', 'puti')) == expected
    before = list(saved.economy_v2['ledger'])
    logistics.refund(saved, saved.wars[0])
    assert saved.economy_v2['ledger'] == before
    history = e.get_game(g.id)['war_system']['wars'][0]
    assert history['player_side'] == 'attacker' and history['display_score'] == -100


@pytest.mark.parametrize('pay', [True, False])
def test_treaty_purchase_records_market_statistics_once(api, pay):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=-25. if pay else 90., preliminary_resolved=True)
    payer = 'organization:sect:' + ('tianjian' if pay else 'wanmo')
    transfer_value(g, 'background:human', payer, 10000, '采购款')
    site = g.sects['wanmo'].location_id if pay else war_site(e.maps, w)['id']
    key = 'human:' + site
    ensure_regional_market(g, e.maps, 'human', site)
    e.store.save(g)
    if pay:
        post(g.id, 'war-action', war_id=w['id'], action='retreat')
        post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    else:
        post(g.id, 'war-peace', war_id=w['id'], term='supplies')
    saved = e.store.load(g.id)
    cost = 10000 - balance(saved, payer)
    old, new = [state.economy_v2['markets'][key] for state in (g, saved)]
    assert cost > 0 and new['turnover'] - old['turnover'] == cost
    assert new['war_income'] - old.get('war_income', 0) == cost
    fee = balance(saved, 'operator:' + key) - balance(g, 'operator:' + key)
    assert new['fees'] - old['fees'] == fee > 0
    assert balance(saved, 'market:' + key) - balance(g, 'market:' + key) == cost - fee
    sold = 0
    for item, row in new['commodities'].items():
        prior = old['commodities'][item]
        assert row['volume'] - prior['volume'] == prior['stock'] - row['stock']
        sold += row['volume'] - prior['volume']
    assert sold == 3
