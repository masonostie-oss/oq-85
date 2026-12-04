# Ten 85 rules engine in OWSC (2026-12-04)

`engine/rules.owsc` plays Ten 85 exactly as `ten85_host.py` does (rules: `TEN85_RULES.md`): same moves, same order of every random call, same final position. `engine/prng.owsc` is the random generator (included by rules.owsc). `engine/ten85_engine_test.owsc` is the driver the harness runs.

## Check it
    python3 tools/ten85_harness.py            # frozen vectors: 15 unit, 48 round, 4 match, 8 special   (~15 s)
    python3 tools/ten85_harness.py fuzz 300   # 300 new random rounds and 30 matches, made by the host engine now   (~2 min)
    python3 tools/mutate_ten85.py             # 18 deliberate engine breakages; every one must be caught   (~5 min)
The harness pokes a position into emulator RAM, runs the driver until it halts (`wai`), and compares the turn log (seat, source, steps, won), the winners in play order, the cycle count, the void flag, and the final position (slot states, cards, both piles, random state). No RTL needed.

## What is in it
| Function | Does |
|---|---|
| `deal()` | canonical deck, shuffle, deal seat by seat from the end; the rest is the draw pile |
| `turn(p, src)` | one turn: take (draw, discard or flip), place and chain; returns 1 if both piles are empty |
| `bot_source(p, base)` | the bot's choice of source (error check first, then the random pick) |
| `play_round(starter)` | equal turns: the seats after the first finisher still play; every finisher scores |
| `play_match(first)` | first to 3 with a single leader; a void round is dealt again |
Test hooks: `pick_slot` (where a wild goes), `deal_trim` (the next deal keeps only n draw cards).

## State (RAM arrays, names are in the symbol map)
`fs` slot states and `cs` cards (seat * 10 + slot; 255 = no card), `dr` and `ds` the piles (top is the last), `dn` and `sn` their sizes, `thr` per-seat error chance out of 256 (0, 38, 102), `scores`, the turn log `lga`/`lgb` (255 entries), per-round results `r_*` (60 rounds). About 0.7 KB.

## Cost (8 MHz)
A turn about 5,800 cycles on average (0.7 ms); a deal with its shuffle about 157,000 (1.2 frames). Fine for a card game; the bots can think between frames.

## Limits and known edges
- The turn log keeps 255 entries; a stalled round that runs to the 400-cycle limit plays on without logging (the harness checks the overflow flag and the first 255 entries).
- Zero page: the engine uses 50 of the 80 bytes (23 global, 27 for the deepest chain of calls) since the compiler's locals overlay (`OWSC_NEEDS.md` item 9); the table screen adds about 10, so both fit one program.
- `play_match` keeps at most 60 rounds, as the host does.
