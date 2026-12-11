"""Measure real NPC creation, strength queries, save/load and interactive commands."""
import argparse
import json
import math
from pathlib import Path
import random
import statistics
import sys
import tempfile
from contextlib import ExitStack
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cultivation_life.engine import GameEngine
from cultivation_life.content_registry import ACTIONS
from cultivation_life.system.npc_possessions import finalize_recruit


def measure(samples, fn):
    times = []
    for index in range(samples):
        start = perf_counter()
        fn(index)
        times.append(1000 * (perf_counter() - start))
    return dict(samples=samples, median_ms=round(statistics.median(times), 4),
                p95_ms=round(sorted(times)[math.ceil(samples * .95) - 1], 4),
                total_ms=round(sum(times), 2))


def turn_phases(engine, game):
    """Wall time on the real command. Charge nested store calls only to storage."""
    rows = []
    for _ in range(3):
        times = {}
        stack = []
        def timed(fn, label):
            def call(*args, **kwargs):
                frame = [label, perf_counter(), 0.]
                stack.append(frame)
                try:
                    return fn(*args, **kwargs)
                finally:
                    elapsed = (perf_counter() - frame[1]) * 1000
                    stack.pop()
                    if stack:
                        stack[-1][2] += elapsed
                    times[label] = times.get(label, 0.) + elapsed - frame[2]
            return call
        with ExitStack() as hooks:
            for owner, method, label in ((engine.store, 'load', 'read'), (engine, '_load', 'preparation'),
                                        (engine, '_advance_world_year', 'world_year'), (engine, 'present', 'response')):
                hooks.enter_context(patch.object(owner, method, timed(getattr(owner, method), label)))
            # The historical benchmark resets to its initial game before every command.
            timed(engine.store.save, 'fixture_save')(game)
            original_save = engine.store.save
            # Preparation is the only store write nested in the command's _load.
            def record_save(state):
                label = 'preparation_save' if stack[-1][0] == 'preparation' else 'command_save'
                return timed(original_save, label)(state)
            hooks.enter_context(patch.object(engine.store, 'save', record_save))
            timed(engine.advance, 'other_command')(game.id, 'cultivate')
        rows.append({key: round(value, 2) for key, value in times.items()})
    return rows


def run(report, size, resident=0, *, profile_turn=False):
    rng = random.Random(18017)
    with tempfile.TemporaryDirectory() as temp:
        engine = GameEngine(ROOT, Path(temp) / "saves")
        identity = engine.create_game("青棠", "supreme_water", "dao", 18017, preset_id="core")["id"]
        game = engine.store.load(identity)
        game.pending_event = None
        game.settings["silent_events"] = True
        sect = next(s for s in game.sects.values() if s.world == "human" and s.kind == "sect")
        original = len(sect.npcs)
        people = []
        def recruit(index):
            person = engine._recruit_sect_npc(sect, 20 + index, rng)
            if person is not None:
                finalize_recruit(game, person)
                people.append(person)
                sect.npcs.pop()

        def encounter(index):
            target = engine._generate_cultivator_target(game.player, "同道", ACTIONS["spar"]["combat"], rng, game=game)
            engine._cache_encounter_target(game, target, rng, personal=True)

        results = {"recruit": measure(size, recruit), "encounter": measure(size // 4, encounter)}
        assert len(sect.npcs) == original and len(people) == size
        filters = engine._normalize_intrigue_recruitment_filters(game, {})
        def candidates(index):
            offered = engine._generate_intrigue_recruitment_session(game, sect.id, filters, rng)
            assert all(row["npc"].get("loadout_version") for row in offered["candidates"])
        results["candidate_session"] = measure(size // 4, candidates)
        keys = [p.combat_artifact_id for p in people if p.combat_artifact_id]
        assert len(set(keys)) == len(keys) and len({p.id for p in people}) == size
        assert len(game.encounter_npc_cache) <= 36
        results["power"] = measure(size * 8, lambda i: engine._npc_power(people[i % len(people)]))
        sect.npcs.extend(people[:24])
        results["save"] = measure(12, lambda _: engine.store.save(game))
        results["load"] = measure(12, lambda _: engine.store.load(identity))
        results["get_game"] = measure(12, lambda _: engine.get_game(identity))
        def advance(index):
            engine.store.save(game)
            engine.advance(identity, "cultivate")
        results["save_and_advance"] = measure(12, advance)
        def spar(index):
            engine.store.save(game)
            shown = engine.advance(identity, "spar")
            pending = shown.get("pending_event") or {}
            if pending.get("id") == "EVT_TEAM_SPAR_PREVIEW_001":
                shown = engine.choose(identity, "spar", event_id=pending["id"])
            assert shown.get("last_combat_report")
        results["save_and_spar"] = measure(12, spar)
        engine.store.save(game)
        results.update(recruits=len(people), cache_size=len(game.encounter_npc_cache),
                       save_bytes=engine.store._path(identity).stat().st_size)
        if resident:
            from cultivation_life.rules import max_hp, max_mp
            arena = engine.store.load(identity)
            def fight(index):
                arena.player.hp, arena.player.mp = max_hp(arena.player), max_mp(arena.player)
                target = engine._generate_cultivator_target(arena.player, "同道", ACTIONS["spar"]["combat"], rng, game=arena)
                engine._cache_encounter_target(arena, target, rng, personal=True)
                target.update(action="spar", non_story_combat=True)
                engine._combat(arena, target, False, rng)
                assert {row["id"] for row in arena.last_combat_report["enemy_roster"]} == {m["npc_id"] for m in target["members"]}
            results["stress_battle"] = measure(128, fight)
            assert len(arena.encounter_npc_cache) <= 36
            # Synthetic resident population for disk and decoding pressure only.
            sect.npcs = sect.npcs[:original] + people[:resident]
            ratings = {p.id: engine._npc_power(p) for p in people[:resident]}
            results["resident_save"] = measure(5, lambda _: engine.store.save(game))
            results["resident_load"] = measure(5, lambda _: engine.store.load(identity))
            restored = engine.store.load(identity).sects[sect.id]
            assert {p.id: engine._npc_power(p) for p in restored.npcs if p.id in ratings} == ratings
            results.update(resident=resident, resident_save_bytes=engine.store._path(identity).stat().st_size)
            results["resident_get_game"] = measure(3, lambda _: engine.get_game(identity))
            results["resident_save_and_advance"] = measure(3, advance)
            if profile_turn:
                results["resident_turn_phases_ms"] = turn_phases(engine, game)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--size", type=int, default=1024)
    parser.add_argument("--resident", type=int, default=0)
    parser.add_argument("--profile-turn", action="store_true", help="record three resident turns by phase")
    args = parser.parse_args()
    if not 0 <= args.resident <= args.size:
        parser.error("--resident must be between 0 and --size")
    if args.size < 4:
        parser.error("--size must be at least 4")
    if args.profile_turn and not args.resident:
        parser.error("--profile-turn requires a resident population")
    run(args.report, args.size, args.resident, profile_turn=args.profile_turn)
