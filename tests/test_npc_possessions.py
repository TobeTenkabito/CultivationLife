"""Original people through recruitment, actual encounters, command settlement and reload."""
import copy
import json
import random
from pathlib import Path
from unittest.mock import patch

import pytest

from cultivation_life.content_registry import ACTIONS, FACTION_SYSTEMS, ITEM_CATALOG, source_trait
from cultivation_life.engine import GameEngine
from cultivation_life.generators import npc_possessions as recipes
from cultivation_life.models import SectNpc
from cultivation_life.rules import technique_scale
from cultivation_life.system import npc_techniques
from cultivation_life.system.combat_adapter import persistent_owner
from cultivation_life.system.combat_loadout import project_loadout
from cultivation_life.system.npc_gear import equipped_artifact, manual, transfer_artifact
from cultivation_life.system.npc_possessions import initialize
from cultivation_life.system.npc_strength import power
from cultivation_life.system.npc_trait_view import known_profile


@pytest.fixture
def session(tmp_path):
    engine = GameEngine(Path(__file__).resolve().parents[1], tmp_path)
    game = engine.store.load(engine.create_game("青棠", "supreme_water", "dao", 18017, preset_id="core")["id"])
    game.pending_event = None
    return engine, game


def belongings(person):
    row = person if isinstance(person, dict) else person.to_dict()
    return {k: copy.deepcopy(row.get(k)) for k in ("id", "loadout_version", "combat_artifact_id",
            "treasure_item_id", "main_technique_id", "technique_levels", "duel_technique_ids", "trait_state")}


def test_full_and_compact_rosters_keep_identical_authoritative_state(session):
    engine, game = session
    person = next(n for sect in game.sects.values() for n in sect.npcs if n.combat_artifact_id)
    person.wounds = 2
    person.treasure_looted = True
    person.family_traits["heritage_study"] = {"levels": dict(person.technique_levels)}
    full = game.to_dict()
    path = engine.store._path(game.id)
    path.write_text(json.dumps(full, ensure_ascii=False), encoding="utf-8")
    old = engine.store.load(game.id)
    assert old.to_dict() == full
    engine.store.save(old)
    raw = json.loads(path.read_bytes())
    entry = next(row for sect in raw["sects"].values() for row in sect["npcs"] if row["id"] == person.id)
    assert "death_reason" not in entry and entry["wounds"] == 2 and entry["treasure_looted"]
    recovered = engine.store.load(game.id)
    assert recovered.to_dict() == full
    owner = persistent_owner(recovered, person.id)
    assert engine._npc_power(owner) == engine._npc_power(person)
    assert transfer_artifact(recovered.player, owner) is not None
    after = engine._npc_power(owner)
    engine.store.save(recovered)
    restored = persistent_owner(engine.store.load(game.id), person.id)
    assert restored.combat_artifact_id is None and engine._npc_power(restored) == after


def test_annual_recruitment_preserves_original_people(session):
    engine, game = session
    game.player.age = FACTION_SYSTEMS["recruitment_interval_years"] * 10
    for sect in game.sects.values():
        if sect.world == game.player.world and sect.kind == "sect":
            game.intrigue_state.setdefault("factions", {}).setdefault("sect:" + sect.id, {})["resources"] = 100_000_000
    previous_ids = {n.id for sect in game.sects.values() for n in sect.npcs}
    engine._annual_sect_update(game, random.Random(380))
    recruits = [n for sect in game.sects.values() for n in sect.npcs if n.id not in previous_ids]
    assert recruits and all(n.loadout_version for n in recruits) and any(n.combat_artifact_id for n in recruits)
    expected = {n.id: (belongings(n), engine._npc_power(n)) for n in recruits}
    engine.store.save(game)
    engine.get_game(game.id)
    restored = engine.store.load(game.id)
    for identity, (facts, rating) in expected.items():
        npc = persistent_owner(restored, identity)
        assert belongings(npc) == facts and engine._npc_power(npc) == rating
        assert set(npc.duel_technique_ids) <= npc.technique_levels.keys()
        assert npc.main_technique_level == npc.technique_levels[npc.main_technique_id]


