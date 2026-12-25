"""Real treasury mobilisation, finite battlefield funds and local war spending."""
from math import ceil
from ...content_registry import WORLD_SYSTEMS, ITEM_CATALOG, CONTENT_DOCUMENTS
from ..faction_geography import faction_site, war_site
from ..economy import depot
from ..economy.deferred import frozen
from ..economy.organizations import register
from ..economy.ledger import account, balance, transfer_value
from ..economy.state import ensure_state, ensure_regional_market, reprice
from ..economy.local_market import quote

SIDES = ('attacker', 'defender')
from . import supply
from . import requirements


def entities(game, war, side):
    ids = {r['id'] for r in war.get('coalitions', {}).get(side, [])} or {war[f'{side}_id']}
    pool = [*game.sects.values(), *([game.family] if game.family else [])]
    return [e for e in pool if not e.extinct and e.kind != 'institution' and (
        e.id in ids if war['kind']=='sect' else e.world==war['world'] and e.allegiance_race in ids)]


def cash(game, entity):
    return max(0, int(game.intrigue_state.get('factions', {}).get(f'{depot.owner_kind(game,entity)}:{entity.id}', {}).get('resources',0)))


def weight(entity):
    from ..economy.organization_production import workforce
    return max(1, sum(n*(rank+1)**4 for rank,n in workforce(entity).items()))


def need(game, war, side):
    row = war.get('logistics', {}).get('sides', {}).get(side, {})
    market = game.economy_v2.get('markets', {}).get(f"{row.get('world',war['world'])}:{row.get('location',war.get('location_id'))}")
    if market:
        value=min(10**9, requirements.reference_need(game,war,side,market))
        return value
    return max(100, requirements.energy(game,war,side))


def ready_to_attack(game, kind, identity, world):
    war = dict(kind=kind, world=world, attacker_id=identity)
    from ...npc_custody import is_free
    from ...person_assignments import research_assignment
    from ..economy.state import commodity_catalog
    pool=entities(game,war,'attacker')
    people=sorted((n for e in pool for n in e.npcs if is_free(n) and n.world==world and not research_assignment(game,n.id)),
                  key=lambda n:(-n.realm_index,-n.layer,n.id))[:24]
    war['roster']={'attacker':[n.id for n in people]}
    # Prewar estimate uses the same grade rules without adopting a remote
    # market or minting assets. The final cost uses the actual combat roster.
    catalog=commodity_catalog(world)
    market=dict(commodities={k:dict(tier=r['tier'],reference=r['base_price']) for k,r in catalog.items()})
    required=requirements.reference_need(game,war,'attacker',market)
    eligible={k for group in requirements.physical(game,war,'attacker') for k in requirements.suitable(market,group)}
    funds=sum(cash(game,e)+sum(depot.unit_value(game,r,k)*n for k,n in r['stock'].items() if k.startswith('item:') and k[5:] in eligible)
              for e in pool for r in [depot.find(game,e) or {'stock':{}}])
    return funds>=required*3


def wallet(war, side):
    return f'war-supply:{war["id"]}:{side}'


def front(game, maps, war, side):
    pool = entities(game,war,side)
    worlds = {e.world for e in entities(game,war,'attacker')+entities(game,war,'defender')}
    if len(worlds)>1 and pool:
        entity=next((e for e in pool if e.id==war[f'{side}_id']),pool[0])
        return entity.world, faction_site(entity, persist=False)['id'], 0
    site=war_site(maps,war)['id']
    candidates=[]
    for entity in pool:
        if entity.world != war['world']:
            continue
        origin=faction_site(entity, persist=False)['id']
        if origin==site:
            candidates.append((0,origin));continue
        plan=maps.travel_plan(entity.world,origin,site,0)
        if plan.status=='ok':candidates.append((plan.base_years,origin))
    distance,home=min(candidates) if candidates else (1000,site)
    return war['world'],home,distance


def initialize(game,maps,war):
    if 'logistics' in war:
        return
    ensure_state(game)
    war['logistics']=dict(version=1,round=0,intel={},actions={},sides={})
    for side in SIDES:
        account(game,wallet(war,side))
        world,location,distance=front(game,maps,war,side)
        ensure_regional_market(game,maps,world,location)
        war['logistics']['sides'][side]=dict(world=world,location=location,distance=distance,
            mobilized=0,spent=0,purchased=0,destroyed=0,transport_loss=0,coverage=1.,contributions={},items={},consumed_items={},cross_realm=False,
            stationing_year=game.player.age,stationing_credit=0.,stationing_paid=0,stationing_shortfall=0,mobilization_paid=0)
    for side in SIDES:
        requirements.refresh(game, war, side)
        replenish(game,maps,war,side,need(game,war,side)*3)
        row=war['logistics']['sides'][side]
        row['reference_need']=need(game,war,side)
        due=ceil(need(game,war,side)*.1)
        paid=min(due,balance(game,wallet(war,side)))
        transfer_value(game,wallet(war,side),f'background:{row["world"]}',paid,'一次性战争动员劳务')
        row['mobilization_paid']=paid



