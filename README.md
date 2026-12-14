# TickReplay

TickReplay reconstructs synthetic concentrated-liquidity pools from ordered binary events. Python 3.10+ and the standard library are sufficient.

## Run

Extract the ZIP and run these commands from its directory.

    python run.py replay sample.bin --oracle
    python ledger.py sample.bin > positions.csv
    python -m unittest discover -v
    python run.py generate market.bin
    python run.py replay market.bin --oracle
    python run.py replay market.bin

The default generator produces 500,000 events, 8 pools and 25,000 distinct positions with seed 41. The full tape occupies 47,000,016 bytes. Each eight-event update cycle removes and restores liquidity, swaps in both directions and collects fees. Four overlapping ranges produce repeated crossings. Change --seed, --events or --positions to vary the tape.

## Arithmetic and positions

Prices are ceil(2^96 * sqrt(1.0001^tick)). The bounded grid runs from -1024 to +1024. Swap inputs are token base units, with a 3000 ppm input fee, a price limit and exact-input partial fills. Inputs round up and outputs round down. Pool.swap returns consumed input and output. Leftward crossing uses boundary tick minus one. Active ranges are half-open. Python integers allow unbounded fee growth. LP liquidity changes checkpoint earned fees with fractional Q128 carry. Collection pays integer units and preserves the carry. The inventory CSV gives floor-rounded principal amounts at the terminal price and separate lifetime and outstanding fees. Burned principal and swapper wallet balances are outside this pool ledger.

## Tape and recovery

The big-endian header contains an eight-byte magic and unsigned 64-bit event count. Each fixed-width frame contains the previous SHA-256 digest, a binary event and its digest. The first parent is the header hash. Sequence numbers start at zero. Events encode pool, kind, position, two signed range or direction fields and an integer amount. Each file is one globally ordered chain. At the first failure replay stops before applying the invalid event. Use --quarantine rejected.bin to copy the rejected suffix. Truncation exactly on a frame boundary is detected from the declared length. A forward sequence jump can indicate either a gap or a reordered future record. The digest chain detects accidental changes; it has no external signature.

## Verification

The full-scale run produced the same state hash in two processes:
78b920e3ac331a1051e98366755c1c5ad639b3d146651c48bb3e32fba86871cd.
It crossed 593,726 initialized ticks. The Fraction oracle uses an independent range ledger for distributing the fees reported by each swap step. It checks every LP against exact proportional entitlement and checks total Q128 claims plus undistributed division remainders against all fees received. The largest difference between an integer earned amount and rational entitlement was 0.992856 units. Separate reference tests cover the entire price grid and partial swap steps in both directions. The oracle shares the engine's step fee and pre-crossing tick, so it does not independently reprice complete swaps.

The fault suite uses a fixed seed and checks 48 damaged tapes against the clean accepted prefix. A damaged tape that loses events can have a different hash from the complete tape. State hashes cover all eight pools, ticks, positions and accounting accumulators. Rates printed by the CLI include hashing and, when enabled, the final audit. On the verification machine the default fixture exceeded 40,000 events per second with the oracle enabled. Performance is hardware dependent.
