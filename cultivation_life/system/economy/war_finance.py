"""War reparations use existing faction cash and purchased goods."""
from .ledger import account, balance, transfer_value
from .organizations import register
from .state import ensure_state, ensure_regional_market
from .basket_trade import purchase
from .market_power import record_trade
from .local_market import quote
from ...rules import add_item


def war_account(game, kind, identity, world):
    ensure_state(game)
    entity = game.family if game.family and game.family.id == identity else game.sects.get(identity)
    if kind == 'sect' and entity:
        owner = 'family' if entity is game.family else 'sect'
        register(game, owner, identity, entity.world)
        return f'organization:{owner}:{identity}'
    key = f'war:{world}:{identity}'
    account(game, key)
    return key


def reparations(game, war, winner, loser, amount):
    source = war_account(game, war['kind'], loser, war['world'])
    destination = war_account(game, war['kind'], winner, war['world'])
    paid = min(amount, balance(game, source))
    transfer_value(game, source, destination, paid, '战败组织支付战争赔款')
    return paid


def _supply_plan(market, world, funds, stock):
    """Choose each eligible item once, subject to cash and free depot slots."""
    from ...content_registry import ITEM_CATALOG
    from . import depot
    slots = 3 if stock is None else min(3, 10000 - depot.occupied(stock))
    plan = []
    for item, row in market['commodities'].items():
        if len(plan) >= slots:
            break
        if item not in ITEM_CATALOG or not {'pill', 'equipment', 'artifact', 'weapon'}.intersection(ITEM_CATALOG[item].tags):
            continue
        if stock is not None and 'item:' + item not in depot.catalog(world):
            continue
        if row['stock'] < 1:
            continue
        bill = quote(row, 'buy', 1)
        if funds >= bill['total']:
            plan.append((item, bill))
            funds -= bill['total']
    return plan


def quoted_supplies(game, maps, world, receiver, funds):
    """Quote a defeated player's payment to the winner's local depot, read-only."""
    from . import depot
    from ..faction_geography import faction_site
    if not receiver or receiver.extinct or receiver.world != world or funds <= 0:
        return 0
    location = faction_site(receiver, persist=False)['id']
    key = f'{world}:{location}'
    market = game.economy_v2['markets'].get(key)
    if not market or market['last_year'] < game.player.age or market.get('goods_policy') != 4:
        # Lazy market settlement may change prices and balances. Never commit
        # that preparation just because the player inspected an offer.
        from copy import deepcopy
        preview = deepcopy(game)
        ensure_regional_market(preview, maps, world, location)
        market = preview.economy_v2['markets'][key]
    stock = depot.find(game, receiver) or {'stock': {}, 'requests': []}
    return sum(bill['total'] for _, bill in _supply_plan(market, world, funds, stock))


def supplies(game, maps, war, loser, receive, *, receiver=None):
    source = war_account(game, war['kind'], loser, war['world'])
    from . import depot
    from ..faction_geography import war_site
    # A defeated organization pays for delivery at the recipient's actual site.
    stock = None
    if receive and game.player.world == war['world']:
        location = war_site(maps, war)['id']
    elif receiver and not receiver.extinct and receiver.world == war['world']:
        stock = depot.ensure(game, receiver)
        location = stock['location']
    else:
        return []
    ensure_regional_market(game, maps, war['world'], location)
    market = game.economy_v2['markets'][f'{war["world"]}:{location}']
    supplied = []
    from ...content_registry import ITEM_CATALOG
    for item, bill in _supply_plan(market, war['world'], balance(game, source), stock):
        quantity, paid = purchase(game, market, source, item, 1, bill['total'], '战败方采购交付战争资材')
        if not quantity:
            continue
        market['war_income'] = market.get('war_income', 0) + paid
        record_trade(game, market, item, source, 'buy', quantity)
        if stock is None:
            add_item(game.player, item)
        else:
            key = 'item:' + item
            stock['stock'][key] = stock['stock'].get(key, 0) + 1
        supplied.append(ITEM_CATALOG[item].name)
    if stock is not None and supplied:
        depot.record(stock, game, '和约交付物资：' + '、'.join(supplied))
    return supplied