def _shipping_distance(maps, entity, row, distance):
    if entity.location_id == row['location']:
        return distance
    plan = maps.travel_plan(row['world'], entity.location_id, row['location'], 0)
    return distance + plan.base_years if plan.status == 'ok' else None


def _depot_offers(game, maps, war, side, distance):
    """Physical stock is constrained by the route and demand, not local market liquidity."""
    row = war['logistics']['sides'][side]
    offers = {}
    for entity in entities(game, war, side):
        if entity.world != row['world'] or frozen(game, entity.world):
            continue
        stock = depot.find(game, entity)
        if not stock or not stock['stock']:
            continue
        shipping = _shipping_distance(maps, entity, row, distance)
        if shipping is not None:
            offers[entity.id] = supply.DepotOffer(stock, supply.shipping_loss(row, shipping), weight(entity))
    supply.plan_shipments(game, war, side, list(offers.values()))
    return {key: offer for key, offer in offers.items() if offer.shipments}


def replenish(game,maps,war,side,amount=None):
    state=war['logistics']['sides'][side]
    if war.get('outpost_id'):
        if war.get('campaign_phase') == 'engaged':
            from ..heavens.outpost_routes import profile
            reserve = requirements.energy(game, war, side)*4 + 5*profile(war['world'])['annual']
            supply.purchase(game,maps,war,side,war['world'],war['location_id'],max(0, balance(game,wallet(war,side))-reserve))
        return 0
    if war.get('strategic_war_id') and (war.get('campaign_phase') != 'marching' or war.get('logistics_initialized')):
        # The initial convoy is carried with the real expedition. Once it has
        # arrived, only its remaining cash can buy goods at that actual front;
        # an ordinary war levy must not teleport fresh cargo from headquarters.
        if war.get('campaign_phase') == 'engaged':
            supply.purchase(game,maps,war,side,war['world'],war['location_id'],balance(game,wallet(war,side)))
        return 0
    world,location,distance=front(game,maps,war,side)
    # A newly joined ally or relocated headquarters never teleports an existing pool.
    state['distance']=distance
    world,location=state['world'],state['location']
    ensure_regional_market(game,maps,world,location)
    pool = [e for e in entities(game, war, side) if e.world == world]
    for entity in pool:
        register(game, depot.owner_kind(game, entity), entity.id, entity.world)
    paid = 0
    contributions = state['contributions']
    ordinary = amount is None and not war.get('strategic_war_id')
    if ordinary:
        for identity, offer in _depot_offers(game, maps, war, side, distance).items():
            value = round(supply.dispatch(game, state, offer.stock, offer.shipments, offer.loss))
            contributions[identity] = contributions.get(identity, 0) + value
            paid += value
    # Price only the remaining shortfall, never charge twice for dispatched goods.
    desired = amount if amount is not None else supply.procurement_budget(game, war, side)
    remaining = max(0, int(desired))
    # Proportional levy with saturation: depleted contributors are removed and
    # their shortfall is redistributed to remaining contributors, at most N passes.
    for _ in range(len(pool)+1):
        if not pool or not remaining:break
        weights={e.id:weight(e) for e in pool};total=sum(weights.values());progress=0;target=remaining
        for entity in pool:
            shipping = _shipping_distance(maps, entity, state, distance)
            if shipping is None:
                continue
            share=min(remaining,max(1,ceil(target*weights[entity.id]/total)))
            if war.get("strategic_war_id"):
                cap = war.get('org_budget_caps', {}).get(entity.id, war['budget_caps'].get(side,0) if entity.id==war[f'{side}_id'] else 0)
                share = min(share, max(0, cap - state['contributions'].get(entity.id, 0)))
                if not share:
                    continue
            take=supply.mobilize(game,maps,war,side,entity,share,shipping,cash_only=ordinary)
            contributions[entity.id]=contributions.get(entity.id,0)+take
            remaining-=take;progress+=take;paid+=take
        if not progress:break
        pool=[e for e in pool if cash(game,e)>0 or (not ordinary and depot.worth(game,e)>0)]
    state['mobilized']+=paid
    reserve=requirements.energy(game,war,side)*4
    supply.purchase(game,maps,war,side,world,location,max(0,balance(game,wallet(war,side))-reserve))
    return paid