class MeetAgain(random.Random):
    def __init__(self, identity):
        super().__init__(41)
        self.identity = identity

    def random(self):
        return .01

    def choices(self, population, *args, **kwargs):
        if population and isinstance(population[0], tuple) and isinstance(population[0][0], SectNpc):
            return [next(entry for entry in population if entry[0].id == self.identity)]
        return super().choices(population, *args, **kwargs)


def test_reunion_respects_current_stop_party_and_custody(session):
    engine, game = session
    game.world_npcs.clear()
    game.notable_npcs.clear()
    game.sects.clear()
    person = SectNpc("traveller", "归舟", "", 2, 1, 26, 150, world=game.player.world,
                     location_id="elsewhere")
    game.notable_npcs[person.id] = person

    def meet():
        return engine._known_npc_encounter_target(game, ACTIONS["spar"]["combat"], MeetAgain(person.id))

    assert meet() is None
    person.location_id = game.player.location_id
    game.player.party = [{"id": person.id}]
    assert meet() is None
    game.player.party.clear()
    game.intrigue_state.setdefault("npc_prisons", {})[person.id] = {"id": "prison"}
    assert meet() is None
    del game.intrigue_state["npc_prisons"][person.id]
    assert meet()["npc_id"] == person.id


def test_cached_stranger_ages_once_and_cannot_return_after_lifespan(session):
    engine, game = session
    npc = SectNpc("old_traveller", "暮舟", "", 1, 1, 88, 90, world=game.player.world,
                  location_id=game.player.location_id)
    game.encounter_npc_cache.append(dict(id=npc.id, npc=npc.to_dict(), seen_count=1,
                                         last_seen_age=game.player.age, combat_power=100))
    game.player.age += 1
    engine.store.save(game)
    for _ in range(2):
        rows = engine.get_game(game.id)["world_npcs"]
        assert next(n for n in rows if n["id"] == npc.id)["age"] == 89
    game.player.age += 1
    engine.store.save(game)
    shown = engine.get_game(game.id)
    assert not any(r["id"] == npc.id for r in shown["world_npcs"] + shown["governance"]["bounty_candidates"])
    with pytest.raises(ValueError):
        engine.dungeon_action(game.id, "ask_location", dict(actor_id=npc.id, world=npc.world,
                                                             expected_age=game.player.age))
    assert engine._promote_cached_npc(game, npc.id, "重逢") is None
    assert npc.id not in game.notable_npcs


@pytest.mark.parametrize("cached", [False, True])
def test_loot_uses_only_current_unclaimed_items(session, cached):
    from cultivation_life.engine.engine_combat_runtime import _settle_combat_kill
    engine, game = session
    npc = SectNpc("looted", "南浦", "", 2, 1, 35, 150, treasure_item_id="soul_lamp",
                  treasure_looted=True, combat_artifact_id="green_bamboo_sword")
    if cached:
        game.encounter_npc_cache.append(dict(id=npc.id, npc=npc.to_dict()))
    else:
        game.notable_npcs[npc.id] = npc
    before = {i.id: i.quantity for i in game.player.inventory}
    victim = dict(npc_id=npc.id, name=npc.name, realm_index=npc.realm_index, treasure_item_id="soul_lamp")
    with patch.object(engine, "_record_player_combat"):
        result, report = _settle_combat_kill(engine._dependencies.combat_runtime, game,
                                             {"kill_karma": False}, None, victim, random.Random(4), "")
    assert result == "killed"
    assert ITEM_CATALOG["green_bamboo_sword"].name in report
    assert ITEM_CATALOG["soul_lamp"].name not in report
    after = {i.id: i.quantity for i in game.player.inventory}
    assert after.get("soul_lamp", 0) == before.get("soul_lamp", 0)
    assert after["green_bamboo_sword"] == before.get("green_bamboo_sword", 0) + 1


