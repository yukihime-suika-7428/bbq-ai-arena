"""Limited-width lookahead over actual alternating turns and timed releases."""
from engine import MENU, AREA

SEARCH = dict(chef="配餐推演",roll="五轮推演", beam="四轮束搜", minimax="三轮极小极大")
VALUE = [f.value for f in MENU]
TIME = [f.time for f in MENU]
ORDER = sorted(range(len(MENU)),key=VALUE.__getitem__,reverse=True)

def draft(v,b,name,rng):
    if name=="chef":
        return plan_plate(v,b,rng)
    stock = list(v.stocks[v.player])
    picks = []
    for slot in range(6):
        available = [k for k in ORDER if stock[k]]
        if not available:
            break
        left = v.rules.rounds-v.tick-slot-v.rules.extra
        def merit(k):
            if name=="fast":
                return -TIME[k]+VALUE[k]/100
            value = VALUE[k] if TIME[k]<=left else 0
            if name=="hoard":
                return value
            # Prefer a mix of valuable pieces and small gap fillers.
            return value - .19*AREA[k]*TIME[k] - 11*picks.count(k) - (
                21 if slot>=4 and AREA[k]>10 else 0)
        k = rng.choice(available) if name=="random" else max(available,key=merit)
        picks.append(k)
        if stock[k]>0:
            stock[k]-=1
    return picks

def planner(name,rng):
    depth = dict(chef=5,roll=5,beam=4,minimax=3)[name]

    def choose(v,b,legal):
        me = v.player
        span = min(depth,v.rules.rounds-v.tick+1)
        order = []
        masks = [-1]*span
        for _,m,end in v.grill:
            keep = ~b.conflict[b.index[m]]
            for d in range(min(span,end-v.tick)):
                masks[d] &= keep
        for d in range(span):
            first = v.first ^ int(v.rules.alternate and d%2)
            for p in (first,1-first):
                if d or order or p==me:
                    order.append((d,p))
        # A forecast, not access to the next sealed order. At the default
        # wait of 3 each player can refill at most once within our horizon.
        future = [(),()]
        for p in range(2):
            if v.stocks and (v.refill[p] or len(v.plates[p])+v.rules.wait<span):
                due = v.refill[p] or v.tick+len(v.plates[p])+v.rules.wait
                future[p] = tuple(draft(v._replace(player=p,tick=due),b,"greedy",rng))
        start = (v.plates,v.refill,masks,0)
        def options(state,idx,width):
            plates,due,free,_ = state
            d,p = order[idx]
            hand = future[p] if due[p]==v.tick+d else plates[p]
            allowed = free[d]
            left = v.rules.rounds-v.tick-d-v.rules.extra
            kinds = [k for k in ORDER if k in hand and allowed & b.masks[k]]
            if not kinds:
                return [None]
            timely = [k for k in kinds if TIME[k]<=left]
            kinds = timely or kinds
            bits = allowed & b.masks[kinds[0]]
            edge = bits.bit_length()-1
            if width==1:
                return [edge]
            center = (bits & -bits).bit_length()-1
            out = [edge]
            if center!=edge:
                out.append(center)
            if len(kinds)>1:
                out.append((allowed & b.masks[kinds[1]]).bit_length()-1)
            if width>3:
                # Probe intermediate distances and a second orientation.
                lo = rng.randint(center,edge)
                out.append((bits>>lo & -(bits>>lo)).bit_length()-1+lo)
                out.append((bits ^ 1<<edge).bit_length()-1 if center!=edge else edge)
                if len(kinds)>2:
                    out.append((allowed & b.masks[kinds[2]]).bit_length()-1)
            return list(dict.fromkeys(out))[:width]

        def step(state,idx,i):
            plates,due,free,score = state
            d,p = order[idx]
            tick = v.tick+d
            sign = 1 if p==me else -1
            if due[p]==tick:
                plates = list(plates)
                plates[p] = future[p]
                due = list(due)
                due[p] = 0
            if i is None:
                loss = 11 if plates[p] and tick+2<=v.rules.rounds else 0
                return plates,due,free,score-sign*loss
            k = b.moves[i].kind
            hand = list(plates[p])
            hand.remove(k)
            hands = list(plates)
            hands[p] = hand
            if not hand:
                due = list(due)
                due[p] = tick+v.rules.wait+1
            end = d+TIME[k]+v.rules.extra
            nxt = free.copy()
            keep = ~b.conflict[i]
            for j in range(d,min(span,end)):
                nxt[j] &= keep
            # Already committed meat cannot be displaced; count it only
            # if it will score before closing. Earlier gains break ties.
            gain = VALUE[k]*(1-.035*d) if v.tick+end<=v.rules.rounds else 0
            return hands,due,nxt,score+sign*gain

        roots = options(start,0,6)
        if len(roots)==1:
            return b.moves[roots[0]]
        if name=="minimax":
            def solve(s,idx,alpha,beta):
                if idx==len(order):
                    return s[-1]
                maximize = order[idx][1]==me
                best = -1e9 if maximize else 1e9
                for i in options(s,idx,3):
                    value = solve(step(s,idx,i),idx+1,alpha,beta)
                    if maximize:
                        best = max(best,value)
                        alpha = max(alpha,best)
                    else:
                        best = min(best,value)
                        beta = min(beta,best)
                    if alpha>=beta:
                        break
                return best
            best,choice = -1e9,roots[0]
            for i in roots:
                value = solve(step(start,0,i),1,best,1e9)
                if value>best:
                    best,choice = value,i
        else:
            paths = [(step(start,0,i),i) for i in roots]
            for idx,(_,p) in enumerate(order[1:],1):
                width = 3 if name=="beam" and p==me else 1
                paths = [(step(s,idx,i),root) for s,root in paths
                         for i in options(s,idx,width)]
                if name=="beam":
                    paths.sort(key=lambda x:-x[0][-1])
                    paths = paths[:4]
            choice = max(paths,key=lambda x:x[0][-1])[1]
        return b.moves[choice]
    return choose



