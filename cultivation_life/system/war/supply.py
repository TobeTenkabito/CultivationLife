"""Physical military stock. Value is a projection, never an additional wallet."""
from dataclasses import dataclass, field
from math import ceil
from ...content_registry import ITEM_CATALOG, MARKET_GOODS
from ..economy import depot
from ..economy.ledger import account, balance, transfer_value
from ..economy.state import ensure_regional_market, reprice
from ..economy.local_market import quote
from . import requirements
from ..economy.deferred import frozen, market_change


def _shortages(game, war, side, market, turns):
    """Allocate each front item once, prioritizing the highest realm first."""
    row=war['logistics']['sides'][side]
    available=dict(row['items'])
    for group,quantity in sorted(requirements.physical(game,war,side).items(),key=lambda x:-int(x[0].split(':')[1])):
        missing=requirements.pieces(quantity*turns+row.get('demand_credit',{}).get(group,0))
        eligible=requirements.suitable(market,group)
        for item in eligible:
            held=min(missing,available.get(item,0))
            available[item]=available.get(item,0)-held;missing-=held
        if missing:
            yield eligible, missing


def order_plan(game,war,side,market,turns=4):
    orders = {}
    for eligible, missing in _shortages(game, war, side, market, turns):
        for item in eligible:
            product=market['commodities'][item]
            count=missing if frozen(game, market['world']) else min(missing,max(0,int(product['stock'])-orders.get(item,0)))
            if count:
                orders[item]=orders.get(item,0)+count;missing-=count
            if not missing:break
    return orders


def procurement_budget(game,war,side):
    row=war['logistics']['sides'][side]
    market=game.economy_v2['markets'][f"{row['world']}:{row['location']}"]
    orders=order_plan(game,war,side,market)
    total=sum(quote(market['commodities'][k],'buy',n)['total'] for k,n in orders.items())
    return max(0,total+requirements.energy(game,war,side)*4-balance(game,wallet(war,side)))


def wallet(war,side):
    return f'war-supply:{war["id"]}:{side}'


def category(item):
    tags=set(ITEM_CATALOG[item].tags) if item in ITEM_CATALOG else set()
    if tags & {'pill','healing','medicine','elixir'}:return 'medical'
    if tags & {'equipment','artifact','weapon'}:return 'arms'
    if tags & {'talisman','formation_material','material','herb'}:return 'material'
    return 'general'


def price(game,row,item):
    market=game.economy_v2['markets'].get(f"{row['world']}:{row['location']}",{})
    product=market.get('commodities',{}).get(item)
    if product:return max(1,float(product['price']))
    return max(1,next((g['price'] for g in MARKET_GOODS if g['kind']=='item' and g['content_id']==item),1))


def goods_value(game,row):
    return sum(price(game,row,k)*n for k,n in row.get('items',{}).items())


def total(game,war,side):
    row=war.get('logistics',{}).get('sides',{}).get(side)
    return round(goods_value(game,row)+balance(game,wallet(war,side))) if row else 0


def add_shipment(game,row,item,quantity,loss):
    lost=min(quantity,round(quantity*loss))
    row['items'][item]=row['items'].get(item,0)+quantity-lost
    value=price(game,row,item)*lost
    row['transport_loss']+=round(value)
    row['destroyed']+=round(value)
    return quantity-lost


def purchase(game,maps,war,side,world,location,budget,*,loss=0):
    ensure_regional_market(game,maps,world,location)
    market=game.economy_v2['markets'][f'{world}:{location}'];row=war['logistics']['sides'][side]
    budget=min(max(0,int(budget)),balance(game,wallet(war,side)))
    spent=0
    orders = order_plan(game,war,side,market)
    for item, wanted in orders.items():
        product=market['commodities'][item];low,high=0,min(1000000,wanted if frozen(game, world) else int(product['stock']),wanted)
        while low<high:
            mid=(low+high+1)//2
            if quote(product,'buy',mid)['total']<=budget-spent:low=mid
            else:high=mid-1
        if not low:continue
        bill=quote(product,'buy',low)
        transfer_value(game,wallet(war,side),f'market:{market["id"]}',bill['total'],'军队采购真实战备商品')
        transfer_value(game,f'market:{market["id"]}',f'operator:{market["id"]}',bill['fee'],'军需商品交易手续费')
        if not market_change(game,market,item,-low,gross=bill['gross'],fee=bill['fee']):
            product['stock']-=low;product['volume']+=low
            market['turnover']+=bill['gross'];market['fees']+=bill['fee']
            market['war_income']=market.get('war_income',0)+bill['total']
            from ..economy.market_power import record_trade
            record_trade(game,market,item,wallet(war,side),'buy',low)
            reprice(game,market,product)
        add_shipment(game,row,item,low,loss)
        row['purchased']+=bill['total'];spent+=bill['total']
    return spent