@pytest.mark.parametrize("residents", [0, 4096])
def test_encounter_reunion_and_master_transfer(session, residents):
    engine, game = session
    if residents:
        from cultivation_life.system.npc_possessions import finalize_recruit
        sect = next(s for s in game.sects.values() if s.world == "human" and s.kind == "sect")
        people = []
        recruit_rng = random.Random(18017)
        for i in range(residents):
            recruit = engine._recruit_sect_npc(sect, 20 + i, recruit_rng)
            finalize_recruit(game, recruit)
            people.append(sect.npcs.pop())
        sect.npcs.extend(people)
    rng = random.Random(313)
    for _ in range(32):
        pending = engine._instantiate_event(engine.events_by_id["EVT_COMBAT_ROBBER_001"], game, rng)
        cached = next((row for row in game.encounter_npc_cache if
                       row["id"] == pending["runtime"]["npc_id"] and row["npc"].get("combat_artifact_id")), None)
        if cached:
            break
    assert cached and pending["runtime"]["personal_encounter"]
    identity, initial_age = cached["id"], cached["npc"]["age"]
    facts = belongings(cached["npc"])
    original = SectNpc.from_dict(cached["npc"])
    assert pending["runtime"]["primary_power"] == engine._npc_power(original)
    game.player.age += 3
    engine.store.save(game)
    game = engine.store.load(game.id)
    second = engine._known_npc_encounter_target(game, ACTIONS["spar"]["combat"], MeetAgain(identity))
    person = game.notable_npcs[identity]
    assert second["npc_id"] == identity and person.age == initial_age + 3
    assert belongings(person) == facts and all(row["id"] != identity for row in game.encounter_npc_cache)
    assert second["primary_power"] == engine._npc_power(original)
    before = engine._npc_power(person)
    item = equipped_artifact(person)
    # A prior valuable gift leaves the worn weapon as the master's available gift.
    person.treasure_item_id = None
    person.treasure_looted = True
    person.location_id = game.player.location_id
    game.player.master = game.link_relationship({"id": identity})
    engine.store.save(game)
    engine.request_from_master(game.id, "item")
    with pytest.raises(ValueError):
        engine.request_from_master(game.id, "item")
    game = engine.store.load(game.id)
    person = game.notable_npcs[identity]
    bag = [i for i in game.player.inventory if i.id == item.id]
    assert len(bag) == 1 and bag[0].to_dict() == item.to_dict()
    assert person.combat_artifact_id is None and person.technique_levels == facts["technique_levels"]
    assert engine._npc_power(person) == pytest.approx(before - item.combat_bonus)
    assert engine._npc_power(person) == power(person)
    assert engine._relationship_combat_power(game.player.master) == round(power(person), 1)
    assert "artifact" not in project_loadout(game, person).attributes["attacks"]
    assert transfer_artifact(game.player, person) is None
    initialize(person, random.Random(4))
    assert person.combat_artifact_id is None
    # Reuse the already quoted group. Its actual battle must see the transfer.
    engine._combat(game, second, False, random.Random(86))
    row = next(r for r in game.last_combat_report["enemy_roster"] if r["id"] == identity)
    assert row["power"] == round(before - item.combat_bonus, 1)


def test_group_preview_reload_submit_and_duplicate_loot(session):
    engine, game = session
    settings = ACTIONS["spar"]["combat"]
    for seed in range(100):
        target = engine._generate_cultivator_target(game.player, "行客", settings, random.Random(seed), game=game)
        if len(target["members"]) > 1:
            break
    assert len(target["members"]) > 1
    with patch.object(engine, "_known_npc_encounter_target", return_value=None), patch.object(
            engine, "_generate_cultivator_target", return_value=target):
        engine._personal_combat_step(game, "spar", random.Random(12))
    expected = {m["npc_id"]: round(m["power"], 1) for m in target["members"]}
    assert len(expected) == len(target["members"])
    engine.store.save(game)
    engine.choose(game.id, "spar", event_id="EVT_TEAM_SPAR_PREVIEW_001")
    game = engine.store.load(game.id)
    assert {r["id"]:r["power"] for r in game.last_combat_report["enemy_roster"]} == expected
    for member in target["members"]:
        owner = persistent_owner(game, member["npc_id"])
        item = equipped_artifact(owner)
        if item:
            engine._apply_cultivator_kill(game, member, random.Random(1))
            engine.store.save(game)
            game = engine.store.load(game.id)
            engine._apply_cultivator_kill(game, member, random.Random(1))
            assert sum(i.quantity for i in game.player.inventory if i.id == item.id) == 1
            return
    pytest.fail("测试队伍应至少装备一件法宝")