def burn(game,war,side,amount,reason):
    return supply.consume(game,war,side,amount,reason,cash_only=True)


def factor(war,side):
    ratio=war.get('logistics',{}).get('sides',{}).get(side,{}).get('coverage',1.)
    base=1. if ratio>=1 else .95 if ratio>=.75 else .8 if ratio>=.5 else .55 if ratio>=.25 else .25
    bonus=war.get('sect_mobilization_round',{})
    return base*(1+bonus.get(side,0)) if bonus.get('battle')==war.get('battles',0) else base


def available_treasury(game, entity):
    """Read the same account as mobilisation without registering a new treasury."""
    key = depot.treasury(game, entity)
    canonical = game.economy_v2.get('organization_aliases', {}).get(key, key)
    if canonical.removeprefix('organization:') not in game.intrigue_state.get('factions', {}):
        return 0
    return balance(game, key)


def _resupply_block(game, maps, war, side):
    """Check known shortages without buying goods or creating treasury accounts."""
    if supply.turns(game, war, side) >= 3.999:
        return '已有四回合储备'
    row = war['logistics']['sides'][side]
    market = game.economy_v2['markets'][f"{row['world']}:{row['location']}"]
    reserve = requirements.energy(game, war, side) * 4
    budget = balance(game, wallet(war, side)) - reserve
    orders = supply.order_plan(game, war, side, market)
    if any(quote(market['commodities'][item], 'buy', 1)['total'] <= budget for item in orders):
        return ''
    _, _, distance = front(game, maps, dict(war), side)
    if _depot_offers(game, maps, war, side, distance):
        return ''
    if supply.procurement_budget(game, war, side) > 0:
        for entity in entities(game, war, side):
            if entity.world != row['world']:
                continue
            shipping = _shipping_distance(maps, entity, row, distance)
            if shipping is None:
                continue
            if frozen(game, entity.world) or available_treasury(game, entity):
                return ''
    return '暂无可调拨或采购的军需，本轮补给机会保留'


def strategy(game,maps,war,side,action,rng,*,participating_player_side=None):
    if action not in {'scout','forage','resupply'}:raise ValueError('未知军需策略')
    initialize(game,maps,war)
    groups = requirements.refresh(game,war,side,participating_player_side=participating_player_side)
    if action in {'scout', 'forage'} and not groups:
        raise ValueError('没有可派出的在役修士')
    war['logistics']['sides'][side]['reference_need']=need(game,war,side)
    book=war['logistics'];turn=book['round'];key=f'{side}:{action}'
    if book['actions'].get(key)==turn:raise ValueError('本轮已经执行过此项军需策略')
    enemy='defender' if side=='attacker' else 'attacker'
    cost=max(1,ceil(need(game,war,side)*(.03 if action=='scout' else .08)))
    if action=='resupply':
        reason = _resupply_block(game, maps, war, side)
        if reason:
            raise ValueError(reason)
        row = book['sides'][side]
        before_items = sum(row['items'].values())
        before_cash = balance(game, wallet(war, side))
        paid = replenish(game, maps, war, side)
        delivered = sum(row['items'].values()) - before_items
        net_cash = balance(game, wallet(war, side)) - before_cash
        if delivered <= 0 and net_cash <= 0:
            raise ValueError('本次未送达任何军需，本轮补给机会保留')
        message = f'府库拨付折值 {paid}，前线收到物资 {delivered} 件，灵石净变动 {net_cash:+d}。'
    else:
        if balance(game,wallet(war,side))<cost:raise ValueError('军需不足以派出侦察或劫粮队伍')
        burn(game,war,side,cost,'侦察军费' if action=='scout' else '劫粮军费')
        own=sum(weight(e) for e in entities(game,war,side));other=sum(weight(e) for e in entities(game,war,enemy))
        probability=min(.85,max(.2,.5+.2*(own-other)/max(1,own+other)))
        success=rng.random()<probability
        if action=='scout':
            if success:
                snapshot = current_roster(game, war, [enemy])
                book['intel'][side] = dict(value=supply.total(game,snapshot,enemy), round=turn,
                    need=need(game,snapshot,enemy), base=book['sides'][enemy]['location'],
                    turns=supply.turns(game,snapshot,enemy))
            message='侦察成功，获得敌方军需快照。' if success else '侦察失败，敌方军需仍不明。'
        elif action=='forage':
            amount=supply.raid(game,war,side,need(game,war,side)) if success else 0
            if not success:
                message = '劫粮失败，出击军费已经消耗。'
            elif amount:
                message = f'因粮于敌成功，缴获军需折值 {amount}。'
            else:
                message = f'劫粮队空手而归，未缴获军需，出击消耗 {cost} 灵石。'
        else:raise ValueError('未知军需策略')
    book['actions'][key]=turn
    return message