def turns(game,war,side):
    row=war['logistics']['sides'][side]
    market=game.economy_v2['markets'][f"{row['world']}:{row['location']}"]
    return requirements.turns(game,war,side,market,row,balance(game,wallet(war,side)))


def consume_battle(game,war,side):
    row=war['logistics']['sides'][side]
    market=game.economy_v2['markets'][f"{row['world']}:{row['location']}"]
    credits=row.setdefault('demand_credit',{})
    coverage=[];removed={};value=0
    for group, quantity in sorted(requirements.physical(game,war,side).items(),key=lambda x:-int(x[0].split(':')[1])):
        demand=round(quantity+credits.get(group,0.),9)
        wanted=requirements.pieces(demand)
        # Whole pieces paid ahead cover the fraction of the next battle.
        credits[group]=demand-wanted
        missing=wanted
        for item in requirements.suitable(market,group):
            count=min(missing,row['items'].get(item,0))
            if count:
                row['items'][item]-=count
                removed[item]=removed.get(item,0)+count
                value+=price(game,row,item)*count
                missing-=count
            if not missing:break
        if missing:
            credits[group]=0.  # Unmet needs never count as a prepaid asset.
        coverage.append((wanted-missing)/wanted if wanted else 1.)
    required=requirements.energy(game,war,side)
    paid=consume(game,war,side,required,'会战阵法能源',cash_only=True)
    coverage.append(paid/required)
    row['spent']+=round(value);row['destroyed']+=round(value)
    for item, count in removed.items():
        row['consumed_items'][item]=row['consumed_items'].get(item,0)+count
    # Each purpose matters; an excess of repair goods cannot replace medicine.
    return min(coverage)


def shipping_loss(row, distance):
    return min(.7, .02 + distance * .003 + (.2 if row.get('cross_realm') else 0))


@dataclass
class DepotOffer:
    stock: dict
    loss: float
    weight: int
    budget: float | None = None
    shipments: dict = field(default_factory=dict)

    def capacity(self, item, unit):
        prior = self.shipments.get(item, 0)
        limit = self.stock['stock'].get('item:' + item, 0) - prior
        if self.budget is not None:
            limit = min(limit, int(self.budget / unit))
        return self.delivered(prior, limit)

    def delivered(self, prior, count):
        # Adjacent grades can use the same item. Round once per depot shipment.
        return count - round((prior + count) * self.loss) + round(prior * self.loss)

    def allocate(self, item, unit, needed):
        prior = self.shipments.get(item, 0)
        low, high = 1, self.stock['stock']['item:' + item] - prior
        while low < high:
            mid = (low + high) // 2
            if self.delivered(prior, mid) >= needed:
                high = mid
            else:
                low = mid + 1
        self.shipments[item] = prior + low
        if self.budget is not None:
            self.budget -= unit * low


def plan_shipments(game, war, side, offers):
    """Allocate whole delivered pieces. Only the local quotes are changed."""
    if not offers:
        return
    row = war['logistics']['sides'][side]
    market = game.economy_v2['markets'][f"{row['world']}:{row['location']}"]
    for eligible, missing in _shortages(game, war, side, market, 4):
        for item in eligible:
            if item not in ITEM_CATALOG:
                continue
            unit = price(game, row, item)
            pool = [offer for offer in offers if offer.capacity(item, unit) > 0]
            while missing and pool:
                total = sum(offer.weight for offer in pool)
                target = missing
                for offer in pool:
                    share = ceil(target * offer.weight / total)
                    count = min(missing, share, offer.capacity(item, unit))
                    if count:
                        offer.allocate(item, unit, count)
                        missing -= count
                pool = [offer for offer in pool if offer.capacity(item, unit) > 0]
            if not missing:
                break


def depot_plan(game, war, side, stock, amount, loss):
    """Explicit mobilisation budgets (including expeditions) remain hard caps."""
    if not stock or amount <= 0:
        return {}
    offer = DepotOffer(stock, loss, 1, amount)
    plan_shipments(game, war, side, [offer])
    return offer.shipments


def dispatch(game, row, stock, shipments, loss):
    value = 0
    for item, quantity in shipments.items():
        stock['stock']['item:' + item] -= quantity
        add_shipment(game, row, item, quantity, loss)
        value += price(game, row, item) * quantity
        depot.record(stock,game,f'调拨前线：{ITEM_CATALOG[item].name} ×{quantity}，运输损耗按距离结算')
    return value


