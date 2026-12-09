"""Report explicit Python import cycles and enforce selected architectural boundaries.

Includes function-local imports; excludes TYPE_CHECKING-only imports. Dynamic
imports and Python's implicit package-initializer execution are not modeled.
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
from pathlib import Path


# Combat projection consumes shared state/rules, never action or presentation facades.
BATTLE_FACADES = frozenset(f'cultivation_life.system.{name}' for name in (
    'immortal_aperture', 'upper_voisinage', 'upper_institutions', 'asura_court',
))
BATTLE_PROJECTIONS = frozenset(f'cultivation_life.system.{name}' for name in (
    'combat_adapter', 'combat_system', 'combat_plan', 'doctrine.provider', 'spirit_voisinage',
))
BATTLE_SHARED = frozenset(f'cultivation_life.system.{name}' for name in (
    'aperture_resources', 'upper_voisinage_rules', 'doctrine.state', 'institution_state',
))
BATTLE_DEPENDENCY_MODULES = BATTLE_FACADES | BATTLE_PROJECTIONS | BATTLE_SHARED

# Content validation must be usable before the global registry is initialized.
CONTENT_VALIDATORS = frozenset(f'cultivation_life.{name}' for name in (
    'achievement_definitions', 'event_catalog', 'system.map_definition',
    'system.world_transition_schema', 'system.combat.lifecycle_schema',
    'system.heavens.schema', 'system.heavens.definitions',
    'system.heavens.frontier_schema', 'system.heavens.frontier_definitions',
    'system.heavens.campaign_schema', 'system.heavens.campaign_definitions',
    'system.heavens.settlement_schema', 'system.heavens.settlement_definitions',
    'system.heavens.incident_schema', 'system.heavens.incident_definitions',
    'system.heavens.outpost_schema', 'system.heavens.outpost_definitions',
    'system.heavens.development_schema', 'system.heavens.development_definitions',
    'system.heavens.conquest_schema', 'system.heavens.conquest_definitions', 'system.heavens.outpost_routes',
))
CORE_FACADES = frozenset(f'cultivation_life.{name}' for name in (
    'rules', 'achievements', 'event_repository', 'system.map_system',
    'system.world_transition_system', 'system.combat.npc_lifecycle',
    'system.crafting_system', 'system.ghost_system', 'system.cultivation_policy',
    'system.cultivation_ranks', 'system.monster_identity',
))
CORE_SHARED = frozenset(f'cultivation_life.{name}' for name in (
    'combat_benchmarks', 'cultivation_costs', 'system.crafted_artifact_rules',
    'system.ghost_resources', 'system.npc_cultivation', 'system.cultivation_reserves',
))
MODEL_FOUNDATIONS = frozenset(f'cultivation_life.{name}' for name in (
    'models', 'ancestry', 'cultivation_coordinates', 'system.combat.migration',
    'system.heavens.schema', 'system.heavens.definitions',
    'system.heavens.frontier_schema', 'system.heavens.frontier_definitions',
    'system.heavens.campaign_schema', 'system.heavens.campaign_definitions',
    'system.heavens.settlement_schema', 'system.heavens.settlement_definitions',
    'system.heavens.incident_schema', 'system.heavens.incident_definitions',
    'system.heavens.outpost_schema', 'system.heavens.outpost_definitions',
    'system.heavens.development_schema', 'system.heavens.development_definitions',
    'system.heavens.conquest_schema', 'system.heavens.conquest_definitions', 'system.heavens.outpost_routes',
))
COURT_FACADES = frozenset(f'cultivation_life.system.{name}' for name in (
    'heavenly_court_system', 'court_governance', 'court_lifecycle', 'yaochi_system',
))


def import_edges(root: Path):
    modules = {}
    for path in (root / 'cultivation_life').rglob('*.py'):
        parts = path.relative_to(root).with_suffix('').parts
        name = '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)
        modules[name] = path
    edges = []
    for name, path in modules.items():
        package = name if path.name == '__init__.py' else name.rpartition('.')[0]

        class Imports(ast.NodeVisitor):
            def visit_If(self, node):
                checking = (isinstance(node.test, ast.Name) and node.test.id == 'TYPE_CHECKING'
                            or isinstance(node.test, ast.Attribute) and node.test.attr == 'TYPE_CHECKING')
                for child in node.orelse if checking else [*node.body, *node.orelse]:
                    self.visit(child)

            def visit_Import(self, node):
                for alias in node.names:
                    add(alias.name, node.lineno)

            def visit_ImportFrom(self, node):
                target = node.module or ''
                if node.level:
                    target = importlib.util.resolve_name('.' * node.level + target, package)
                add(target, node.lineno)
                for alias in node.names:
                    add(f'{target}.{alias.name}', node.lineno)

        def add(target, line):
            if target in modules and target != name:
                edges.append((name, target, line))

        Imports().visit(ast.parse(path.read_text(encoding='utf-8-sig')))
    return modules, sorted(set(edges))


def cycles(modules, edges):
    graph = {name: set() for name in modules}
    for source, target, _line in edges:
        graph[source].add(target)
    indices, low, stack, active, result = {}, {}, [], set(), []

    def visit(name):
        indices[name] = low[name] = len(indices)
        stack.append(name)
        active.add(name)
        for target in sorted(graph[name]):
            if target not in indices:
                visit(target)
                low[name] = min(low[name], low[target])
            elif target in active:
                low[name] = min(low[name], indices[target])
        if low[name] == indices[name]:
            group = []
            while True:
                member = stack.pop()
                active.remove(member)
                group.append(member)
                if member == name:
                    break
            if len(group) > 1:
                result.append(sorted(group))

    for name in sorted(graph):
        if name not in indices:
            visit(name)
    return sorted(result, key=lambda group: (-len(group), group))


def violations(edges):
    invalid = []
    for source, target, line in edges:
        debug_reverse_import = (target.startswith('cultivation_life.debug')
            and not source.startswith('cultivation_life.debug') and source != 'cultivation_life.server')
        debug_bridge_import = (source in {'cultivation_life.debug.agent', 'cultivation_life.debug.client'}
            and target.startswith('cultivation_life.') and target != 'cultivation_life.debug.client')
        system_to_engine = (source.startswith('cultivation_life.system.')
                            and source != 'cultivation_life.system.asura_system'
                            and (target == 'cultivation_life.engine' or target.startswith('cultivation_life.engine.')))
        domain_to_facade = any(
            source.startswith(f'cultivation_life.system.{area}.')
            and target == f'cultivation_life.system.{area}_system'
            for area in ('economy', 'tianji', 'intrigue', 'crafting', 'formation', 'guixu', 'war', 'merchant'))
        domain_to_wiring = any(
            source.startswith(f'cultivation_life.system.{area}.')
            and source != f'cultivation_life.system.{area}.wiring'
            and target == f'cultivation_life.system.{area}.wiring'
            for area in ('economy', 'tianji', 'intrigue', 'crafting', 'formation', 'guixu', 'war'))
        shared_definition_cycle = (source, target) in {
            ('cultivation_life.system.economy.exchange', 'cultivation_life.system.exchange_system'),
            ('cultivation_life.system.doctrine.effects', 'cultivation_life.system.doctrine.generation'),
            ('cultivation_life.system.merchant_commission_system', 'cultivation_life.system.merchant_system'),
            ('cultivation_life.monster_bloodline_rules', 'cultivation_life.combat_rule_engine'),
            ('cultivation_life.system.tutorial_walkthrough', 'cultivation_life.system.tutorial_system'),
        }
        shared_to_consumer = (
            source == 'cultivation_life.combat_rule_schema'
            and target in {'cultivation_life.combat_rule_engine', 'cultivation_life.monster_bloodline_rules'}
            or source == 'cultivation_life.system.tutorial_mentorship'
            and target in {'cultivation_life.system.tutorial_system', 'cultivation_life.system.tutorial_walkthrough'})
        battle_reverse_import = (
            source in BATTLE_PROJECTIONS and target in BATTLE_FACADES
            or source in BATTLE_SHARED and target in BATTLE_FACADES | BATTLE_PROJECTIONS
            or (source, target) in {
                ('cultivation_life.system.asura_court', 'cultivation_life.system.upper_institutions'),
                ('cultivation_life.system.spirit_voisinage', 'cultivation_life.system.doctrine.provider'),
            })
        core_reverse_import = (
            source == 'cultivation_life.definition_data' and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.content_io', 'cultivation_life.content_paths', 'cultivation_life.errors'}
            or
            source in CONTENT_VALIDATORS
            and target in CORE_FACADES | {'cultivation_life.content_registry'}
            or source in CORE_SHARED and target in CORE_FACADES
            or source == 'cultivation_life.content_registry' and target in CORE_FACADES
            or source in MODEL_FOUNDATIONS
            and (target.startswith('cultivation_life.system.') and target not in MODEL_FOUNDATIONS
                 or target in {'cultivation_life.content_registry', 'cultivation_life.rules'}))
        court_reverse_import = (
            source.startswith('cultivation_life.system.court.')
            and source != 'cultivation_life.system.court.wiring'
            and target in COURT_FACADES | {'cultivation_life.system.court.wiring'})
        schema_to_runtime = (source == 'cultivation_life.save_schema'
                             and target.startswith('cultivation_life.')
                             and target not in {'cultivation_life.relationship_schema', 'cultivation_life.npc_custody_schema',
                                                'cultivation_life.system.heavens.schema'})
        heavens_reverse_import = (
            source in {'cultivation_life.system.heavens.schema', 'cultivation_life.system.heavens.definitions',
                       'cultivation_life.system.heavens.frontier_schema', 'cultivation_life.system.heavens.frontier_definitions',
                       'cultivation_life.system.heavens.campaign_schema', 'cultivation_life.system.heavens.campaign_definitions',
                       'cultivation_life.system.heavens.settlement_schema', 'cultivation_life.system.heavens.settlement_definitions',
                       'cultivation_life.system.heavens.incident_schema', 'cultivation_life.system.heavens.incident_definitions',
                       'cultivation_life.system.heavens.outpost_schema', 'cultivation_life.system.heavens.outpost_definitions',
                       'cultivation_life.system.heavens.development_schema', 'cultivation_life.system.heavens.development_definitions',
                       'cultivation_life.system.heavens.conquest_schema', 'cultivation_life.system.heavens.conquest_definitions', 'cultivation_life.system.heavens.outpost_routes'}
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.definition_data', 'cultivation_life.system.heavens.definitions', 'cultivation_life.system.heavens.frontier_definitions',
                               'cultivation_life.system.heavens.frontier_schema', 'cultivation_life.system.heavens.campaign_schema',
                               'cultivation_life.system.heavens.campaign_definitions',
                               'cultivation_life.system.heavens.settlement_schema', 'cultivation_life.system.heavens.settlement_definitions',
                       'cultivation_life.system.heavens.incident_schema', 'cultivation_life.system.heavens.incident_definitions',
                       'cultivation_life.system.heavens.outpost_schema', 'cultivation_life.system.heavens.outpost_definitions',
                       'cultivation_life.system.heavens.development_schema', 'cultivation_life.system.heavens.development_definitions',
                       'cultivation_life.system.heavens.conquest_schema', 'cultivation_life.system.heavens.conquest_definitions', 'cultivation_life.system.heavens.outpost_routes'}
            or source.startswith('cultivation_life.system.heavens.')
            and (target.startswith(('cultivation_life.debug', 'cultivation_life.engine.'))
                 or target in {'cultivation_life.content_registry', 'cultivation_life.server'}))
        preparation_to_storage = (source.startswith('cultivation_life.engine.persistence.')
                                  and target in {'cultivation_life.storage', 'cultivation_life.save_transfer',
                                                 'cultivation_life.engine', 'cultivation_life.engine.wiring',
                                                 'cultivation_life.engine.engine_persistence'})
        # Shared time and commit flows must not depend back on their callers.
        three_group_reverse_import = (
            source == 'cultivation_life.engine.orchestration.world_time'
            and target == 'cultivation_life.map_runtime'
            or source.startswith('cultivation_life.system.merchant.')
            and target in {'cultivation_life.system.merchant_system',
                           'cultivation_life.system.merchant_commission_system',
                           'cultivation_life.system.merchant_execution_system'}
            or source in {'cultivation_life.system.cultivation_session',
                          'cultivation_life.system.immortal_body_system',
                          'cultivation_life.system.doctrine_fusion_system'}
            and target in {'cultivation_life.system.immortal_system',
                           'cultivation_life.system.doctrine_system'}
            or source in {'cultivation_life.time_dependencies',
                          'cultivation_life.system.cultivation_dependencies',
                          'cultivation_life.system.merchant.dependencies'}
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.models', 'cultivation_life.ports'})
        workflow_packages = tuple(f'cultivation_life.system.{area}.' for area in
                                  ('ghost', 'demonic', 'relationships', 'buddhist'))
        workflow_facades = {f'cultivation_life.system.{name}' for name in
                            ('ghost_system', 'demonic_system', 'concubine_system',
                             'relationship_violence', 'buddhist_system')}
        key_flow_reverse_import = (
            source.startswith(workflow_packages) and target in workflow_facades
            or source in {'cultivation_life.system.relationship_rules',
                          'cultivation_life.system.demonic_definitions'}
            and (target in workflow_facades or target.startswith(workflow_packages))
            or source in {prefix + 'dependencies' for prefix in workflow_packages}
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.models', 'cultivation_life.ports'}
            or source == 'cultivation_life.system.ghost.progression'
            and target.startswith('cultivation_life.system.ghost.')
            or source == 'cultivation_life.system.buddhist.rules'
            and target.startswith('cultivation_life.system.buddhist.'))
        time_flow_reverse_import = (
            source == 'cultivation_life.time_flow'
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.models', 'cultivation_life.time_dependencies'})
        relationship_storage_reverse_import = (
            source == 'cultivation_life.relationship_schema'
            and target.startswith('cultivation_life.')
            or source == 'cultivation_life.relationship_records'
            and target.startswith('cultivation_life.')
            and target != 'cultivation_life.relationship_schema'
            or source == 'cultivation_life.npc_custody_schema'
            and target.startswith('cultivation_life.') and target != 'cultivation_life.relationship_schema'
            or source == 'cultivation_life.npc_custody'
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.relationship_schema', 'cultivation_life.relationship_records'})
        # Projection sees only detached display values; regional algorithms and
        # their contracts cannot regain the engine or its composition services.
        lifecycle_reverse_import = (
            source in {'cultivation_life.engine.presentation.projection', 'cultivation_life.regional_ports'}
            and target.startswith('cultivation_life.')
            or source == 'cultivation_life.engine.world.regions'
            and (target in {'cultivation_life.engine', 'cultivation_life.engine.dependencies',
                            'cultivation_life.storage', 'cultivation_life.server'}
                 or target.startswith('cultivation_life.engine.composition.'))
            or source == 'cultivation_life.regional_dependencies'
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.models', 'cultivation_life.ports',
                               'cultivation_life.regional_context'})
        character_reverse_import = (
            source == 'cultivation_life.system.character.dependencies'
            and target.startswith('cultivation_life.')
            and target not in {'cultivation_life.models', 'cultivation_life.ports',
                               'cultivation_life.system.world_transition_schema'})
        generator_reverse_import = (
            (source == 'cultivation_life.generators' or source.startswith('cultivation_life.generators.')) and
            (target.startswith(('cultivation_life.engine', 'cultivation_life.system.')) or target == 'cultivation_life.system' or
             target in {'cultivation_life.models', 'cultivation_life.rules', 'cultivation_life.content_registry',
                        'cultivation_life.storage', 'cultivation_life.server'}))
        if (generator_reverse_import or system_to_engine or domain_to_facade or domain_to_wiring
                or shared_definition_cycle or shared_to_consumer or battle_reverse_import
                or core_reverse_import or court_reverse_import or schema_to_runtime or preparation_to_storage
                or heavens_reverse_import
                or three_group_reverse_import or key_flow_reverse_import or time_flow_reverse_import
                or relationship_storage_reverse_import or debug_reverse_import or debug_bridge_import
                or lifecycle_reverse_import or character_reverse_import):
            invalid.append({'source': source, 'target': target, 'line': line})
    return invalid


def report(root):
    modules, edges = import_edges(root)
    return {'modules': len(modules), 'edges': len(edges), 'cycles': cycles(modules, edges),
            'violations': violations(edges) + character_contract_violations(root)}


def character_contract_violations(root):
    """Keep migrated character algorithms independent of implicit engine state."""
    invalid = []
    entry = root / 'cultivation_life/engine/__init__.py'
    if entry.is_file():
        for node in ast.parse(entry.read_text(encoding='utf-8-sig')).body:
            if isinstance(node, ast.ClassDef) and node.name == 'GameEngine' and node.bases:
                invalid.append(dict(source='cultivation_life.engine', target='implicit-character-inheritance', line=node.lineno))
    contract_file = root / 'cultivation_life/system/character/dependencies.py'
    if not contract_file.is_file():
        return invalid
    contracts = {}
    for node in ast.parse(contract_file.read_text(encoding='utf-8-sig')).body:
        if isinstance(node, ast.ClassDef):
            contracts[node.name] = {
                child.target.id for child in node.body
                if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name)} | {
                child.name for child in node.body if isinstance(child, ast.FunctionDef)
                and any(isinstance(d, ast.Name) and d.id == 'property' for d in child.decorator_list)}
    for name in ('buddhist_system', 'family_system', 'sage_system', 'concubine_system',
                 'ghost_system', 'monster_bloodline_system', 'natal_artifact_system',
                 'demonic_system', 'upper_institutions', 'asura_court'):
        path = root / 'cultivation_life/system' / (name + '.py')
        if not path.is_file():
            continue
        module = 'cultivation_life.system.' + name
        for function in ast.parse(path.read_text(encoding='utf-8-sig')).body:
            if not isinstance(function, ast.FunctionDef) or not function.args.args:
                continue
            receiver = function.args.args[0]
            # The two original module entry points are intentionally thin adapters.
            if receiver.arg in {'self', 'cls', 'engine', 'host'}:
                compatibility = (function.name == 'act' and name in {'upper_institutions', 'asura_court'}
                    and len(function.body) == 2 and isinstance(function.body[0], ast.ImportFrom)
                    and isinstance(function.body[1], ast.Return))
                if not compatibility:
                    invalid.append(dict(source=module, target='implicit-character-receiver', line=function.lineno))
            if receiver.arg != 'deps':
                continue
            annotation = receiver.annotation
            declared = contracts.get(annotation.id if isinstance(annotation, ast.Name) else '', set())
            for node in ast.walk(function):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id == 'deps' and node.attr not in declared):
                    invalid.append(dict(source=module, target='undeclared-character-capability:' + node.attr, line=node.lineno))
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                        and node.func.id in {'getattr', 'setattr', 'vars'}
                        and any(isinstance(arg, ast.Name) and arg.id == 'deps' for arg in node.args)):
                    invalid.append(dict(source=module, target='dynamic-character-capability', line=node.lineno))
    return invalid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--json', type=Path, help='Write the complete import-cycle report')
    args = parser.parse_args()
    result = report(args.root)
    if args.json:
        args.json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({**result, 'cycles': [len(group) for group in result['cycles']]}, ensure_ascii=False))
    return bool(result['violations'] or result['cycles'])


if __name__ == '__main__':
    raise SystemExit(main())
