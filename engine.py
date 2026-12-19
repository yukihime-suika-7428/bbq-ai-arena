"""Deterministic shared grill. All distances in collision tests use half units."""
from dataclasses import dataclass, asdict
from functools import lru_cache
from math import pi
from random import Random
from typing import NamedTuple
import os
from menus import PROFILES

class Food(NamedTuple):
    name: str
    w: int
    h: int  # zero for circles, w is then radius
    time: int
    value: int

# Geometry and cooking time are shared by every menu.
SPECS = (("五花肉",2,4,3), ("牛排",4,5,6), ("牛肉粒",1,0,2),
         ("肉饼",2,0,4), ("培根",1,6,3), ("厚切牛肉",3,4,8),
         ("羊排",3,5,5), ("鸡腿排",3,3,4), ("猪颈肉",2,5,4),
         ("牛舌",2,3,2), ("肋条",2,6,6), ("和牛",4,4,9))
# Load before importing bots so their value rankings match the referee.
PROFILE = "speedtrade"
PRICES, QUOTAS = PROFILES[PROFILE]
MENU = tuple(Food(*spec,v) for spec,v in zip(SPECS,PRICES,strict=True))

def inventory(seed,mode):
    if mode == "open":
        return (-1,)*len(MENU)
    if mode != "limited":
        raise ValueError(mode)
    rng = Random(seed)
    return tuple(n+rng.randint(-3,3) for n in QUOTAS)

AREA = [f.w*f.h if f.h else pi*f.w**2 for f in MENU]

@dataclass(frozen=True)
class Rules:
    radius: int = 8
    rounds: int = 200
    wait: int = 3
    alternate: bool = True
    extra: int = 0
    pool: str = "limited"

class Move(NamedTuple):
    kind: int
    x: int
    y: int
    turn: int = 0

def shape(m):
    _,w,h,_,_ = MENU[m.kind]
    return (h,w) if m.turn else (w,h)

def inside(m,r):
    a,b = shape(m)
    if b:
        return (2*abs(m.x)+a)**2 + (2*abs(m.y)+b)**2 <= 4*r*r
    return a <= r and m.x*m.x+m.y*m.y <= (r-a)**2

def overlap(s,t,x,y):
    a,b = s
    c,d = t
    x,y = 2*abs(x),2*abs(y)
    if b and d:
        return x<a+c and y<b+d
    if not b and not d:
        return x*x+y*y < 4*(a+c)**2
    if not b:
        a,b,c = c,d,a
    return max(0,x-a)**2+max(0,y-b)**2 < 4*c*c

@lru_cache(None)
def offsets(s,t):
    return [(x,y) for x in range(-6,7) for y in range(-6,7)
            if overlap(s,t,x,y)]

class Board:
    """A bit per in-bounds move. Higher bits are farther from the center."""
    def __init__(self,r):
        self.masks = [0]*len(MENU)
        self.moves = []
        layers = {}
        for k,f in enumerate(MENU):
            group = [Move(k,x,y,t) for t in range(1+bool(f.h and f.w!=f.h))
                     for x in range(-r,r+1) for y in range(-r,r+1)
                     if inside(Move(k,x,y,t),r)]
            for m in sorted(group,key=lambda m:m.x**2+m.y**2):
                bit = 1<<len(self.moves)
                self.masks[k] |= bit
                layers.setdefault(shape(m),{})[m.x,m.y] = bit
                self.moves.append(m)
        self.index = {m:i for i,m in enumerate(self.moves)}
        self.conflict = []
        for m in self.moves:
            mask = 0
            for s,layer in layers.items():
                for x,y in offsets(shape(m),s):
                    mask |= layer.get((m.x+x,m.y+y),0)
            self.conflict.append(mask)

    def legal(self,plate,free):
        mask = 0
        for k in plate:
            mask |= self.masks[k]
        return mask & free

board_for = lru_cache(None)(Board)

def supply(seed,n):
    rng = Random(seed)
    return [(rng.choice((0,2,4)),rng.choice((1,3,5)),*rng.choices(range(6),k=4))
            for _ in range(n)]