def test_same_realm_specialty_and_frozen_gear(session):
    engine, game = session
    event = copy.deepcopy(engine.events_by_id["EVT_COMBAT_ROBBER_001"])
    event["combat"]["realm_offsets"] = [[0, 1]]
    signature_books = 0
    for seed in range(24):
        target = engine._instantiate_event(event, game, random.Random(seed))["runtime"]
        owner = persistent_owner(game, target["npc_id"])
        person = SectNpc.from_dict(owner) if isinstance(owner, dict) else owner
        assert person.realm_index == game.player.realm_index == 3
        key = person.main_technique_id
        assert key in person.duel_technique_ids
        assert person.technique_levels[key] == person.main_technique_level >= 5
        assert target["primary_power"] == power(person)
        signature_books += key.startswith(recipes.MANUAL)
    assert 12 <= signature_books < 24

    # Already saved item IDs encode the original centi-units, including low old rolls.
    token = "a" * 32
    old_book = f"NPC1T_{token}_3_0_1200"
    old_item = f"NPC1A_{token}_3_0_600"
    veteran = SectNpc("veteran", "云鹤", "", 3, 1, 100, 300, loadout_version=1,
                      duel_technique_ids=[old_book], main_technique_id=old_book,
                      technique_levels={old_book: 2}, main_technique_level=2, combat_artifact_id=old_item)
    initialize(veteran, random.Random(15))
    assert veteran.technique_levels == {old_book: 2}
    assert manual(old_book).combat_bonus == 12
    assert equipped_artifact(veteran).combat_bonus == 6
    from cultivation_life.rules import assign_technique, learn_technique
    from cultivation_life.system.duel_techniques import select
    taught = manual(old_book)
    learn_technique(game.player, taught)
    saved_book = next(t for t in game.player.known_techniques if t.id == old_book)
    saved_book.opportunity_bonus = saved_book.hp_bonus = saved_book.mp_bonus = 0
    engine.store.save(game)
    game = engine.store.load(game.id)
    restored = next(t for t in game.player.known_techniques if t.id == old_book)
    assert (restored.level, restored.combat_bonus, restored.combat_effect) == (
        taught.level, taught.combat_bonus, taught.combat_effect)
    assign_technique(game.player, restored, "combat")
    select(game.player, old_book)
    assert old_book in game.player.duel_technique_ids


def test_power_counts_eligible_trained_books_once_and_study_crosses_threshold(session):
    engine, game = session
    person = SectNpc("owner", "余禾", "", 4, 2, 50, 500, spirit_root="supreme_water",
                     world="human", location_id=game.player.location_id, loadout_version=1, duel_technique_ids=[])
    rng = random.Random(914)
    while True:
        key = recipes.identity(recipes.MANUAL, rng, 4, "dao", 5000, person.id)
        recipe = source_trait("technique", key)
        if recipe and recipe.threshold > 1:
            break
    book = manual(key)
    initial = engine._npc_power(person)
    npc_techniques.learn(person, book, level=recipe.threshold - 1, slot="main")
    person.duel_technique_ids.append(key)
    assert not person.trait_state.get("owned")
    npc_techniques.learn(person, book, level=recipe.threshold)
    book.level = recipe.threshold
    assert engine._npc_power(person) == pytest.approx(initial + book.combat_bonus * technique_scale(book))
    restored = SectNpc.from_dict(person.to_dict())
    assert restored.trait_state["owned"][recipe.key] == [key]
    source = project_loadout(game, restored)
    assert source.attributes["attacks"]["technique"]["power"] == pytest.approx(book.combat_bonus * technique_scale(book))
    assert len(source.technique_effects) == 1
    assert source.technique_effects[0]["level"] == recipe.threshold
    assert source.technique_effects[0]["effect"]["resource"] == "mana"
    restored.concealed_realm_index = 1
    game.player.divine_sense_rank = 0
    assert all(value is None for value in known_profile(game, restored).values())
    from cultivation_life.cultivation_coordinates import rank_for
    game.player.divine_sense_rank = rank_for(restored.realm_index, restored.layer)
    profile = known_profile(game, restored)
    assert profile["techniques"] == [dict(name=book.name, level=recipe.threshold, main=True)]
    assert profile["traits"][0]["source_names"] == [book.name] and key not in str(profile)
    person.realm_index = 1
    assert not project_loadout(game, person).technique_effects
    empty = copy.deepcopy(person)
    empty.main_technique_id = None
    empty.duel_technique_ids = []
    assert engine._npc_power(person) == engine._npc_power(empty)


