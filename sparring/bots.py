from random import Random
from engine import MENU
from sparring.inventory_ai import POLICIES, allocate
from sparring.search import SEARCH, draft, planner

NAMES = dict(random="随机", greedy="高分贴边", fast="快熟优先", block="空间封锁")
ALL = dict(NAMES,hoard="高价满盘",**SEARCH)
ALL.update({k:v[0] for k,v in POLICIES.items()})
VALUE = sorted(range(len(MENU)),key=lambda k:-MENU[k].value)
FAST = sorted(VALUE,key=lambda k:MENU[k].time)

def make(name,seed):
    if name not in ALL:
        raise KeyError(name)
    rng = Random(seed)
    if name in POLICIES:
        bot = planner(POLICIES[name][1],rng)
        bot.draft = lambda v,b: allocate(v,b,name,rng)
        return bot
    def choose(v,b,legal):
        left = v.rules.rounds-v.tick-v.rules.extra
        if name == "random":
            mask = b.masks[rng.choice([k for k in v.plates[v.player] if legal & b.masks[k]])] & legal
            # Rejection sampling within the kind's full index range.
            full = b.masks[b.moves[mask.bit_length()-1].kind]
            lo = full.bit_length()-full.bit_count()
            while True:
                i = rng.randrange(lo,full.bit_length())
                if mask >> i & 1:
                    return b.moves[i]
        order = FAST if name=="fast" else VALUE
        k = next((k for k in order if MENU[k].time<=left and legal & b.masks[k]),
                 None)
        if k is None:
            k = next(k for k in order if legal & b.masks[k])
        choices = legal & b.masks[k]
        edge = choices.bit_length()-1
        if name!="block":
            return b.moves[edge]
        # Target the opponent's most valuable currently placeable kind.
        free = -1
        for _,m,end in v.grill:
            if end > v.tick + int(v.first!=v.player):
                free &= ~b.conflict[b.index[m]]
        other = b.legal(v.plates[1-v.player],free)
        if not other:
            return b.moves[edge]
        target = next(other & b.masks[j] for j in VALUE if other & b.masks[j])
        best = max(( (target & b.conflict[i]).bit_count(),i)
                   for i in indices(choices))
        return b.moves[best[1]]
    if name in SEARCH:
        choose = planner(name,rng)
    choose.draft = lambda v,b: draft(v,b,name,rng)
    return choose

def indices(mask):
    while mask:
        i = mask.bit_length()-1
        yield i
        mask ^= 1<<i