def begin_round(game,maps,war,rng,player_side=None,*,participating_player_side=None):
    initialize(game,maps,war)
    if 'sect_mobilization' in war or 'sect_mobilization_round' in war:
        current=war.get('sect_mobilization_round',{})
        if current.get('battle')!=war.get('battles',0):
            active=game.player.alive and game.player.world==war['world'] and game.player.faction_id==war.get('sect_mobilization_owner')
            pending=war.pop('sect_mobilization',{})
            war['sect_mobilization_round']={**(pending if active else {}),'battle':war.get('battles',0)}
    book=war['logistics']
    if player_side is not None:war['player_side']=player_side
    for side in SIDES:
        groups = requirements.refresh(game, war, side, participating_player_side=participating_player_side)
        if side!=player_side:
            if supply.turns(game,war,side)<2:replenish(game,maps,war,side)
            if groups and supply.turns(game,war,side)<1 and book['actions'].get(f'{side}:forage')!=book['round']:
                if balance(game,wallet(war,side))>=ceil(need(game,war,side)*.08):
                    strategy(game,maps,war,side,'forage',rng,participating_player_side=participating_player_side)
        required=need(game,war,side)
        row=book['sides'][side]
        row['reference_need']=required
        supply.purchase(game,maps,war,side,row['world'],row['location'],ceil(required*(.1 if row.get('cross_realm') and side=='attacker' else .2)))
        coverage=supply.consume_battle(game,war,side)
        book['sides'][side]['coverage']=coverage
        war['morale'][side]=max(0,war['morale'][side]-25*(1-coverage))
    book['round']+=1


def current_roster(game, war, sides):
    """Use live counts for quotes without changing the last battle's saved budget."""
    book=war.get('logistics')
    if not book or war.get('status')!='active':
        return war
    rows=dict(book['sides'])
    for side in sides:
        groups=requirements.refresh(game,war,side,persist=False)
        rows[side]=dict(rows[side],realm_groups={str(k):n for k,n in groups.items()})
    return dict(war,logistics=dict(book,sides=rows))


def public(game,war,player_side,*,maps=None):
    war=current_roster(game,war,[player_side] if player_side else SIDES)
    book=war.get('logistics');result={}
    for side in SIDES:
        row=(book or {}).get('sides',{}).get(side,{})
        visible=player_side is None or player_side==side
        intel=(book or {}).get('intel',{}).get(player_side,{}) if not visible else {}
        value=supply.total(game,war,side) if visible and book else None
        required=need(game,war,side)
        def label(world,location):
            return next((r['name'] for r in CONTENT_DOCUMENTS['maps.json']['worlds'].get(world,{}).get('locations',[]) if r['id']==location),location)
        route_world, base, distance = row.get('world'), row.get('location'), row.get('distance', 0)
        if (visible and maps and book and war.get('status') == 'active'
                and not war.get('strategic_war_id') and not war.get('outpost_id')):
            route_world, base, distance = front(game, maps, dict(war), side)
        result[side]=dict(known=visible,balance=value,
            snapshot=intel.get('value'),snapshot_round=intel.get('round'),round=(book or {}).get('round',0),
            snapshot_turns=intel.get('turns',intel.get('value',0)/max(1,intel.get('need',1))) if intel else None,
            snapshot_base=label(row.get('world'),intel.get('base')) if intel else None,
            turns=supply.turns(game,war,side) if value is not None and book else 0,
            factor=factor(war,side) if visible else None,
            base=label(route_world, base) if visible else None,
            stock_base=label(row.get('world'), row.get('location')) if visible else None,
            loss=supply.shipping_loss(row, distance) if visible else None,
            items=[dict(id=k,name=ITEM_CATALOG[k].name if k in ITEM_CATALOG else k,quantity=n,value=round(supply.price(game,row,k)*n)) for k,n in row.get('items',{}).items() if n] if visible else [],
            need=required if visible else None,
            coverage=row.get('coverage',1) if visible else None,
            realm_groups=dict(row.get('realm_groups', {})) if visible else {},
            purchased=row.get('purchased',0) if visible else None,destroyed=row.get('destroyed',0) if visible else None,
            distance=distance if visible else None)
    return result