def test_reject_damaged_personal_recipes_and_preserve_legacy():
    legacy = SectNpc("old", "路客", "", 1, 1, 20, 100)
    assert "loadout_version" not in SectNpc.from_dict(legacy.to_dict()).to_dict()
    for fields in ({"combat_artifact_id":"NPC1A_bad"}, {"technique_levels":{"NPC1T_bad":1}},
                   {"loadout_version":2}, {"duel_technique_ids":None}):
        with pytest.raises(ValueError):
            SectNpc.from_dict({**legacy.to_dict(), "loadout_version":1, "duel_technique_ids":[], **fields})


def test_damaged_cached_person_fails_load_without_overwriting_save(session):
    import json
    engine, game = session
    npc = SectNpc("visitor", "栖川", "", 2, 1, 26, 250, spirit_root="supreme_water")
    initialize(npc, random.Random(17))
    game.encounter_npc_cache.append(dict(id=npc.id, npc=npc.to_dict(), seen_count=1))
    engine.store.save(game)
    path = engine.store._path(game.id)
    document = json.loads(path.read_text(encoding="utf-8"))
    document["encounter_npc_cache"][0]["npc"]["combat_artifact_id"] = "NPC1A_broken"
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="法宝"):
        engine.store.load(game.id)
    assert path.read_bytes() == before


def test_transferred_engraving_can_be_equipped_by_another_person(session):
    from cultivation_life.models import SectState
    from cultivation_life.system.mentorship import grant_support
    engine, game = session
    rng = random.Random(27)
    people = []
    for i in range(100):
        person = SectNpc(f"kin-{i}", "禾生", "", 2, 2, 40, 200, spirit_root="supreme_water",
                         location_id=game.player.location_id, family_traits={"kin":True})
        initialize(person, rng)
        if person.combat_artifact_id and source_trait("artifact", person.combat_artifact_id):
            people.append(person)
        if len(people) == 2:
            break
    donor, recipient = people
    game.notable_npcs[donor.id] = donor
    game.family = SectState("family-transfer", "余家", "human", [recipient], kind="family",
                            location_id=game.player.location_id, founded_by_player=True)
    original, replaced = equipped_artifact(donor), equipped_artifact(recipient)
    donor_before, recipient_before = engine._npc_power(donor), engine._npc_power(recipient)
    grant_support(game, donor, "item")
    engine.store.save(game)
    engine.family_action(game.id, "gift_equipment", {"npc_id":recipient.id, "item_id":original.id})
    restored = engine.store.load(game.id)
    donor, recipient = restored.notable_npcs[donor.id], restored.family.npcs[0]
    assert equipped_artifact(donor) is None
    assert engine._npc_power(donor) == pytest.approx(donor_before - original.combat_bonus)
    assert engine._npc_power(recipient) == pytest.approx(recipient_before - replaced.combat_bonus + original.combat_bonus)
    attack = project_loadout(restored, recipient).attributes["attacks"]["artifact"]
    assert attack["id"] == original.id and attack["profile"] == original.damage_profile
    assert attack["engraving"] == source_trait("artifact", original.id).key
    assert all(i.id != original.id for i in restored.player.inventory)
    assert sum(i.quantity for i in restored.player.inventory if i.id == replaced.id) == 1
    with pytest.raises(ValueError):
        engine.family_action(game.id, "gift_equipment", {"npc_id":recipient.id, "item_id":original.id})


