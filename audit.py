"""Range-based rational fee allocation independent of tick accumulator accounting."""
from collections import defaultdict
from fractions import Fraction

from engine import Q128


class FeeOracle:
    def __init__(self):
        self.ranges = [defaultdict(lambda: [0,Fraction(),Fraction()]) for _ in range(8)]
        self.positions = {}

    def modify(self,pid,owner,lo,hi,delta):
        entry = self.ranges[pid][lo,hi]
        position = self.positions.setdefault((pid,owner), [0,[0,0],entry[1:].copy()])
        for token in range(2):
            position[1][token] += position[0]*(entry[token+1]-position[2][token])
        position[2] = entry[1:].copy()
        position[0] += delta
        entry[0] += delta

    def observer(self,pid):
        def allocate(tick,token,fee,liquidity):
            active = [entry for (lo,hi),entry in self.ranges[pid].items() if lo <= tick < hi]
            denominator = sum(entry[0] for entry in active)
            if denominator != liquidity:
                raise ArithmeticError("active liquidity discrepancy")
            share = Fraction(fee,denominator)
            for entry in active:
                entry[token+1] += share
        return allocate

    def verify(self,pools):
        maximum = Fraction()
        for pid,pool in enumerate(pools):
            total = [0,0]
            for owner,p in pool.positions.items():
                size,bank,last = self.positions[pid,owner]
                rates = self.ranges[pid][p.lo,p.hi]
                earned = pool.earned(p)
                for i in range(2):
                    ideal = bank[i]+size*(rates[i+1]-last[i])
                    maximum = max(maximum,abs(ideal-earned[i]//Q128))
                    total[i] += earned[i]
                    if p.collected[i] > earned[i]//Q128:
                        raise ArithmeticError("overcollection")
            if any(total[i]+pool.dust_q128[i] != pool.fees[i]*Q128 for i in range(2)):
                raise ArithmeticError("fee conservation failure")
        if maximum > 1:
            raise ArithmeticError(f"oracle discrepancy {maximum}")
        return float(maximum)
