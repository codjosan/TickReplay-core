"""Export per-position inventory and outstanding fee claims in token base units."""
import argparse
import csv
import sys
from engine import Q128
from tape import Replay


def rows(pools):
    for pool_id,pool in enumerate(pools):
        for owner,p in sorted(pool.positions.items()):
            inventory = pool.inventory(p)
            earned = pool.earned(p)
            yield (pool_id,owner,p.lo,p.hi,p.liquidity,*inventory,
                   *(x//Q128 for x in earned),*p.collected,
                   *(earned[i]//Q128-p.collected[i] for i in range(2)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tape")
    args = parser.parse_args()
    replay = Replay()
    result = replay.read(args.tape)
    if result.reason != "complete":
        parser.error(f"{result.reason} at byte {result.offset}")
    writer = csv.writer(sys.stdout)
    writer.writerow(("pool","position","lower","upper","liquidity","token0","token1",
                     "earned0","earned1","collected0","collected1","owed0","owed1"))
    writer.writerows(rows(replay.pools))


if __name__ == "__main__":
    main()