def test_template_ownership_and_independent_merchant_offices(session):
    from cultivation_life.content_registry import FACTION_NPC_TEMPLATES, WORLD_NPC_TEMPLATES
    from cultivation_life.system.merchant.state import office_leader
    from cultivation_life.system.economy.fleet_network import leader_record
    engine, game = session
    engine._ensure_merchant(game)
    officers = []
    for alliances in game.merchant_state["worlds"].values():
        for alliance in alliances:
            officers.extend([alliance["leader"], *(o["leader"] for o in alliance["offices"])])
    officers.extend([office_leader(game, "human", "new-branch", "行舟", 4),
                     leader_record(game, "new-officer", "叶川", 4)])
    assert officers and all(row.get("loadout_version") == 1 for row in officers)
    keys = [row["combat_artifact_id"] for row in officers if row.get("combat_artifact_id")]
    assert keys and len(keys) == len(set(keys))
    cases = [(game.world_npcs[k], n.to_dict()) for k, n in WORLD_NPC_TEMPLATES.items()]
    for key, rows in FACTION_NPC_TEMPLATES.items():
        roster = {n.id: n for n in game.sects[key].npcs}
        cases.extend((roster[row["id"]], row) for row in rows if row["id"] in roster)
    for npc, source in cases:
        assert npc.loadout_version
        for field in ("combat_artifact_id", "treasure_item_id", "main_technique_id"):
            if source.get(field):
                assert getattr(npc, field) == source[field]
        for book, level in source.get("technique_levels", {}).items():
            assert npc.technique_levels[book] == level
    before = {n.id: belongings(n) for n, _ in cases}
    engine.get_game(game.id)
    restored = engine.store.load(game.id)
    assert all(belongings(persistent_owner(restored, key)) == facts for key, facts in before.items())


def test_mass_recruitment_family_and_founders(session):
    from cultivation_life.models import SectState
    engine, game = session
    sect = next(s for s in game.sects.values() if s.kind == "sect" and s.world == "human")
    family = SectState("family-test", "陆家", "human", [], kind="family")
    game.family = family
    for entity in (sect, family):
        before = len(entity.npcs)
        record = engine._ensure_intrigue_faction(game, entity.kind, entity.id)
        engine._intrigue_apply_resolution(game, record, "mass_recruitment", "", random.Random(41))
        members = entity.npcs[before:]
        assert members and all(n.loadout_version == 1 for n in members)
        assert engine._recruit_sect_npc(entity, game.player.age, random.Random(43)).loadout_version
    initial = set(game.sects)
    for i in range(1000):
        engine._maybe_npc_found_power(game, random.Random(i), [])
        if set(game.sects) != initial:
            break
    new_id, = set(game.sects) - initial
    assert all(n.loadout_version == 1 for n in game.sects[new_id].npcs)


def test_dungeon_existing_and_new_person_after_transfer(session):
    from cultivation_life.system.dungeons import people
    from cultivation_life.system.dungeons.generation import generate
    engine, game = session
    location = engine.maps.location(game.player.world, game.player.location_id)
    site = generate(game, location, 0, 0)
    original_ids = set(game.world_npcs)
    roles = list(site["roles"].values())
    for role in roles:
        people.power(game, role)
    assert set(game.world_npcs) == original_ids
    for role in roles:
        npc = people.materialize(game, site, role)
        assert npc is people.materialize(game, site, role) and npc.loadout_version
        if npc.combat_artifact_id:
            break
    assert npc.combat_artifact_id
    before = people.power(game, role)
    assert before == engine._npc_power(npc)
    item = transfer_artifact(game.player, npc)
    engine.store.save(game)
    restored = engine.store.load(game.id)
    same = people.materialize(restored, site, role)
    assert same is restored.world_npcs[npc.id] and same.combat_artifact_id is None
    assert people.power(restored, role) == pytest.approx(before - item.combat_bonus)
    existing = next(n for sect in restored.sects.values() for n in sect.npcs if n.world == site["world"])
    existing.location_id = site["location_id"]
    invited = dict(role, npc_id=existing.id, existing=True)
    assert people.materialize(restored, site, invited) is existing
    assert people.power(restored, invited) == engine._npc_power(existing)


def test_wanted_original_and_new_pursuers(session):
    engine, game = session
    sect = next(s for s in game.sects.values() if s.kind == "sect" and s.world == "human")
    for kind, key in [("sect", sect.id), ("alliance", "human:missing")]:
        rng = random.Random(41)
        target = engine._wanted_target(game, kind, key, 110, rng)
        original = target.get("npc_id")
        engine._cache_encounter_target(game, target, rng, personal=True)
        assert target["personal_encounter"]
        if kind == "sect":
            assert original and any(n.id == original for n in sect.npcs)
            assert all(row["id"] != original for row in game.encounter_npc_cache)
        for member in target["members"]:
            owner = persistent_owner(game, member["npc_id"])
            npc = SectNpc.from_dict(owner) if isinstance(owner, dict) else owner
            assert npc.loadout_version and member["power"] == engine._npc_power(npc)


