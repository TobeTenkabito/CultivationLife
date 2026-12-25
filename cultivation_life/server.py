from __future__ import annotations
from .engine.orchestration.custom_start import catalog as custom_start_catalog

import argparse
import json
import math
import mimetypes
import os
import sys
import uuid
from inspect import signature
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from functools import wraps
from contextlib import nullcontext
from urllib.parse import parse_qs, unquote, urlparse

from .content_registry import (
    FACTION_DEFINITIONS,
    EXTENSION_REPORT,
    PATH_NAMES,
    RACE_DEFINITIONS,
    REALMS,
    ROOT_DEFINITIONS,
    ROOT_NAMES,
    TECHNIQUE_ELEMENT_NAMES,
    WORLD_SYSTEMS,
)
from .content_identifiers import normalize_content_references
from .engine import GameEngine
from .engine.transactions import request_scope, independent_query_allowed
from .engine.query_policy import committed_save_summaries
from .errors import AccessDeniedError, NotFoundError
from .error_reporting import report_internal_error
from .system.extension_system import write_extension_preference
from .rules import QI_SOURCE_NAMES, expected_combat_power
from .runtime import persistence_root
from .runtime_config import load_runtime_config
from .version import BASE_GAME_VERSION, base_game_metadata
from .ui_preferences import load_ui_preferences, write_ui_preferences
from .save_transfer import export_snapshot, preview_snapshot, import_snapshot
from .visual_assets import public_catalog, extension_asset


SOURCE_ROOT = Path(__file__).resolve().parent.parent
APP_ROOT = Path(os.environ["CULTIVATION_APP_ROOT"]) if os.environ.get("CULTIVATION_APP_ROOT") else (
    Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else SOURCE_ROOT
)
PERSISTENCE_ROOT = persistence_root(APP_ROOT)
BUNDLED_ROOT = Path(getattr(sys, "_MEIPASS", SOURCE_ROOT))
ENGINE_ROOT = APP_ROOT if (APP_ROOT / "content").is_dir() else BUNDLED_ROOT
WEB_ROOT = (APP_ROOT / "web") if (APP_ROOT / "web").is_dir() else (BUNDLED_ROOT / "web")
ENGINE = GameEngine(ENGINE_ROOT, PERSISTENCE_ROOT / "data" / "saves")


def _independent_api_read(command, handler, engine):
    # Classification applies to this exact HTTP adapter, after validation.
    # Custom adapters and isolated Debug requests keep their original boundary.
    if (command is not _READ_QUERY_HANDLER or handler.command != 'GET'
            or handler.headers.get('X-Cultivation-Debug')):
        return False
    parsed = urlparse(handler.path)
    if parsed.path in {'/api/config', '/api/ui-preferences', '/api/visual-assets', '/api/fleet-goods'}:
        return True
    if parsed.path == '/api/domain-styles':
        return not parse_qs(parsed.query).get('id', [''])[0]
    if parsed.path == '/api/games':
        return independent_query_allowed(engine, engine.list_games)
    if parsed.path == '/api/achievements':
        return independent_query_allowed(engine, engine.list_achievements)
    if parsed.path == '/api/authored-lineages':
        return committed_save_summaries(engine)
    return False


def local_request(command):
    @wraps(command)
    def run(handler):
        handler.request_id = uuid.uuid4().hex
        handler._pending_json = None
        handler._defer_json = False
        handler.request_engine = ENGINE
        try:
            handler._validate_request()
            if handler.command == 'POST':
                handler._request_payload = handler._body()
            # Guards, migration reads, save import/export and command execution
            # must share one transaction, including API GETs which can migrate.
            if urlparse(handler.path).path.startswith('/api/'):
                handler._defer_json = True
                try:
                    context = nullcontext(ENGINE)
                    if handler.headers.get('X-Cultivation-Debug'):
                        from .debug.gateway import request_engine
                        context = request_engine(handler, ENGINE, ENGINE_ROOT, PERSISTENCE_ROOT)
                    with context as engine:
                        handler.request_engine = engine
                        if urlparse(handler.path).path == '/api/debug/command':
                            scope = nullcontext()
                        elif _independent_api_read(command, handler, engine):
                            scope = request_scope(engine, serialized=False)
                        else:
                            scope = request_scope(engine)
                        with scope:
                            command(handler)
                finally:
                    handler._defer_json = False
                if handler._pending_json is not None:
                    body, status = handler._pending_json
                    handler._send_json(body, status)
            else:
                return command(handler)
        except ConnectionError:
            # The browser can close or navigate away while a request completes.
            return
        except Exception as error:
            handler._error(error)
    return run