class View(NamedTuple):
    rules: Rules
    tick: int
    player: int
    plates: tuple
    scores: tuple
    grill: tuple  # (owner, Move, ready tick)
    refill: tuple
    first: int
    stocks: tuple = ()

def validate_plate(picks,stock):
    picks = tuple(picks)
    size = 6 if -1 in stock else min(6,sum(stock))
    if len(picks)!=size or any(type(k)!=int or not 0<=k<len(MENU) for k in picks):
        raise ValueError(f"bad plate: {picks}")
    if any(stock[k]>=0 and picks.count(k)>stock[k] for k in set(picks)):
        raise ValueError(f"overdrawn stock: {picks}")
    return picks

def play(players,seed,rules=Rules(),record=False):
    b = board_for(rules.radius)
    classic = rules.pool=="classic"
    deck = supply(seed,rules.rounds//6+2) if classic else None
    initial = () if classic else inventory(seed,rules.pool)
    stocks = [list(initial),list(initial)]
    taken = [[0]*len(MENU) for _ in range(2)]
    orders_with = [[0]*len(MENU) for _ in range(2)]
    eaten = [[0]*len(MENU) for _ in range(2)]
    def observe(p):
        return View(rules,tick,p,tuple(map(tuple,hands)),tuple(score),
                    tuple((q,b.moves[i],end) for q,i,end in grill),tuple(refill),first,
                    tuple(map(tuple,stocks)) if initial else ())
    hands = [[],[]]
    refill = [1,1]
    counts = [0,0]
    score = [0,0]
    blocked = [0,0]
    streak = [0,0]
    longest = [0,0]
    grill,frames = [],[]
    area = 0
    for tick in range(1,rules.rounds+1):
        first = (tick-1)%2 if rules.alternate else 0
        free = -1
        cooked,live,events = [],[],[]
        for p,i,end in grill:
            m = b.moves[i]
            if end == tick:
                score[p] += MENU[m.kind].value
                cooked.append((p,m.kind))
                eaten[p][m.kind] += 1
            else:
                live.append((p,i,end))
                free &= ~b.conflict[i]
        grill = live
        # Seal both orders before revealing or debiting either of them.
        orders = {}
        for p in range(2):
            if refill[p] == tick:
                orders[p] = deck[counts[p]] if classic else validate_plate(
                    players[p].draft(observe(p),b),stocks[p])
        for p,order in orders.items():
            hands[p] = list(order)
            counts[p] += 1
            refill[p] = 0
            for k in set(order):
                orders_with[p][k] += 1
            for k in order:
                taken[p][k] += 1
                if initial and stocks[p][k]>0:
                    stocks[p][k] -= 1
        for p in (first,1-first):
            legal = b.legal(hands[p],free)
            if legal:
                view = observe(p)
                move = players[p](view,b,legal)
                i = b.index.get(move)
                if i is None or not (legal >> i & 1):
                    raise ValueError(f"illegal move at {tick} by {p}: {move}")
                m = b.moves[i]
                hands[p].remove(m.kind)
                grill.append((p,i,tick+MENU[m.kind].time+rules.extra))
                free &= ~b.conflict[i]
                if not hands[p]:
                    refill[p] = tick+rules.wait+1
                events.append((p,"place",m))
            elif hands[p]:
                blocked[p] += 1
                streak[p] += 1
                longest[p] = max(longest[p],streak[p])
                events.append((p,"blocked",None))
                continue
            else:
                events.append((p,"wait",None))
            streak[p] = 0
        area += sum(AREA[b.moves[i].kind] for _,i,_ in grill)
        if record:
            frames.append(dict(t=tick,score=score.copy(),hands=[h.copy() for h in hands],
                stocks=[s.copy() for s in stocks],orders=orders,
                refill=refill.copy(),events=events,cooked=cooked,
                grill=[(q,b.moves[i],end) for q,i,end in grill]))
    return dict(profile=PROFILE,seed=seed,taken=taken,orders_with=orders_with,eaten=eaten,plates=counts,initial=initial,rules=asdict(rules),score=score,blocked=blocked,longest=longest,
                occupancy=area/(rules.rounds*pi*rules.radius**2),frames=frames)