def test_custom_founding_events_space_and_temporary_populations(session):
    from cultivation_life.engine.events.effects import _link_encounter_person
    from cultivation_life.engine.orchestration.custom_start import birth_families
    from cultivation_life.spatial_people import people as residents
    from cultivation_life.system import spatial, tutorial_mentorship as tutorial
    from cultivation_life.system.npc_social import instantiate_social
    from cultivation_life.system.ghost_system import _generate_parade_souls
    engine, _ = session
    key = engine.create_game("试行", "supreme_water", "dao", 19,
                             custom_start=dict(world="human", realm_index=1, sect="new", family="new"))["id"]
    game = engine.store.load(key)
    for org in [game.family, game.sects[game.player.faction_id],
                *(s for k, s in game.sects.items() if k in birth_families())]:
        assert org.npcs and all(n.loadout_version == 1 for n in org.npcs)
    rng = random.Random(310)
    for role in ("companion", "master", "disciple"):
        record = engine._generated_relationship(game.player, role, rng)
        linked = _link_encounter_person(game, record)
        owner = game.relationship_npcs[linked["id"]]
        assert owner.loadout_version
        if record.get("main_technique_id"):
            assert owner.main_technique_id == record["main_technique_id"]
        assert _link_encounter_person(game, record).person is owner
    game.player.tutorial_state.update(enabled=True, step=tutorial.MENTOR_STEP)
    tutorial.mentor_action(engine, game, "offer_mentor")
    mentor = game.notable_npcs[game.player.tutorial_state["mentor_id"]]
    assert mentor.loadout_version
    tutorial.mentor_action(engine, game, "offer_mentor")
    assert game.notable_npcs[mentor.id] is mentor
    for npc in game.world_npcs.values():
        instantiate_social(game, npc)
        partner = game.notable_npcs.get("partner_" + npc.id)
        if partner:
            assert partner.loadout_version
            instantiate_social(game, npc)
            assert game.notable_npcs[partner.id] is partner
            break
    else:
        pytest.fail("样本应包含一名新结识的配偶")
    lost = spatial.create_instance(game, rng, "lost")
    people = residents(game, lost)
    assert len(people) == 9 and all(n.loadout_version for n in people)
    before = set(game.relationship_npcs)
    souls = _generate_parade_souls(game, rng)
    assert souls and all(s.get("soul_trait") and not s.get("loadout_version") for s in souls)
    assert set(game.relationship_npcs) == before
    engine.store.save(game)
    assert [belongings(n) for n in residents(engine.store.load(key), lost)] == [belongings(n) for n in people]


def test_child_first_cultivation_and_border_ambush(session):
    from cultivation_life.content_registry import WORLD_SYSTEMS, RACE_DEFINITIONS
    from cultivation_life.race_diplomacy import relations_for
    from cultivation_life.world_state import race_pair
    engine, game = session
    child = dict(id="born", name="小禾", world="human", age=WORLD_SYSTEMS["family"]["cultivation_start_age"]-2,
                 lifespan=90, spirit_root="supreme_water", realm_index=0, layer=1, cultivation_started=False)
    game.player.offspring.append(child)
    for year in range(2):
        game.player.age += 1
        engine._annual_offspring_and_family_update(game, random.Random(33+year))
        assert bool(child.get("loadout_version")) == bool(year)
    gear = belongings(child)
    game.player.age += 1
    engine._annual_offspring_and_family_update(game, random.Random(35))
    assert belongings(child) == gear
    class BorderRoll(random.Random):
        first = True
        def random(self):
            if self.first:
                self.first = False
                return 0.
            return super().random()
    key = engine.create_game("巡境", "supreme_water", "dao", 34,
                             custom_start=dict(world="spirit", realm_index=6))["id"]
    game = engine.store.load(key)
    own = engine._player_allegiance_race(game.player)
    enemy = next(k for k,v in RACE_DEFINITIONS.items() if k != own and "spirit" in v["worlds"])
    relations_for(game)[race_pair(own, enemy)] = {"status":"war"}
    assert engine._maybe_race_war_ambush(game, BorderRoll(1))
    target = game.pending_event["runtime"]
    for m in target["members"]:
        owner = persistent_owner(game, m["npc_id"])
        npc = SectNpc.from_dict(owner) if isinstance(owner, dict) else owner
        assert npc.loadout_version and m["power"] == engine._npc_power(npc)


