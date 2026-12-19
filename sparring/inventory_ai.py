"""Full-match menu allocation. All policies replan after each cleared plate."""
from math import ceil
from engine import AREA
from sparring.search import ORDER, VALUE, TIME, draft, plan_plate

POLICIES = {
    "pace": ("均衡分盘", "minimax"),
    "reserve": ("尾盘预留", "minimax"),
    "budget": ("滚动估值", "minimax"),
    "budget5": ("滚动五轮", "roll"),
}
HEAT = [a*t for a,t in zip(AREA,TIME)]

def horizon(v):
    # Expected remaining placement slots, including this plate. A full plate
    # typically takes 6 actions, 3 refill ticks and ~1-2 blocked ticks.
    left = v.rules.rounds-v.tick-v.rules.extra
    cycle = 6+v.rules.wait+1.5
    return max(1,round(6*(left-1)/cycle))

def forecast(stock,slots):
    """Optimistic tail value when committing to the best remaining units."""
    total = 0
    for k in ORDER:
        n = min(slots,stock[k])
        total += n*VALUE[k]
        slots -= n
        if not slots:
            break
    return total

def spread(stock,slots):
    # Take the most valuable horizon-sized subset, distributing heavy
    # pieces across future plates via a least-loaded schedule.
    bins = [[] for _ in range(max(1,ceil(slots/6)))]
    loads = [0]*len(bins)
    units = [k for k in ORDER for _ in range(stock[k])][:6*len(bins)]
    for k in sorted(units,key=lambda j:-HEAT[j]):
        j = min((i for i,h in enumerate(bins) if len(h)<6),
                key=lambda i:loads[i]+40*bins[i].count(k))
        bins[j].append(k)
        loads[j] += HEAT[k]
    full = [h for h in bins if len(h)==min(6,sum(stock))]
    # A custom short supply may be too sparse to fill any scheduled plate.
    return full or [units[:6]]

def pack(stock,slots,penalty,hold=False):
    # Protect high-value, quick-cooking units for the last two plates.
    reserve = [0]*len(stock)
    if hold and slots>12:
        free = min(12,max(0,sum(stock)-6))
        for k in ORDER:
            if TIME[k]<=5:
                reserve[k] = min(stock[k],free,4)
                free -= reserve[k]
    hand = []
    for _ in range(min(6,sum(stock))):
        def merit(k):
            planned = stock[k]*6/max(6,slots)
            return (VALUE[k]-penalty*HEAT[k]-13*hand.count(k)
                    -10*max(0,hand.count(k)+1-planned))
        hand.append(max((k for k in ORDER if stock[k]-reserve[k]>hand.count(k)),key=merit))
    return hand

def allocate(v,b,name,rng,*,flat=False):
    stock = v.stocks[v.player]
    if -1 in stock:
        return draft(v,b,"chef",rng)
    slots = horizon(v)
    left = v.rules.rounds-v.tick-v.rules.extra
    if not sum(stock):
        return []
    if left<=10:
        # Keep the terminal plate feasible for a sequence of six placements.
        hand = []
        for i in range(min(6,sum(stock))):
            hand.append(max((k for k in ORDER if stock[k]>hand.count(k)),
                            key=lambda k:(TIME[k]+i<=left,VALUE[k]-5*hand.count(k))))
        return hand
    if name=="reserve":
        return pack(stock,slots,.14,True)
    menus = spread(stock,slots)
    if name=="pace":
        return max(menus,key=lambda h:sum(VALUE[k] for k in h))
    # Compare candidate schedules using a short board simulation and a
    # remaining-inventory value. Include rapid and high-value alternatives.
    candidates = [menus[0],max(menus,key=lambda h:sum(VALUE[k] for k in h))]
    candidates.extend(pack(stock,slots,c) for c in (.04,.16,.29))
    def terminal(hand,duration):
        remaining = [n-hand.count(k) for k,n in enumerate(stock)]
        future = max(0,round((left-duration-v.rules.wait-1)*6/(7.5+v.rules.wait)))
        # Ablation: approximate each future placement by a constant value.
        return 40*future if flat else forecast(remaining,future)
    return plan_plate(v,b,rng,candidates,terminal)

