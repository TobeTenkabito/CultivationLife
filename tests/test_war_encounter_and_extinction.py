"""Persisted war encounters, casualties, defunct parties and treaty previews."""
import random

import pytest

from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.runtime import encode_rng
from cultivation_life.system.economy.ledger import transfer_value
from test_other_systems_audit_fixes import api, snapshot
from test_war_scoring_and_depots import family_game
from test_war_settlement_regressions import setup_war


@pytest.fixture(autouse=True)
def no_vote(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


def family_war(engine):
    game = family_game(engine)
    engine.family_action(game.id, 'diplomacy', {'target_id': 'wanmo', 'status': 'war'})
    game = engine._load(game.id)
    return game, game.wars[0]


def ambush(engine, game, war, target):
    game.player.location_id = war['location_id']
    for seed in range(500):
        game.map_war_last_encounter_unit = game.diplomacy_unit - 2
        if engine._maybe_map_war_encounter(game, random.Random(seed)):
            if game.pending_event['runtime']['npc_id'] == target:
                return game.pending_event['runtime']
            game.pending_event = None
    pytest.fail('未生成对应战区遭遇')


@pytest.mark.parametrize('enemy', ['family_heir', 'wm_sha'])
def test_pending_ambush_excludes_enemy_companion(api, enemy):
    e, post = api
    g = family_game(e)
    g.player.inventory[:] = [i for i in g.player.inventory if i.id != 'spirit_stone']
    e._war_relation(g, 'sect', g.family.id, 'wanmo').update(status='alliance', affinity=100.)
    e.store.save(g)
    e.family_action(g.id, 'send_sect', {'npc_id': 'family_heir', 'sect_id': 'wanmo'})
    e.family_action(g.id, 'invite', {'npc_id': 'family_heir'})
    g = e._load(g.id)
    e._set_diplomatic_relation(g, e._war_relation(g, 'sect', 'tianjian', 'wanmo'),
                               'war', 'tianjian', 'wanmo', 'sect', -75, initiated_by_player=True)
    w = g.wars[0]
    runtime = ambush(e, g, w, enemy)
    assert 'family_heir' in runtime['exclude_allied_ids']
    g.pending_event.pop('vanguard_id')
    runtime.pop('exclude_allied_ids')  # Already pending before the filter was added.
    e.store.save(g)
    e.get_game(g.id)
    post(g.id, 'choice', event_id='EVT_ENCOUNTER_AMBUSH_001', choice_id='fight')
    saved = e.store.load(g.id)
    assert not saved.pending_event
    assert {row['id'] for row in saved.last_combat_report['player_roster']} == {'player'}
    assert enemy in {row['id'] for row in saved.last_combat_report['enemy_roster']}


def test_clan_defense_records_wartime_casualty_without_hostility(api):
    e, post = api
    g, w = family_war(e)
    g.rng_state = encode_rng(random.Random(3))
    ambush(e, g, w, 'wm_gu')
    e.store.save(g)
    post(g.id, 'choice', event_id='EVT_ENCOUNTER_AMBUSH_001', choice_id='fight',
         vanguard_id=g.pending_event['vanguard_id'])
    saved = e.store.load(g.id)
    assert saved.player.hostility.get('sect:wanmo', 0) == g.player.hostility.get('sect:wanmo', 0)
    assert e._find_npc(saved, 'wm_gu').death_reason == '势力征伐中阵亡'
    roster = e.get_game(g.id)['war_system']['wars'][0]['roster']['defender']
    assert next(row for row in roster if row['id'] == 'wm_gu')['war_death'] == 'battle'


@pytest.mark.parametrize('score,term', [(-100., 'annex'), (-52., 'dissolve')])
def test_fallen_descendant_cannot_return_after_defeat(api, score, term):
    e, post = api
    g, w = family_war(e)
    w.update(battles=2, war_score=score, preliminary_resolved=True)
    for npc in e._available_warriors(g, w, 'defender'):
        npc.combat_factor = 1e6
    g.rng_state = encode_rng(random.Random(1))
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='round', expected_battles=2)
    saved = e.store.load(g.id)
    child, = saved.player.offspring
    assert not child['alive'] and child['death_reason'] == '势力征伐中阵亡'
    offer = e.get_game(g.id)['war_system']['wars'][0]['peace_offer']['demands'][0]
    assert offer['term'] == term and '本方沈氏' in offer['label'] and '万魔台' in offer['label']
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    saved = e.store.load(g.id)
    assert saved.family.extinct
    saved.player.offspring[0]['alive'] = True  # Stale child snapshot, dead original still present.
    saved.player.party = [{'id': 'family_heir'}]
    e.store.save(saved)
    view = e.get_game(g.id)['family']
    assert not view['can_found'] and not view['offspring'][0]['can_interact']
    assert not view['offspring'][0]['alive'] and not e._combat_party(e._load(g.id))
    saved.player.party.clear()
    e.store.save(saved)
    post(g.id, 'family-action', status=400, action='invite', npc_id='family_heir')
    assert not e.store.load(g.id).player.party