def test_child_joining_family_keeps_original_person_and_sect(session):
    from cultivation_life.models import SectState
    from cultivation_life.system.family_system import register_descendant
    engine, game = session
    sect = next(s for s in game.sects.values() if s.kind == "sect" and s.world == "human")
    heir = sect.npcs[0]
    family = SectState("heir-house", "陆家", "human", [], kind="family", location_id=game.player.location_id)
    game.family = family
    stale = heir.to_dict()
    stale["combat_artifact_id"] = None
    original = belongings(heir)
    assert register_descendant(game, family, stale) is heir
    assert register_descendant(game, family, stale) is heir
    assert family.npcs == [heir] and heir not in sect.npcs and heir in engine._sect_members(game, sect)
    assert belongings(heir) == original
    engine.store.save(game)
    restored = engine.store.load(game.id)
    assert belongings(persistent_owner(restored, heir.id)) == original


def test_doctrine_peer_keeps_actual_teachable_manual(session):
    engine, _ = session
    identity = engine.create_game("访道", "supreme_water", "dao", 90,
                                  custom_start=dict(world="celestial", realm_index=9))["id"]
    game = engine.store.load(identity)
    from cultivation_life.system.doctrine import daomen
    from cultivation_life.system.doctrine_system import config
    from cultivation_life.content_registry import WORLD_SYSTEMS
    doctrine, definition = next(iter(game.doctrine_state["definitions"].items()))
    elder = daomen.discover(game, doctrine, definition, WORLD_SYSTEMS["transcendent_combat"], config()["words"])
    assert elder.loadout_version and elder.transcendence["doctrine"]["manuals"] == [definition["manuals"][0]["id"]]
    engine.store.save(game)
    saved = engine.store.load(identity)
    assert daomen.mentor(saved, doctrine, elder.id) is saved.notable_npcs[elder.id]
    assert belongings(saved.notable_npcs[elder.id]) == belongings(elder)
    saved.notable_npcs[elder.id].roster_state = "held"
    assert not daomen.public_peers(saved, doctrine)[0]["available"]
    with pytest.raises(ValueError):
        daomen.mentor(saved, doctrine, elder.id)


def test_guixu_fixed_fighter_reads_transferred_gear_and_anonymous_keeps_cycle_power(session):
    engine, game = session
    npc = next(n for sect in game.sects.values() for n in sect.npcs if n.world == "human" and n.combat_artifact_id)
    fixed = dict(actor_id="fixed:" + npc.id, npc_id=npc.id, name=npc.name, power=1,
                 realm_index=npc.realm_index, layer=npc.layer, layer_id="outer", team_id="A", status="active")
    anon = dict(fixed, actor_id="anon:1", npc_id=None, power=123.5)
    cycle = {"roster": [fixed, anon]}
    def fight():
        with patch.object(engine, "_combat", return_value=("victory_escape", "")) as combat, patch.object(engine, "_consume_guixu_days"):
            engine._guixu_fight(game, {"world": "human"}, cycle, {}, fixed, random.Random(1))
        return combat.call_args.args[1]
    before = fight()
    assert before["primary_power"] == engine._npc_power(npc)
    artifact = transfer_artifact(game.player, npc)
    engine.store.save(game)
    game = engine.store.load(game.id)
    after = fight()
    assert after["primary_power"] == pytest.approx(before["primary_power"] - artifact.combat_bonus)
    assert after["members"][1]["power"] == anon["power"] == 123.5
    assert after["target_power"] == after["primary_power"] + anon["power"]
    from cultivation_life.system.guixu.presentation import public_actor
    visible = public_actor(engine, game, fixed, "human")
    seen = engine._npc_cultivation_perception(game, persistent_owner(game, npc.id), True)
    assert visible["power"] == (None if seen["display_power"] is None else round(seen["display_power"], 1))
    assert public_actor(engine, game, anon, "human")["power"] == 123.5