def mobilize(game,maps,war,side,entity,amount,distance,*,cash_only=False):
    row=war['logistics']['sides'][side];stock=depot.find(game,entity)
    loss = shipping_loss(row, distance)
    value=0
    if not cash_only and stock and not frozen(game, entity.world):
        shipments = depot_plan(game, war, side, stock, amount, loss)
        value = dispatch(game, row, stock, shipments, loss)
    desired=max(0,int(amount-value))
    cash=desired if frozen(game, entity.world) else min(desired,balance(game,depot.treasury(game,entity)))
    transfer_value(game,depot.treasury(game,entity),wallet(war,side),cash,'势力筹备战争采购金与灵石能源')
    if cash:
        purchase(game,maps,war,side,entity.world,entity.location_id,int(cash*.8),loss=loss)
    return round(value)+cash


def take_items(game,row,value):
    removed={};remaining=max(0,float(value));paid=0.
    for item in sorted(row['items'],key=lambda k:price(game,row,k)):
        count=row['items'][item]
        if not count or remaining<=0:continue
        unit=price(game,row,item)
        n=min(count,max(1,ceil(remaining/unit)))
        row['items'][item]-=n;removed[item]=n
        paid+=unit*n;remaining-=unit*n
    return removed,paid


def consume(game,war,side,amount,reason,*,cash_only=False):
    row=war['logistics']['sides'][side];amount=max(0,int(amount))
    # Stones power arrays, but cannot replace all medicines, arms and supplies.
    removed,goods=( {},0) if cash_only else take_items(game,row,amount*.75)
    cash=min(balance(game,wallet(war,side)),amount if cash_only else max(0,int(amount-min(amount,goods))),
             amount if cash_only else ceil(amount*.25))
    sink=f'war-consumed-stones:{row["world"]}';account(game,sink)
    transfer_value(game,wallet(war,side),sink,cash,reason+'：灵石能源实际耗尽')
    actual=round(goods)+cash
    row['spent']+=actual;row['destroyed']+=actual
    row['consumed_items']={k:row.get('consumed_items',{}).get(k,0)+n for k,n in removed.items()} | {
        k:n for k,n in row.get('consumed_items',{}).items() if k not in removed}
    return min(amount,actual)


def raid(game,war,side,value):
    enemy='defender' if side=='attacker' else 'attacker'
    source=war['logistics']['sides'][enemy];target=war['logistics']['sides'][side]
    removed,lost=take_items(game,source,value)
    received=0
    for item,count in removed.items():
        kept=int(count*.6)
        target['items'][item]=target['items'].get(item,0)+kept
        received+=price(game,target,item)*kept
        source['destroyed']+=round(price(game,source,item)*(count-kept))
    # Cash is physical spirit stones: stolen portion transfers, the rest shatters.
    cash=min(balance(game,wallet(war,enemy)),max(0,int(value-lost)))
    kept=int(cash*.6)
    transfer_value(game,wallet(war,enemy),wallet(war,side),kept,'因粮于敌：缴获原军需灵石')
    source['captured_loss']=source.get('captured_loss',0)+round(received)+kept
    consume(game,war,enemy,cash-kept,'劫粮中损毁',cash_only=True)
    return round(received)+kept


def return_items(game,war,side,entities):
    row=war['logistics']['sides'][side]
    return deliver_items(game,row['world'],row['location'],row['items'],entities)


def deliver_items(game,world,location,items,entities):
    received=0
    # Keep goods at their actual battlefield. Returning money is not permission
    # to teleport stock to a former headquarters.
    owner=next((e for e in entities if e.world==world and e.location_id==location),None)
    if owner and frozen(game, owner.world):
        from ..economy.deferred import append
        for item,n in items.items():
            if n:
                append(game,owner.world,'depot',owner=owner.id,owner_kind=depot.owner_kind(game,owner),item=item,quantity=n)
                items[item]=0
                received+=n
        return received
    if owner:
        stock=depot.ensure(game,owner)
        for item,n in items.items():
            room=max(0,10000-depot.occupied(stock))
            retained=min(n,room)
            if retained:
                stock['stock']['item:'+item]=stock['stock'].get('item:'+item,0)+retained
                items[item]-=retained
                received+=retained
        if received:
            depot.record(stock,game,'停战接收本地未消耗军需；异地物资未遥移')
    # Unreturned goods remain in the original war pool as demobilized stores.
    return received