def plan_plate(v,b,rng,candidates=(),terminal=None):
    """Try several menus against the known hand or a predicted sealed refill."""
    p = v.player
    q = 1-p
    default = draft(v,b,"greedy",rng)
    if not default:
        return []
    menus = [default,draft(v,b,"hoard",rng)]
    for cost in (.08,.15,.25,.32):
        hand = []
        for slot in range(len(default)):
            viable = [k for k in ORDER if v.stocks[p][k]<0 or hand.count(k)<v.stocks[p][k]]
            def utility(k):
                timely = TIME[k]+slot+v.tick+v.rules.extra<=v.rules.rounds
                return VALUE[k]*timely-cost*AREA[k]*TIME[k]-6*hand.count(k)
            hand.append(max(viable,key=utility))
        menus.append(hand)
    menus.extend(candidates)
    opponent = v.plates[q] or draft(v._replace(player=q),b,"greedy",rng)
    def evaluate(menu):
        hands = [None,None]
        hands[p],hands[q] = list(menu),list(opponent)
        active = [(b.index[m],end) for _,m,end in v.grill]
        score = 0
        duration = 8
        for t in range(v.tick,min(v.tick+8,v.rules.rounds+1)):
            free = -1
            for i,end in active:
                if end>t:
                    free &= ~b.conflict[i]
            first = (t-1)%2 if v.rules.alternate else 0
            for who in (first,1-first):
                if t<v.refill[who] or not hands[who]:
                    continue
                for k in ORDER:
                    if k not in hands[who] or not free & b.masks[k]:
                        continue
                    i = (free & b.masks[k]).bit_length()-1
                    free &= ~b.conflict[i]
                    hands[who].remove(k)
                    end = t+TIME[k]+v.rules.extra
                    active.append((i,end))
                    if end<=v.rules.rounds:
                        score += VALUE[k]*(1 if who==p else -.45)
                    if who==p and not hands[p]:
                        duration = t-v.tick+1
                        if terminal is None:
                            score += 22*min(7+v.tick-t,v.rules.rounds-t)
                    break
        if terminal:
            score += terminal(menu,duration+len(hands[p]))
            score += .8*sum(VALUE[k] for k in hands[p] if v.tick+duration+TIME[k]<=v.rules.rounds)
        return score
    return max(menus,key=evaluate)