def action_quotes(game,war,side,maps):
    if not side:return []
    war=current_roster(game,war,[side])
    book=war.get('logistics',{});required=need(game,war,side)
    cash=balance(game,wallet(war,side)) if book else 0
    rows=[]
    for action,name,ratio in [('deploy_half','半数动员',.5),('deploy_all','全员动员',1.)]:
        current=war.get('deployment',{}).get(side,1.)
        rows.append(dict(action=action,name=name,allowed=current!=ratio,reason='当前动员范围' if current==ratio else '',
                         description='调整原参战名册中的实际出战范围，同时改变战力、军需与劳动占用。'))
    for action,name,ratio in [('scout','侦察敌情',.03),('forage','因粮于敌',.08),('resupply','补充物资',0)]:
        cost=max(1,ceil(required*ratio)) if ratio else 0
        reason='本轮已执行' if book.get('actions',{}).get(f'{side}:{action}')==book.get('round',0) else ''
        if cost>cash:reason='前线灵石不足'
        if action in {'scout', 'forage'} and not requirements.groups(game, war, side):
            reason = '没有可派出的在役修士'
        if action == 'resupply' and book and not reason:
            reason = _resupply_block(game, maps, war, side)
        rows.append(dict(action=action,name=name,allowed=not reason,reason=reason,
            description=f'消耗前线灵石 {cost}；可能失败，每回合一次。' if cost else '从真实府库拨付至四回合目标，按距离扣损。'))
    return rows


def return_recalled_items(game, war, side):
    cargo=war.get('cargo_journeys',{}).get(side,{})
    items=cargo.get('recalled_items',{})
    if cargo.get('phase')=='home' and any(items.values()):
        owners=[e for e in entities(game,war,side) if e.id==war[f'{side}_id']]
        supply.deliver_items(game,war['world'],cargo['origin'],items,owners)


def _refund_shares(opening, contributions):
    """Divide once by original paid weights, with deterministic integer rounding."""
    paid = {key: value for key, value in contributions.items() if value > 0}
    total = sum(paid.values())
    if not total or not opening:
        return {}
    shares = {key: opening * value // total for key, value in paid.items()}
    order = sorted(paid, key=lambda key: (-(opening * paid[key] % total), key))
    for key in order[:opening - sum(shares.values())]:
        shares[key] += 1
    return shares


def refund(game, war, *, inherited=None):
    if war.get('outpost_id'):
        return  # Its original army must actually return before frontier refund.
    if not war.get('logistics') or war['logistics'].get('refunded'):return
    for side in SIDES:
        source=wallet(war,side);remaining=opening=balance(game,source)
        pool=entities(game,war,side);row=war['logistics']['sides'][side];contributions=row['contributions']
        if war.get('strategic_war_id') and war.get('campaign_phase')=='returning' and row.get('return_location'):
            paths=list(war.get('cargo_journeys',{}).values())+[r['cargo'] for r in war.get('reinforcements',[])]
            if all(c['phase']=='home' for c in paths):
                row['location']=row['return_location']
        supply.return_items(game,war,side,pool)
        owners = {entity.id: entity for entity in pool}
        if war.get('strategic_war_id') or war['kind'] != 'sect':
            # Recalled strategic funds have a separate return escrow.
            if 'recalled_items' in war.get('cargo_journeys', {}).get(side, {}):
                owners.pop(war[f'{side}_id'], None)
            contributions = {key: contributions.get(key, 0) for key in owners}
        for identity, amount in _refund_shares(opening, contributions).items():
            entity = owners.get(identity)
            reason = '停战退回未消耗军需'
            if entity is None and identity in (inherited or {}):
                from .occupancy import organization
                entity = organization(game, inherited[identity])
                reason = '合并承继原出资方剩余军费'
            if not amount or not entity or entity.extinct:
                continue
            register(game, depot.owner_kind(game, entity), entity.id, entity.world)
            transfer_value(game, source, depot.treasury(game, entity), amount, reason)
            remaining -= amount
        if remaining:
            burn(game, war, side, remaining, '解散或失去所属组织的战场辎重清算')
    war['logistics']['refunded']=True