def finite_json_number(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('请求数值必须为有限数')
    return number


class Handler(BaseHTTPRequestHandler):
    server_version = f"CultivationLife/{BASE_GAME_VERSION}"
    timeout = 15

    def _validate_request(self) -> None:
        host = self.headers.get('Host', '')
        port = self.server.server_port
        allowed_hosts = {f'127.0.0.1:{port}', f'localhost:{port}', f'[::1]:{port}'}
        bound_host = self.server.server_address[0]
        if bound_host not in {'0.0.0.0', '::'}:
            allowed_hosts.add(f'{bound_host}:{port}')
        if port == 80:
            allowed_hosts.update(value.removesuffix(':80') for value in tuple(allowed_hosts))
        if host not in allowed_hosts:
            raise AccessDeniedError('无权访问本地游戏')
        origin = self.headers.get('Origin')
        if (origin is not None and origin != f'http://{host}') or self.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise AccessDeniedError('不接受跨站游戏请求')
        # JSON is not a form/simple-request content type. Native clients without
        # an Origin remain supported, but web forms cannot mutate local saves.
        if self.command == 'POST' and self.headers.get_content_type() != 'application/json':
            raise AccessDeniedError('游戏请求须使用 application/json')

    @local_request
    def do_GET(self) -> None:  # noqa: N802
        ENGINE = self.request_engine
        path = urlparse(self.path).path
        try:
            if path == "/api/config":
                runtime = load_runtime_config(APP_ROOT)
                self._json({
                    "debug": bool(runtime["debug"]),
                    "console_available": True,
                    "runtime_mode": runtime["mode"],
                    "base_game": base_game_metadata(),
                    "spirit_roots": ROOT_NAMES,
                    "spirit_root_details": {
                        key: value for key, value in ROOT_DEFINITIONS.items() if value["creation"]
                    },
                    "paths": {
                        path_id: name for path_id, name in PATH_NAMES.items()
                        if path_id != "monster" or WORLD_SYSTEMS.get("monster_species")
                    },
                    "technique_elements": TECHNIQUE_ELEMENT_NAMES,
                    "factions": FACTION_DEFINITIONS,
                    "races": RACE_DEFINITIONS,
                    "worlds": WORLD_SYSTEMS.get("world_names", {}),
                    "start_worlds": WORLD_SYSTEMS.get("start_worlds", {}),
                    "qi_sources": QI_SOURCE_NAMES,
                    "quick_starts": WORLD_SYSTEMS.get("quick_start_presets", []),
                    "combat_benchmarks": [dict(name=realm.name, values=[expected_combat_power(rank, layer)
                        for layer in ((1, 7, 13) if rank == 1 else (1, 5, 9))])
                        for rank, realm in enumerate(REALMS) if rank > 0],
                    "custom_start": custom_start_catalog(),
                    "common_goods": {"core_effects": WORLD_SYSTEMS['common_core_effects'],
                        "high_entry_fees": WORLD_SYSTEMS['auction_system']['high_entry_fees_by_world_tier']},
                    "extensions": EXTENSION_REPORT,
                    "monster_species": WORLD_SYSTEMS["monster_species"],
                })
            elif path == "/api/ui-preferences":
                self._json(load_ui_preferences(PERSISTENCE_ROOT))
            elif path == '/api/authored-lineages':
                from .system.authored_techniques import enabled
                rows = []
                if enabled():
                    for entry in ENGINE.store.list_games():
                        if entry.get('compatible') and entry.get('authored_count'):
                            rows.append(dict(id=entry['id'],name=entry['name'],books=entry['authored_count'],updated_at=entry['updated_at']))
                self._json(dict(available=enabled(), lineages=rows))
            elif path == '/api/domain-styles':
                from .domain_styles import catalog, available, controls
                identity = parse_qs(urlparse(self.path).query).get('id', [''])[0]
                character_path = ENGINE.store.load(identity).player.path if identity else None
                self._json(dict(catalog=catalog(), available=[r['id'] for r in available(character_path)], path=character_path,
                                controls=controls(all_paths=True), available_controls=[r['id'] for r in controls(character_path)]))
            elif path == "/api/visual-assets":
                self._json(public_catalog(ENGINE_ROOT, EXTENSION_REPORT, APP_ROOT))
            elif path == "/api/fleet-goods":
                from .system.economy.state import commodity_catalog
                self._json({'goods': [dict(id=key, name=row['name'])
                                      for key, row in commodity_catalog().items()]})
            elif path == "/api/games":
                self._json({"games": ENGINE.list_games()})
            elif path == "/api/achievements":
                self._json(ENGINE.list_achievements())
            elif path.startswith('/api/games/') and path.endswith('/npc-development'):
                self._json(ENGINE.npc_development(path.split('/')[3]))
            elif path.startswith("/api/games/"):
                game_id = path.removeprefix("/api/games/").strip("/")
                try:
                    parameters = signature(ENGINE.get_game).parameters
                except (TypeError, ValueError):
                    parameters = {}
                if {'as_json', 'defer_order_goods'} <= parameters.keys():
                    query = parse_qs(urlparse(self.path).query)
                    self._json(ENGINE.get_game(game_id, as_json=True,
                        defer_order_goods=query.get('fleet_goods') == ['deferred']))
                else:
                    self._json(ENGINE.get_game(game_id))
            else:
                self._static(path)
        except Exception as error:  # boundary: translate domain errors to JSON
            self._error(error)

    @local_request
    def do_DELETE(self) -> None:  # noqa: N802
        ENGINE = self.request_engine
        try:
            parts = unquote(urlparse(self.path).path).strip("/").split("/")
            if len(parts) != 3 or parts[:2] != ["api", "games"]:
                raise NotFoundError("接口不存在")
            ENGINE.delete_game(parts[2])
            self._json({"deleted": parts[2]})
        except Exception as error:
            self._error(error)

    @local_request
    def do_POST(self) -> None:  # noqa: N802
        ENGINE = self.request_engine
        path = urlparse(self.path).path
        try:
            payload = self._request_payload
            if path == '/api/debug/command':
                from .debug.gateway import execute
                self._json(execute(payload, ENGINE, ENGINE_ROOT, PERSISTENCE_ROOT))
                return
            if path.startswith("/api/save-transfer/"):
                operation = path.rsplit('/', 1)[-1]
                if operation == 'export':
                    result = export_snapshot(ENGINE.store, payload.get('id', ''), EXTENSION_REPORT)
                elif operation == 'preview':
                    result = preview_snapshot(ENGINE.store, payload.get('payload', ''), EXTENSION_REPORT)
                elif operation == 'import':
                    if 'existing_hash' not in payload:
                        raise ValueError('请先预览存档')
                    result = import_snapshot(ENGINE.store, payload.get('payload', ''), payload['existing_hash'])
                else:
                    raise NotFoundError('接口不存在')
                self._json(result)
                return
            if path == "/api/ui-preferences":
                payload = dict(payload)
                identity = payload.pop('game_id', None)
                character_path = ENGINE.store.load(identity).player.path if identity else None
                self._json(write_ui_preferences(PERSISTENCE_ROOT, payload, character_path=character_path))
                return
            if path.startswith("/api/extensions/"):
                package_id = unquote(path.removeprefix("/api/extensions/").strip("/"))
                if not isinstance(payload.get("enabled"), bool):
                    raise ValueError("enabled 必须是布尔值")
                write_extension_preference(PERSISTENCE_ROOT, package_id, payload["enabled"])
                self._json({
                    "id": package_id, "enabled": payload["enabled"], "restart_required": True,
                    "message": "扩展配置已保存，将在下次启动时生效。",
                })
                return
            if path == "/api/games":
                result = ENGINE.create_game(
                    payload.get("name", ""), payload.get("spirit_root", "supreme_metal"),
                    payload.get("path", "dao"), payload.get("seed"), payload.get("technique_element", "neutral"),
                    payload.get("preset_id"), payload.get("start_world"),
                    payload.get("monster_species_id"),
                    payload.get("gender", "male"), payload.get("custom_start"), payload.get("inherit_from"),
                )
                if payload.get('tutorial_enabled') is True:
                    result = ENGINE.tutorial_action(result['id'], 'enable')
                self._json(result, HTTPStatus.CREATED)
                return
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[:2] != ["api", "games"]:
                raise NotFoundError("接口不存在")
            game_id, operation = parts[2], parts[3]
            training_command = (operation in {'owned-training', 'mentorship-action', 'trait-config'}
                or operation == 'puppet-action' and payload.get('action') in {'infuse','pill','technique'}
                or operation == 'family-action' and payload.get('action') in {'infuse','teach','gift_equipment'}
                or operation == 'disciple-gift'
                or operation == 'dao-companion' and payload.get('action') in {'gift_item','teach_technique'})
            if training_command and payload.get('expected_revision') != ENGINE._load(game_id).updated_at:
                if operation == 'trait-config':
                    raise ValueError('特质页面已过期，请刷新后重新操作')
                raise ValueError('师门页面已过期，请刷新后重新操作' if operation == 'mentorship-action' else '培养页面已过期，请刷新后重新操作')
            ENGINE.assert_building_operation_allowed(game_id, operation)
            payload = normalize_content_references(payload)
            if operation in {'tianji-debug-reveal-all', 'merchant-debug-hq'} and not self.headers.get('X-Cultivation-Debug'):
                raise NotFoundError('请先通过开发者控制台进入独立调试副本')
            # Heavens queries/settings/escrow cleanup remain usable while captive;
            # participation has its own stricter actor checks in the domain.
            # Existing crisis defense is validated by the soul domain; generic
            # captive/dungeon guards must not block its only recovery command.
            soul_resistance = operation == 'soul' and payload.get('action') == 'resist'
            if not soul_resistance and operation not in {'heavens-view', 'heavens-preview', 'heavens-command', 'civilizations-view'}:
                ENGINE.assert_ghost_operation_allowed(game_id, operation)
                ENGINE.assert_guixu_operation_allowed(game_id, operation)
                ENGINE.assert_buddhist_operation_allowed(game_id, operation)
            if operation == "advance":
                result = ENGINE.advance(game_id, payload.get("action", "cultivate"), payload.get("years", 1))
            elif operation == 'building-action':
                result = ENGINE.building_action(game_id, str(payload.get('action','')),
                    building_id=str(payload.get('building_id','')), event_id=payload.get('event_id'),
                    choice_id=str(payload.get('choice_id','')))
            elif operation == 'heavens-view':
                result = ENGINE.heavens_view(game_id, payload.get('view', 'known'), payload.get('target_id'))
            elif operation == 'civilizations-view':
                result = ENGINE.civilizations_view(game_id, payload)
            elif operation == 'civilizations-action':
                result = ENGINE.civilizations_action(game_id, str(payload.get('action', '')), payload)
            elif operation == 'heavens-preview':
                result = ENGINE.heavens_preview(game_id, payload.get('action'),
                                                payload.get('target_id'), payload.get('options'))
            elif operation == 'heavens-command':
                result = ENGINE.heavens_command(game_id, payload.get('command_seq'),
                                                payload.get('expected_revision'), payload.get('action'),
                                                payload.get('target_id'), payload.get('options'))
            elif operation == 'spatial-action':
                result = ENGINE.spatial_action(game_id, str(payload.get('action', '')), payload)
            elif operation == 'talisman-action':
                result = ENGINE.talisman_action(game_id, str(payload.get('action', '')), payload)
            elif operation == "choice":
                result = ENGINE.choose(game_id, payload.get("choice_id", ""), event_id=payload.get('event_id'),
                                       vanguard_id=payload.get("vanguard_id"))
            elif operation == "npc-contact":
                result = ENGINE.contact_action(game_id, payload.get("npc_id", ""), payload.get("action", ""),
                                               payload.get('target_id', ''), payload.get('expected_unit'))
            elif operation == "relationship-violence":
                result = ENGINE.relationship_violence(game_id, **payload)
            elif operation == "buddhist-action":
                result = ENGINE.buddhist_action(game_id, **payload)
            elif operation == "guixu-action":
                result = ENGINE.guixu_action(game_id, payload.get("action", ""), payload)
            elif operation == "dungeon-action":
                result = ENGINE.dungeon_action(game_id, payload.get("action", ""), payload)
            elif operation == "trial-site-action":
                result = ENGINE.trial_site_action(game_id, payload.get("action", ""), payload)
            elif operation == "doctrine-action":
                result = ENGINE.doctrine_action(game_id, str(payload.get("action", "")),
                                                payload.get("doctrine_id"), payload.get("manual_id"),
                                                payload.get("confirm_origin", False), payload.get("npc_id"))
            elif operation == "aperture-action":
                result = ENGINE.aperture_action(game_id, str(payload.get("action", "")), payload.get("manual_id"))
            elif operation == "upper-institution":
                result = ENGINE.upper_institution_action(game_id, str(payload.get("action", "")), str(payload.get("target_id", "")))
            elif operation == "asura":
                result = ENGINE.asura_action(game_id, str(payload.get("action", "")),
                    str(payload.get("target_id", "")), payload.get("body_ids"), str(payload.get("name", "")),payload.get('expected_level'))
            elif operation == "upper-voisinage":
                result = ENGINE.upper_voisinage_action(game_id, str(payload.get("action", "")), payload.get("voisinage_id"),payload.get('expected_level'))
            elif operation == "immortal-action":
                result = ENGINE.immortal_action(game_id, str(payload.get("action", "")),
                                                payload.get("doctrine_id"), payload.get("axis"), payload.get("supply_id"),payload.get('expected_level'))
            elif operation == 'yaochi-action':
                result = ENGINE.yaochi_action(game_id, payload.get('action',''), payload.get('target_id',''), payload.get('amount',1))
            elif operation == "tianji-action":
                result = ENGINE.tianji_action(
                    game_id, payload.get("action", ""), payload.get("artifact_id", "")
                )
            elif operation == "tianji-preview":
                result = ENGINE.preview_tianji_forge(game_id, payload)
            elif operation == "tianji-forge":
                result = ENGINE.forge_tianji_artifact(game_id, payload)
            elif operation == "tianji-debug-reveal-all":
                result = ENGINE.debug_reveal_all_tianji(game_id)
            elif operation == "use-item":
                result = ENGINE.use_item(game_id, payload.get("item_id", ""))
            elif operation == "faction-reward":
                result = ENGINE.set_faction_reward(game_id, payload.get("reward_id", ""))
            elif operation == "faction-succession":
                result = ENGINE.arrange_faction_succession(game_id)
            elif operation == "market-buy":
                result = ENGINE.buy_market_offer(game_id, payload.get("offer_id", ""))
            elif operation == "local-market-trade":
                result = ENGINE.trade_local_market(game_id, payload)
            elif operation == 'fleet-action':
                result = ENGINE.fleet_action(game_id, payload)
            elif operation == "market-lock":
                result = ENGINE.toggle_market_offer_lock(game_id, payload.get("offer_id", ""))
            elif operation == "market-sell-plant":
                result = ENGINE.sell_spirit_plant(game_id, payload.get("item_id", ""))
            elif operation == "auction-consign":
                result = ENGINE.consign_auction_item(
                    game_id, payload.get("item_id", ""), int(payload.get("start_price", 0) or 0)
                )
            elif operation == "auction-bid":
                result = ENGINE.place_auction_bid(game_id, payload.get("lot_id", ""))
            elif operation == "auction-advance":
                result = ENGINE.advance_auction_round(game_id)
            elif operation == "auction-negotiate":
                result = ENGINE.negotiate_at_auction(game_id, payload.get("npc_id", ""))
            elif operation == "auction-identity":
                result = ENGINE.choose_auction_identity(game_id, payload.get("alias", ""))
            elif operation == "exchange-action":
                result = ENGINE.exchange_action(game_id, payload.get("action", ""), payload)
            elif operation == "merchant-action":
                result = ENGINE.merchant_action(game_id, payload.get("action", ""), payload)
            elif operation == "merchant-preview":
                result = ENGINE.preview_merchant_commission(game_id, payload)
            elif operation == "merchant-debug-hq":
                result = ENGINE.debug_merchant_hq(game_id, str(payload.get("alliance_id", "")))
            elif operation == "auction-private-buy":
                result = ENGINE.buy_private_trade_item(
                    game_id, payload.get("npc_id", ""), payload.get("offer_id", "")
                )
            elif operation == "auction-private-sell":
                result = ENGINE.sell_private_trade_item(
                    game_id, payload.get("npc_id", ""), payload.get("item_id", "")
                )
            elif operation == "auction-private-bargain":
                result = ENGINE.bargain_private_trade(
                    game_id, payload.get("npc_id", ""), payload.get("side", ""), payload.get("asset_id", "")
                )
            elif operation == "transformation-absorb":
                result = ENGINE.absorb_transformation_material(
                    game_id, payload.get("item_id", ""), False, payload.get("stat_id", "")
                )
            elif operation == "transformation-purify":
                result = ENGINE.absorb_transformation_material(
                    game_id, payload.get("item_id", ""), True, payload.get("stat_id", "")
                )
            elif operation == "transformation-batch":
                result = ENGINE.batch_absorb_transformation_material(
                    game_id, payload.get("item_id", ""), payload.get("mode", "direct"),
                    payload.get("stat_id", ""),
                )
            elif operation == 'sect-task':
                result = ENGINE.sect_task_action(game_id, payload)
            elif operation == 'soul':
                result = ENGINE.soul_action(game_id, payload.get('action'), payload)
            elif operation == 'authored-technique':
                result = ENGINE.authored_technique_action(game_id, payload.get('action'), payload)
            elif operation == 'character-skin':
                result = ENGINE.select_character_skin(game_id, payload.get('skin_id', ''))
            elif operation == "settings":
                if payload.get('setting')=='puppet_supply' and type(payload.get('enabled')) is not bool:
                    raise ValueError('傀儡供能开关必须为布尔值')
                result = ENGINE.update_setting(
                    game_id, payload.get("setting", ""), bool(payload.get("enabled", False))
                )
            elif operation == 'combat-plan':
                result = ENGINE.update_combat_plan(game_id, payload)
            elif operation == 'tutorial':
                result = ENGINE.tutorial_action(game_id, payload.get('action', ''), payload.get('step'), payload.get('target_id'))
            elif operation == "black-market-search":
                result = ENGINE.search_black_market(game_id, payload.get("pattern", ""))
            elif operation == "black-market-buy":
                result = ENGINE.buy_black_market_item(game_id, payload.get("result_id", ""), payload.get("quantity", 1))
            elif operation == "black-market-sell":
                result = ENGINE.sell_black_market_asset(
                    game_id, payload.get("kind", ""), payload.get("asset_id", "")
                )
            elif operation == "spirit-field-reclaim":
                result = ENGINE.reclaim_spirit_field(game_id)
            elif operation == "spirit-field-plant":
                slot = payload.get("slot")
                result = ENGINE.plant_spirit_crop(
                    game_id, payload.get("plant_id", ""), int(slot) if slot is not None else None
                )
            elif operation == "spirit-field-irrigate":
                result = ENGINE.irrigate_spirit_crop(
                    game_id, payload.get("plot_id", ""), float(payload.get("mp_amount", 0) or 0),
                    payload.get("booster_id", ""),
                )
            elif operation == "spirit-field-harvest":
                result = ENGINE.harvest_spirit_crop(game_id, payload.get("plot_id", ""))
            elif operation == "alchemy":
                result = ENGINE.refine_pill(
                    game_id, payload.get("target_item_id", ""), payload.get("materials", [])
                )
            elif operation == "crafting-preview":
                result = ENGINE.preview_crafting(game_id, payload)
            elif operation == "crafting-forge":
                result = ENGINE.forge_crafted_artifact(game_id, payload)
            elif operation == "crafting-blueprint":
                result = ENGINE.save_crafting_blueprint(game_id, payload)
            elif operation == "crafted-artifact":
                result = ENGINE.crafted_artifact_action(
                    game_id, payload.get("artifact_id", ""), payload.get("action", ""),
                    int(payload.get("start_price", 0) or 0),
                )
            elif operation == "formation-preview":
                result = ENGINE.preview_formation(game_id, payload)
            elif operation == "formation-save":
                result = ENGINE.save_formation(game_id, payload)
            elif operation == "formation-activate":
                result = ENGINE.activate_formation(game_id, payload.get("formation_id", ""))
            elif operation == "formation-deactivate":
                result = ENGINE.deactivate_formation(game_id)
            elif operation == "formation-delete":
                result = ENGINE.delete_formation(game_id, payload.get("formation_id", ""))
            elif operation == "formation-ground-deploy":
                result = ENGINE.deploy_ground_formation(game_id, payload.get("owner_kind", "player"))
            elif operation == "formation-ground-withdraw":
                result = ENGINE.withdraw_ground_formation(game_id, payload.get("ground_formation_id", ""))
            elif operation == "formation-ground-repair":
                result = ENGINE.repair_ground_formation(
                    game_id, payload.get("ground_formation_id", ""), payload.get("supply_id", ""),
                    int(payload.get("quantity", 1) or 1),
                )
            elif operation == "sage-doctrine":
                result = ENGINE.sage_doctrine_action(
                    game_id, payload.get("action", ""), payload,
                )
            elif operation == "sage-recruitment":
                result = ENGINE.sage_toggle_recruitment(
                    game_id, bool(payload.get("enabled", True)),
                )
            elif operation == "sage-worship":
                result = ENGINE.sage_choose_sage(game_id, payload.get("sage_id", ""))
            elif operation == "sage-debate":
                result = ENGINE.sage_debate(
                    game_id, payload.get("doctrine_id", ""), payload.get("member_id", ""),
                )
            elif operation == "sage-refine-manual":
                result = ENGINE.sage_refine_manual(game_id, payload.get("item_id", ""))
            elif operation == "sage-outer-king":
                result = ENGINE.sage_outer_king(game_id, payload.get("action", ""))
            elif operation == "spirit-plant-use":
                result = ENGINE.use_harvested_plant(game_id, payload.get("item_id", ""))
            elif operation == "black-market-leave":
                result = ENGINE.leave_black_market(game_id)
            elif operation == 'teleport-action':
                result = ENGINE.teleport_action(game_id, payload.get('action', ''), payload.get('destination'), payload.get('owner_id'))
            elif operation == "map-travel":
                result = ENGINE.travel_map(game_id, payload.get("destination", ""))
            elif operation == "equip-technique":
                result = ENGINE.equip_known_technique(
                    game_id, payload.get("technique_id", ""), payload.get("slot", "")
                )
            elif operation == "trait-config":
                result = ENGINE.configure_trait(game_id, payload.get("action"), payload.get("key"))
            elif operation == "technique-upgrade":
                result = ENGINE.upgrade_technique(game_id, payload.get("technique_id", ""))
            elif operation == "technique-manual-merge":
                result = ENGINE.merge_technique_manuals(
                    game_id, payload.get("technique_id", ""), int(payload.get("level", 1)),
                )
            elif operation == "transformation":
                result = ENGINE.manage_transformation(
                    game_id, payload.get("form_id", ""), payload.get("action", "")
                )
            elif operation == "body-breakthrough":
                result = ENGINE.body_breakthrough(game_id)
            elif operation == "sense-breakthrough":
                result = ENGINE.divine_sense_breakthrough(game_id)
            elif operation == "secret-art":
                if payload.get('action') in {'study', 'practice', 'awaken'}:
                    result = ENGINE.train_secret_art(
                        game_id, payload.get('art', ''), payload['action'], revision=payload.get('revision'),
                        years=payload.get('years'), material_id=payload.get('material_id', ''), quote=payload.get('quote', ''))
                    return self._json(result)
                target_realm = payload.get("realm_index")
                target_layer = payload.get("layer")
                result = ENGINE.manage_secret_art(
                    game_id, payload.get("art", ""), payload.get("action", ""),
                    int(target_realm) if target_realm is not None else None,
                    int(target_layer) if target_layer is not None else None,
                )
            elif operation == "ghost-reincarnate":
                result = ENGINE.reincarnate_ghost(game_id)
            elif operation == "ghost-reincarnation-prompt":
                result = ENGINE.prepare_ghost_reincarnation(game_id)
            elif operation == "ghost-wangsheng":
                result = ENGINE.spend_wangsheng(game_id, bool(payload.get("all", False)))
            elif operation == "ghost-parade":
                result = ENGINE.ghost_parade_action(
                    game_id, payload.get("soul_id", ""), payload.get("action", "")
                )
            elif operation == "ghost-soul":
                result = ENGINE.ghost_soul_action(
                    game_id, payload.get("soul_id", ""), payload.get("action", ""), payload.get("slot", "")
                )
            elif operation == "ghost-attachment":
                result = ENGINE.ghost_attachment_action(
                    game_id, payload.get("action", ""), payload.get("item_id", "")
                )
            elif operation == "ghost-constraint":
                result = ENGINE.ghost_constraint_action(game_id, payload.get("action", ""))
            elif operation == "ghost-leave-host":
                result = ENGINE.leave_possessed_body(game_id)
            elif operation == "post-battle-possession":
                result = ENGINE.post_battle_possess(game_id, payload.get("target_id", ""))
            elif operation == "captive-action":
                result = ENGINE.captive_action(
                    game_id, payload.get("target_id", ""), payload.get("action", "")
                )
            elif operation == "concubine-action":
                result = ENGINE.manage_concubine(
                    game_id, payload.get("target_id", ""), payload.get("action", "")
                )
            elif operation == "concubine-status":
                result = ENGINE.manage_concubine_status(game_id, payload.get("action", ""))
            elif operation == "relationship-capture":
                result = ENGINE.begin_relationship_capture(
                    game_id, payload.get("kind", ""), payload.get("target_id", "")
                )
            elif operation == 'npc-development':
                result = ENGINE.npc_development(game_id,payload)
            elif operation == "owned-training":
                result = ENGINE.train_owned(game_id, payload.get("target_id", ""), payload.get("kind", ""),
                                            payload.get("axis", ""), payload.get("batches", 1))
            elif operation == "puppet-action":
                result = ENGINE.puppet_action(
                    game_id, payload.get("puppet_id", ""), payload.get("action", ""),
                    payload.get("content_id", ""),
                )
            elif operation == "puppet-preview":
                result = ENGINE.preview_puppet(game_id, payload.get("form", ""), payload.get("core", ""),
                    payload.get("shell", ""), payload.get("energy", ""))
            elif operation == "craft-puppet":
                result = ENGINE.craft_mechanical_puppet(game_id, payload.get("form", ""), payload.get("core", ""),
                    payload.get("shell", ""), payload.get("energy", ""))
            elif operation == "refine-souls":
                result = ENGINE.refine_foreign_souls(game_id)
            elif operation == "secluded-refine-souls":
                result = ENGINE.secluded_refine_foreign_souls(game_id)
            elif operation == "faction-dispatch":
                result = ENGINE.dispatch_disciple(game_id, payload.get("target", ""))
            elif operation == "faction-relationship":
                result = ENGINE.manage_faction_relationship(
                    game_id, payload.get("npc_id", ""), payload.get("role", "")
                )
            elif operation == "party":
                result = ENGINE.manage_party(
                    game_id, payload.get("npc_id", ""), payload.get("action", "")
                )
            elif operation == "dao-companion":
                result = ENGINE.manage_dao_companion(
                    game_id, payload.get("action", ""), payload.get("npc_id", ""),
                    payload.get("kind", ""), payload.get("content_id", ""),
                )
            elif operation == "dao-friend":
                result = ENGINE.manage_dao_friend(
                    game_id, payload.get("npc_id", ""), payload.get("action", "")
                )
            elif operation == "relationship-faction":
                result = ENGINE.invite_relationship_to_faction(game_id, payload.get("npc_id", ""))
            elif operation == "relationship-exit":
                result = ENGINE.leave_relationship(
                    game_id, payload.get("kind", ""), payload.get("npc_id", "")
                )
            elif operation == "leave-faction":
                result = ENGINE.leave_faction(game_id)
            elif operation == "prison-action":
                result = ENGINE.prison_action(game_id, payload.get("action", ""))
            elif operation == "disciple-request":
                result = ENGINE.respond_disciple_request(
                    game_id, payload.get("request_id", ""), payload.get("accept", False)
                )
            elif operation == "mentorship-action":
                result = ENGINE.mentorship_action(game_id, payload.get('action', ''), payload.get('npc_id', ''),
                                                  payload.get('rank', ''), payload.get('rival_id', ''))
            elif operation == "master-request":
                result = ENGINE.request_from_master(game_id, payload.get("kind", ""))
            elif operation == "disciple-gift":
                result = ENGINE.gift_disciple(
                    game_id, payload.get("disciple_id", ""), payload.get("kind", ""),
                    payload.get("content_id", ""),
                )
            elif operation == "spirit-crossing":
                result = ENGINE.begin_spirit_crossing(game_id)
            elif operation == "celestial-ascension":
                result = ENGINE.begin_celestial_ascension(game_id)
            elif operation == "asura-ascension":
                result = ENGINE.begin_asura_ascension(game_id)
            elif operation == "heavenly-election":
                result = ENGINE.resolve_heavenly_election(
                    game_id, payload.get("method", "none"), payload.get("pledge_id", "")
                )
            elif operation == "heavenly-court":
                result = ENGINE.heavenly_court_action(
                    game_id, payload.get("action", ""), payload.get("target_id", ""),
                    payload.get("enact"), int(payload.get("influence_spend", 0) or 0),
                )
            elif operation == 'immortal-artifact':
                result = ENGINE.immortal_artifact_action(game_id,str(payload.get('artifact_id','')),payload.get('expected_grade'),payload.get('expected_revision'))
            elif operation == "natal-artifact":
                result = ENGINE.natal_artifact_action(
                    game_id, payload.get("action", ""), payload.get("item_id", ""),
                    int(payload.get("slot_index", -1)),
                )
            elif operation == "cross-world":
                result = ENGINE.cross_world(game_id, payload.get("destination", ""))
            elif operation == "create-faction":
                result = ENGINE.create_faction(game_id, payload.get("name", ""))
            elif operation == "create-family":
                result = ENGINE.create_family(game_id, payload.get("name", ""))
            elif operation == "family-action":
                result = ENGINE.family_action(game_id, payload.get("action", ""), payload)
            elif operation == "race-diplomacy":
                result = ENGINE.propose_race_diplomacy(
                    game_id, payload.get("target_id", ""), payload.get("status", "")
                )
            elif operation == "faction-diplomacy":
                result = ENGINE.propose_sect_diplomacy(
                    game_id, payload.get("target_id", ""), payload.get("status", "")
                )
            elif operation == "vassal-transfer":
                result = ENGINE.transfer_vassal_personnel(
                    game_id, payload.get("kind", ""), payload.get("target_id", ""), payload.get("npc_id", "")
                )
            elif operation == "strategic-war":
                result = ENGINE.strategic_war_action(game_id, payload)
            elif operation == "race-council":
                result = ENGINE.strategic_war_action(game_id, {**payload, 'action': 'local_council'})
            elif operation == "war-action":
                result = ENGINE.war_action(
                    game_id, payload.get("war_id", ""), payload.get("action", ""),
                    expected_revision=payload.get("expected_revision") or "",
                    expected_battles=payload.get("expected_battles"),
                    ally_id=payload.get("ally_id", ""), offer_revision=payload.get("offer_revision", 0),
                )
            elif operation == "war-peace":
                result = ENGINE.war_peace(
                    game_id, payload.get("war_id", ""), payload.get("term", "white_peace"),
                    expected_revision=payload.get("expected_revision") or "",
                    target_id=payload.get("target_id", ""),
                    target_power_id=payload.get("target_power_id", ""),
                    third_party_id=payload.get("third_party_id", ""),
                    third_status=payload.get("third_status", "neutral"),
                    concede=bool(payload.get("concede", False)),
                )
            elif operation == "issue-bounty":
                result = ENGINE.issue_bounty(
                    game_id, payload.get("npc_id", ""), payload.get("authority", "")
                )
            elif operation == "faction-intercept":
                result = ENGINE.intercept_faction_npc(game_id, payload.get("npc_id", ""))
            elif operation == "intrigue-personnel":
                result = ENGINE.intrigue_personnel_action(
                    game_id, payload.get("kind", ""), payload.get("action", ""),
                    payload.get("npc_id", ""), payload.get("position_id", ""),
                    int(payload.get("years", 1) or 1), payload.get("reason", ""),
                )
            elif operation == "organization-action":
                result = ENGINE.organization_action(game_id,payload)
            elif operation == "intrigue-guest":
                result = ENGINE.intrigue_guest_action(
                    game_id, payload.get("kind", ""), payload.get("action", ""), payload.get("npc_id", "")
                )
            elif operation == "intrigue-resolution":
                result = ENGINE.intrigue_propose_resolution(
                    game_id, payload.get("kind", ""), payload.get("resolution_type", ""),
                    payload.get("target_id", ""), bool(payload.get("player_vote", True)),
                    years=payload.get('years', 10), reason=payload.get('reason', ''),
                )
            elif operation == "intrigue-recruitment":
                result = ENGINE.intrigue_recruitment_action(
                    game_id, payload.get("action", ""), payload.get("filters"),
                    payload.get("candidate_ids"), bool(payload.get("player_vote", True)),
                )
            elif operation == "breakthrough":
                result = ENGINE.breakthrough(game_id)
            elif operation == "monster-evolve":
                result = ENGINE.evolve_monster(game_id, payload.get("evolution_id", ""))
            elif operation == "custom-lineage-prepare":
                result = ENGINE.prepare_custom_lineage(game_id, payload.get("evolution_id", ""))
            elif operation == "custom-lineage-confirm":
                result = ENGINE.confirm_custom_lineage(
                    game_id, payload.get("evolution_id", ""), payload.get("name", ""), payload.get("rules", []),
                )
            elif operation == "debug-world-news":
                result = ENGINE.set_world_news_debug(game_id, bool(payload.get("enabled", False)))
            else:
                raise NotFoundError("接口不存在")
            self._json(result)
        except Exception as error:
            self._error(error)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        path = urlparse(self.path).path
        limit = (64 * 1024 * 1024 if path == '/api/debug/command' else
                 17 * 1024 * 1024 if path in {'/api/save-transfer/preview', '/api/save-transfer/import'} else 1_000_000)
        if length < 0 or length > limit:
            raise ValueError("请求体过大")
        if not length:
            return {}
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("请求体不完整")
        data = json.loads(raw.decode("utf-8"),
                          parse_float=finite_json_number, parse_constant=finite_json_number)
        if not isinstance(data, dict):
            raise ValueError("请求必须为对象")
        return data

    def _json(self, data: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        from .engine.presentation.projection import PreparedJsonGameView
        body = data.body if isinstance(data, PreparedJsonGameView) else json.dumps(
            data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if getattr(self, '_defer_json', False):
            self._pending_json = (body, status)
            return
        self._send_json(body, status)

    def _send_json(self, body: bytes, status: HTTPStatus) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _static(self, path: str) -> None:
        relative = "index.html" if path == "/" else unquote(path.lstrip("/"))
        if path.startswith('/extension-assets/'):
            target = extension_asset(ENGINE_ROOT, APP_ROOT, EXTENSION_REPORT, unquote(path))
        else:
            target = (WEB_ROOT / relative).resolve()
            if WEB_ROOT.resolve() not in target.parents and target != WEB_ROOT.resolve():
                raise NotFoundError("文件不存在")
        if not target.is_file():
            raise NotFoundError("文件不存在")
        body = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, error: Exception) -> None:
        if self.headers.get('X-Cultivation-Debug'):
            import traceback
            self._debug_failure = {'type': type(error).__name__, 'message': str(error),
                                   'traceback': traceback.format_exc()}
        if isinstance(error, ConnectionError):
            return
        request_id = self.request_id
        if isinstance(error, AccessDeniedError):
            status, code = HTTPStatus.FORBIDDEN, 'forbidden'
        elif isinstance(error, NotFoundError):
            status, code = HTTPStatus.NOT_FOUND, 'not_found'
        elif isinstance(error, TimeoutError):
            self.close_connection = True
            status, code = HTTPStatus.REQUEST_TIMEOUT, 'request_timeout'
        elif isinstance(error, ValueError):
            status, code = HTTPStatus.BAD_REQUEST, 'invalid_request'
        else:
            parts = urlparse(self.path).path.strip('/').split('/')
            if parts[:2] == ['api', 'games']:
                operation = parts[3] if len(parts) == 4 else 'game'
            else:
                operation = '/'.join(parts[:2])
            report_internal_error(PERSISTENCE_ROOT, request_id, self.command, operation, error)
            self._json({'error': f'服务器内部错误，请求编号：{request_id}。详情见本地错误日志。',
                        'code': 'internal_error', 'request_id': request_id}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        self._json({'error': str(error).strip("'\""), 'code': code, 'request_id': request_id}, status)

    def log_message(self, format: str, *args: object) -> None:
        if sys.stdout is not None:
            print(f"[浮生问道] {self.address_string()} - {format % args}")


_READ_QUERY_HANDLER = Handler.do_GET.__wrapped__


def main() -> None:
    parser = argparse.ArgumentParser(description="运行《浮生问道》本地服务器")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8000, type=int)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    if sys.stdout is not None:
        print(f"《浮生问道》本体 v{BASE_GAME_VERSION} 已启动：http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if sys.stdout is not None:
            print("\n服务器已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
