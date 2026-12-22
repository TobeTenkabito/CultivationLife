"""Ordinary war command eligibility, roster changes and treasury boundaries."""
from collections import Counter
import random
from unittest.mock import patch

import pytest

from test_war_settlement_regressions import api, setup_war
from cultivation_life.content_registry import WORLD_SYSTEMS
from cultivation_life.system.economy import depot
from cultivation_life.system.economy.ledger import balance, transfer_value
from cultivation_life.system.war import logistics
from cultivation_life.world_state import race_pair


@pytest.fixture(autouse=True)
def no_council(monkeypatch):
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', False)


def test_defeat_offer_locks_out_both_old_forms(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=-40.)
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], action='retreat')
    before = e.store._path(g.id).read_bytes()
    for term, concede in [('white_peace', False), ('alliance', True)]:
        post(g.id, 'war-peace', status=400, war_id=w['id'], term=term, concede=concede)
        assert e.store._path(g.id).read_bytes() == before
    post(g.id, 'war-action', war_id=w['id'], action='accept_ai_peace')
    assert e.store.load(g.id).wars[0]['winner'] == 'defender'


def test_ai_defeat_does_not_confiscate_personal_gear(api):
    e, _ = api
    g, w = setup_war(e, False)
    w['war_score'] = -25.
    w['morale']['attacker'] = 0.
    assert not e._player_has_war_voice(g, w)
    payer = depot.treasury(g, g.sects['tianjian'])
    transfer_value(g, 'background:human', payer, 1000000, '验收赔付预算')
    before = Counter(depot.ensure(g, g.sects['wanmo'])['stock'])
    inventory = [(i.id, i.quantity) for i in g.player.inventory]
    e._advance_diplomacy_unit(g, random.Random(9))
    e.store.save(g)
    saved = e.store.load(g.id)
    assert [(i.id, i.quantity) for i in saved.player.inventory] == inventory
    assert saved.wars[0]['peace_terms'][0]['term'] == 'supplies'
    assert '无条件和平' not in saved.wars[0]['logs'][-1]['text']
    received = Counter(depot.ensure(saved, saved.sects['wanmo'])['stock']) - before
    assert 0 < sum(received.values()) <= 3


def test_vanguard_stops_at_supply_collapse_and_releases_event(api):
    e, post = api
    g, w = setup_war(e)
    for side in ('attacker', 'defender'):
        w['morale'][side] = 1.
        w['logistics']['sides'][side]['items'].clear()
        for key in [logistics.wallet(w, side), depot.treasury(g, g.sects[w[side + '_id']])]:
            transfer_value(g, key, 'background:human', balance(g, key), '断供')
    e.store.save(g)
    event = post(g.id, 'war-action', war_id=w['id'], action='conquest')['pending_event']
    with patch.object(e, '_combat', wraps=e._combat) as combat:
        post(g.id, 'choice', choice_id='fight', event_id='EVT_WAR_VANGUARD_001',
             vanguard_id=event['vanguard_id'])
    saved = e.store.load(g.id)
    assert not saved.pending_event and not combat.called
    assert saved.wars[0]['status'] == 'peace_ready' and saved.wars[0]['winner'] is None
    post(g.id, 'war-peace', war_id=w['id'], term='white_peace')


def test_no_field_armies_cannot_collect_tribute(api):
    e, post = api
    g, w = setup_war(e)
    for side in ('attacker', 'defender'):
        w['escaped'][side] = list(w['roster'][side])
    e.store.save(g)
    post(g.id, 'war-action', war_id=w['id'], expected_battles=w['battles'], action='round')
    result = e.store.load(g.id).wars[0]
    assert result['status'] == 'peace_ready' and not result['winner'] and not result['war_score']
    assert result['battles'] == 0 and result['logistics']['round'] == 0
    post(g.id, 'war-peace', status=400, war_id=w['id'], term='stones')


def test_defensive_guest_only_encounters_opposition(api, monkeypatch):
    e, _ = api
    monkeypatch.setitem(WORLD_SYSTEMS['intrigue_dlc'], 'enabled', True)
    g, w = setup_war(e)
    g.player.faction_id = None
    e._ensure_intrigue_faction(g, 'sect', 'wanmo')['guests'].append(
        dict(npc_id='player', name=g.player.name, defense_required=True, offense_opt_in=False))
    assert e._player_war_side(g, w) == 'defender'
    g.player.location_id = w['location_id']
    g.map_war_last_encounter_unit = g.diplomacy_unit - 2
    assert e._maybe_map_war_encounter(g, random.Random(4))
    assert g.pending_event['runtime']['npc_id'] in w['roster']['attacker']


def test_only_current_local_third_parties_and_nonwar_terms(api):
    e, post = api
    g, w = setup_war(e)
    w.update(battles=2, war_score=25.)
    e.store.save(g)
    before = e.store._path(g.id).read_bytes()
    for third, status in [('taixuan', 'alliance'), ('wanmo', 'truce'), ('puti', 'war'), ('puti', 'invalid')]:
        post(g.id, 'war-peace', status=400, war_id=w['id'], term='change_relation',
             third_party_id=third, third_status=status)
        assert e.store._path(g.id).read_bytes() == before
    post(g.id, 'war-peace', war_id=w['id'], term='change_relation', third_party_id='puti', third_status='alliance')
    assert e.store.load(g.id).sect_relations[race_pair('wanmo', 'puti')]['status'] == 'alliance'


def test_live_campaign_not_truncated_by_ended_reports(api):
    e, _ = api
    g, w = setup_war(e)
    for _ in range(21):
        new = e._start_war(g, 'sect', 'puti', 'remote_human_1', prepare_supplies=False)
        e._conclude_war(g, new, 'white_peace', 'attacker', automatic=True)
        g.diplomacy_unit += 5
    e.store.save(g)
    visible = e.get_game(g.id)['war_system']['wars']
    assert visible[0]['id'] == w['id'] and len(visible) == 21


def test_reinforcement_cost_and_opposing_diplomacy(api):
    e, post = api
    g, w = setup_war(e)
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='alliance', affinity=100.)
    key = logistics.wallet(w, 'attacker')
    transfer_value(g, 'background:human', key, 1000000, '验收军费')
    e.store.save(g)
    shown = post(g.id, 'war-action', war_id=w['id'], action='call_allies', ally_id='puti')
    offer = next(a for a in shown['war_system']['wars'][0]['supply_actions'] if a['action'] == 'scout')
    saved = e.store.load(g.id)
    assert saved.sect_relations[race_pair('puti', 'wanmo')]['status'] == 'war'
    before = balance(saved, key)
    post(g.id, 'war-action', war_id=w['id'], action='scout')
    assert f"灵石 {before - balance(e.store.load(g.id), key)}；" in offer['description']
    # Earlier campaigns may have a neutral pair entry despite active opposition.
    g, w = setup_war(e)
    e._add_war_participant(g, w, 'defender', 'puti', 'wanmo')
    e._war_relation(g, 'sect', 'tianjian', 'puti').update(status='neutral')
    e.store.save(g)
    with pytest.raises(ValueError, match='和谈'):
        e.propose_sect_diplomacy(g.id, 'puti', 'alliance')