def test_clan_war_names_survive_refounding(api):
    e, post = api
    g, w = family_war(e)
    w.update(battles=2, war_score=-100., preliminary_resolved=True)
    for npc in e._available_warriors(g, w, 'defender'):
        npc.combat_factor = 1e6
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    post(g.id, 'create-family', name='江氏')
    view = e.get_game(g.id)['war_system']['wars'][0]
    assert view['attacker_name'] == view['coalitions']['attacker'][0]['name'] == '沈氏'
    assert view['roster']['attacker'][0]['owner_name'] == '沈氏'


def test_extinct_party_white_peace_only(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=100., preliminary_resolved=True)
    for npc in e._sect_members(g, g.sects['wanmo']):
        npc.alive = False
    assert e._check_sect_extinction(g, g.sects['wanmo'])
    transfer_value(g, 'background:human', 'organization:sect:wanmo', 20000, '存款')
    e.store.save(g)
    assert e.get_game(g.id)['war_system']['wars'][0]['white_peace_only']
    before = snapshot(e, g.id)
    for term in ['vassal', 'stones', 'annex', 'alliance']:
        for concede in (True, False):
            result = post(g.id, 'war-peace', status=400, war_id=w['id'], term=term, concede=concede)
            assert '灭亡' in result['error']
            assert e.store._path(g.id).read_bytes() == before
    for side in ('attacker', 'defender'):
        assert [d['term'] for d in e._generate_ai_peace_offer(g, w, side)['demands']] == ['white_peace']
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')
    assert e.store.load(g.id).wars[0]['status'] == 'ended'


@pytest.mark.parametrize('score,primary', [(48., 'execute'), (85., 'vassal')])
def test_final_execution_never_combines_with_diplomatic_ties(api, score, primary):
    e, _ = api
    g, w = setup_war(e)
    w['war_score'] = score
    for npc in e._sect_members(g, g.sects['wanmo']):
        npc.alive = npc.id == 'wm_gu'
        npc.combat_factor = 1e6
    offer = e._generate_ai_peace_offer(g, w, 'attacker')
    terms = [d['term'] for d in offer['demands']]
    assert terms[0] == primary
    assert 'execute' not in terms or not {'alliance', 'vassal'}.intersection(terms)


def test_last_execution_closes_sect_before_next_treaty(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=100., preliminary_resolved=True)
    for npc in e._sect_members(g, g.sects['wanmo']):
        npc.alive = npc.id == 'wm_gu'
    e.store.save(g)
    post(g.id, 'war-peace', war_id=w['id'], term='execute', target_id='wm_gu')
    saved = e.store.load(g.id)
    assert saved.sects['wanmo'].extinct
    assert sum(row.event_id == 'SYS_SECT_EXTINCT' for row in saved.history) == 1
    second = e._start_war(saved, 'sect', 'tianjian', 'puti', initiated_by_player=True)
    second.update(battles=2, war_score=100., preliminary_resolved=True)
    e.store.save(saved)
    assert 'wanmo' not in {row['id'] for row in e.get_game(g.id)['war_system']['wars'][0]['third_parties']}
    post(g.id, 'war-peace', status=400, war_id=second['id'], term='change_relation',
         third_party_id='wanmo', third_status='alliance')
