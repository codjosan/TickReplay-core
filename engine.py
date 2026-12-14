"""Integer concentrated-liquidity ledger for a bounded synthetic tick grid."""
from bisect import bisect_left, bisect_right, insort
from dataclasses import dataclass, field
from functools import lru_cache
from math import isqrt

Q96 = 1 << 96
Q128 = 1 << 128
MIN_TICK = -1024
MAX_TICK = 1024
FEE = 3000
MILLION = 1_000_000


def ceildiv(a, b):
    return -(-a // b)


@lru_cache(maxsize=2049)
def sqrt_price(tick):
    if not MIN_TICK <= tick <= MAX_TICK:
        raise ValueError("tick outside supported range")
    a, b = (10001, 10000) if tick >= 0 else (10000, 10001)
    n = Q96**2 * a**abs(tick)
    d = b**abs(tick)
    root = isqrt(n // d)
    return root + (root*root*d < n)


def tick_at(price):
    lo, hi = MIN_TICK, MAX_TICK
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sqrt_price(mid) <= price:
            lo = mid
        else:
            hi = mid - 1
    return lo


def amounts(liquidity, a, b, upward):
    """Token0 and token1 magnitudes between ordered prices."""
    divide = ceildiv if upward else intdiv
    return (divide(liquidity*(b-a)*Q96, a*b),
            divide(liquidity*(b-a), Q96))


def intdiv(a, b):
    return a // b


@dataclass
class Tick:
    gross: int = 0
    net: int = 0
    outside: list = field(default_factory=lambda: [0, 0])


@dataclass
class Position:
    lo: int
    hi: int
    liquidity: int = 0
    last: list = field(default_factory=lambda: [0, 0])
    earned_q128: list = field(default_factory=lambda: [0, 0])
    collected: list = field(default_factory=lambda: [0, 0])


class Pool:
    def __init__(self):
        self.price = Q96
        self.tick = 0
        self.liquidity = 0
        self.keys = []
        self.ticks = {}
        self.positions = {}
        self.growth = [0, 0]
        self.fees = [0, 0]
        self.dust_q128 = [0, 0]
        self.crossings = 0

    def inside(self, p):
        def below(k, token):
            outside = self.ticks[k].outside[token]
            return outside if self.tick >= k else self.growth[token] - outside
        return [below(p.hi, i) - below(p.lo, i) for i in range(2)]

    def checkpoint(self, p):
        if p.liquidity:
            now = self.inside(p)
            for i in range(2):
                p.earned_q128[i] += p.liquidity * (now[i] - p.last[i])
            p.last = now

    def modify(self, owner, lo, hi, delta):
        if not MIN_TICK <= lo < hi <= MAX_TICK or not delta:
            raise ValueError("invalid liquidity range or size")
        p = self.positions.get(owner)
        if p is None:
            if delta < 0:
                raise ValueError("unknown position")
            p = Position(lo, hi)
            self.positions[owner] = p
        if (p.lo,p.hi) != (lo,hi) or p.liquidity + delta < 0:
            raise ValueError("invalid position update")
        self.checkpoint(p)
        for k, sign in ((lo,1),(hi,-1)):
            if k not in self.ticks:
                self.ticks[k] = Tick(outside=self.growth.copy() if k <= self.tick else [0,0])
                insort(self.keys,k)
            t = self.ticks[k]
            t.net += sign*delta
            t.gross += delta
            if not t.gross:
                del self.ticks[k]
                self.keys.pop(bisect_left(self.keys,k))
        p.liquidity += delta
        if lo <= self.tick < hi:
            self.liquidity += delta
        if p.liquidity:
            p.last = self.inside(p)

    def inventory(self, p):
        lo, hi = sqrt_price(p.lo), sqrt_price(p.hi)
        mid = max(lo,min(hi,self.price))
        return amounts(p.liquidity,mid,hi,False)[0], amounts(p.liquidity,lo,mid,False)[1]

    def earned(self, p):
        now = self.inside(p) if p.liquidity else p.last
        return [p.earned_q128[i]+p.liquidity*(now[i]-p.last[i]) for i in range(2)]

    def collect(self, owner):
        if owner not in self.positions:
            raise ValueError("unknown position")
        p = self.positions[owner]
        self.checkpoint(p)
        cumulative = [v//Q128 for v in p.earned_q128]
        payout = [v-c for v,c in zip(cumulative,p.collected)]
        p.collected = cumulative
        return payout

    def swap(self, token, budget, limit_tick, observe=None):
        limit = sqrt_price(limit_tick)
        if token not in (0,1) or budget <= 0:
            raise ValueError("invalid swap")
        if (token == 0 and limit > self.price) or (token == 1 and limit < self.price):
            raise ValueError("wrong direction")
        remaining = budget
        output = 0
        while remaining and self.price != limit:
            index = bisect_right(self.keys,self.tick)
            k = (self.keys[index-1] if index else None) if token == 0 else (
                self.keys[index] if index < len(self.keys) else None)
            boundary = sqrt_price(k) if k is not None else limit
            target = max(limit,boundary) if token == 0 else min(limit,boundary)
            L = self.liquidity
            old = self.price
            net = remaining*(MILLION-FEE)//MILLION
            ordered = sorted((target,old))
            required = amounts(L,*ordered,True)[token]
            if net >= required:
                end = target
                fee = ceildiv(required*FEE,MILLION-FEE)
            else:
                end = (ceildiv(L*Q96*old,L*Q96+net*old) if token == 0
                       else old + net*Q96//L)
                required = amounts(L,*sorted((old,end)),True)[token]
                fee = remaining-required
            output += amounts(L,*sorted((old,end)),False)[1-token]
            remaining -= required+fee
            if L and fee:
                growth,dust = divmod(fee*Q128,L)
                self.growth[token] += growth
                self.dust_q128[token] += dust
                self.fees[token] += fee
                if observe:
                    observe(self.tick,token,fee,L)
            self.price = end
            if k is not None and end == boundary:
                t = self.ticks[k]
                t.outside = [a-b for a,b in zip(self.growth,t.outside)]
                self.liquidity += t.net if token else -t.net
                self.tick = k if token else k-1
                self.crossings += 1
            elif end != old:
                self.tick = tick_at(end)
        return budget-remaining,output
