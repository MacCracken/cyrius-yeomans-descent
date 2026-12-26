# cyrius-yeomans-descent — Current State

> **This is the handoff.** If you are picking the project up cold, read this,
> then [`roadmap.md`](roadmap.md) "What is left". It is refreshed every release
> and is kept true of the tree as it is now.
>
> **Last refresh**: 2026-12-24 (v1.8.2)
>
> A snapshot, not a history: per-release chronology lives in
> [`CHANGELOG.md`](../../CHANGELOG.md). The long-form snapshots this file used to
> carry, and the retired `handoff.md`, are in git:
> `git show cb11b22:docs/development/state.md` and
> `git show cb11b22:docs/development/handoff.md`.
> [`CLAUDE.md`](../../CLAUDE.md) holds the durable rules.

---

## Where the project is

- **The Linux server is in good shape.** Gate re-run #5 came back with **zero
  highs on x86_64**, the first time in seven sweeps. All gates are green at 1.8.2.
- **The AGNOS server works under QEMU, on a kernel of 1.57.17 or later.** The two high
  defects that held the 1.x line open there are closed in 1.8.2: saves publish (the
  kernel's `rename` replaces a file now), and a client that stops reading no longer
  freezes the others, while one that is only slow still gets every answer. Nobody has
  run it on real hardware.
- **The 1.x gate has not been re-run.** Next are the instruments the roadmap lists,
  then gate re-run #6.
- **2.0 is M14 + M15 + M16**: the contract, the zone registry and progression.
  It starts after the 1.x gate closes.

## Version

| | |
|---|---|
| **Version** | **1.8.2**, 2026-12-24. `VERSION`, `CHANGELOG.md`, and `VERSION_STRING` in `src/main.cyr`; `cyrius.cyml` reads `${file:VERSION}` |
| **Toolchain** | cyrius **6.7.24** |
| **Dependencies** | libro **2.15.0** → sigil **3.14.9**, patra **1.17.3**; from the fold: sakshi **2.7.1**, bayan **1.11.7** |
| **Tests** | **1657 assertions**, 0 failed (79 groups); the same on aarch64 under `qemu-aarch64` |
| **`cyrius audit`** | exit 0: fmt, lint and docs clean; tests pass; benches 6/6 |
| **Fuzz** | 3/3 (2 real targets + a scaffold) |
| **Targets** | x86_64 Linux, `--agnos` and `--aarch64` build, with **zero warnings** |
| **AGNOS smoke** | **8/8** checks on agnos 1.58.2 under QEMU, on a local link and with a 70 ms round trip |
| **Binary** | x86_64 **1,145,264 B**, `--agnos` **1,157,416 B**; 327,032 B and 326,856 B with `CYRIUS_DCE=1` |
| **CI parity** | `cyrius deps --locked` reports "lib/ and cyrius.lock are exactly what the tags resolve" |

The binary is 38% smaller than 1.8.1's (1,848,000 B) and 12% smaller than 1.8.0's
(1,305,048 B). The sources barely changed, so that is the toolchain and the
libraries. Whether release builds should use DCE is a roadmap item.

## Open work

Every open item, ordered and written up, is in
[`roadmap.md`](roadmap.md#what-is-left). In one line each:

- **Instruments for gate re-run #6** — the conservation invariant
  (`world + offline == authored`), a CYML loader fuzz target, a forged-signature
  harness in the tree, and audit self-hash verification.
- **Smaller 1.8.x items** — a limit on the accept rate (256 silent sockets still
  refuse everyone else), AB (refuse each untracked Telnet option once), H (about 11
  pre-1.6.7 guards never mutation-checked), and binary size / DCE. Optional: move the
  AGNOS loop onto epoll, and re-measure the charge table.
- **2.0** — M14 (ADR 0008 + schema 2), M15 (zone registry, plus BT), M16 (XP and
  levels), K (broadcast fan-out), Q (donation bin).

**The one constraint to read before starting 2.0:** records are signed with a key
re-derived from the player's passphrase, which the server never holds
([ADR 0004](../adr/0004-identity-and-authentication.md)). **There is no offline
save migration, and there cannot be one.** Every 2.0 field is additive,
defaulted, and migrated lazily at login.

## The gate

The 1.x line closes when a gate re-run comes back with **no critical or high
finding**. Re-run #5 (2026-07-31, v1.7.20) ruled **DO-NOT-CLOSE at 0 / 3 / 5 / 4**.
All three highs were on AGNOS, and 1.7.21 closed ten of its twelve findings.
No finding of that sweep, or of the real-kernel work after it, is open at high:

| Item | Status |
|---|---|
| **BV** | **Closed by agnos 1.57.17**, whose `rename#31` replaces an existing file. Checked on 1.58.2: an inventory survives `quit` and a reconnect, and no `.tmp` is stranded |
| **BU** | **Has not reproduced** since agnos 1.57.14. What fixed it was never established |
| **BJ** | **Fixed in 1.8.2**, after reproducing on a real kernel. Needs agnos 1.57.13 or later. Checked up to a round trip of 110 ms |
| **BT** | Open, low; belongs with M15 |

**Next:** build the instruments, then run **gate re-run #6**.
The roadmap lists what #6 should target, and the settled negatives it should not
re-derive.

**There is a policy option:** scope AGNOS out of the 1.x gate. The case against
it: item T (1.7.8) was an AGNOS-only high, and `running.md` has advertised AGNOS
as supported since 1.1.0. If it is taken, it belongs in ADR 0007 as a contract
change.

## Running descent on a real AGNOS kernel

`scripts/agnos-qemu-smoke.sh` boots a real agnos kernel under QEMU and drives
descent over TCP with `scripts/agnos_probe.py`. It checks eight things: banner,
login + world, the tick (BK), a bystander beside a client that has stopped reading
(BJ), that this client has lost nothing when it reads again, forty replies in one
burst, a long farewell before the close, and persistence. **8/8 on agnos 1.58.2** with
1.8.2. Once the other client's output had backed up, the slowest of the bystander's
59 replies took 0.014 s in one run and 0.031 s in another; 1.8.1 fails that one, with
nothing for the bystander in 45 s.

- **Requirements:** qemu, OVMF, parted, sgdisk, mtools, e2fsprogs, a built
  `../gnoboot`, and an agnos kernel built **with the run hook**,
  `BENCH_CONNECT_SELFTEST=1`. The script refuses a kernel without
  `/etc/probe-cmd` in it.
- **Building that kernel without touching `../agnos`:**
  1. `git archive` agnos's HEAD into a scratch directory.
  2. Run its `sh scripts/build.sh` there with `BENCH_CONNECT_SELFTEST=1`,
     `KASHI_DIR` / `REKHA_DIR` pointed at the real siblings, and `CYRIUS_HOME`
     pointed at a home whose `bin` and `lib` link into
     `~/.cyrius/versions/<agnos's pin>`. agnos pins its own cyrius and refuses
     toolchain drift.
  3. Pass the result as `AGNOS_KERNEL=…`.

  `../kashi` and `../rekha` are full checkouts, so the build only reads them.
- **To see a failed save,** use `KEEP=1`, then pull the ext2 partition out of
  `build/agnos-qemu/agnos-descent.img` (33 MiB in) and `debugfs` its
  `/data/players`. A stranded `<name>.cyml.tmp` is a save that did not publish.
- **SLIRP buffers on the host side,** so a client has to leave megabytes unread before
  the guest's send window fills, and until then any server passes. The stall scenario
  waits for that point and fails as inconclusive when it does not come. **Kill servers
  by port or PID, never by name.**
- **A local link hides what a slow one shows.** AGNOS sends one segment per round trip.
  `LINK_DELAY_US=40000` puts about 70 ms on every command; run `SCENARIO=burst` with it
  after any change to how output leaves, and the whole set with
  `STALL_WATCH_S=360 QEMU_TIMEOUT=700` (about seven minutes).

## Things a newcomer would not expect

- **`mud_now_ms()` is the only clock** (`src/session.cyr`). Every scheduling site
  routes through it, and it is the stdlib's `clock_now_ms()`, which reads the
  rdtsc-based `uptime_us` (#95) on AGNOS since cyrius 6.6.1. Do not call
  `clock_now_ms()` elsewhere in `src/`; a test counts the calls.
- **An AGNOS socket write waits for the client.** Send through `session_send`
  (`src/session.cyr`), which carries its own ceiling. A plain `sys_write` to a socket
  there stops every other player for up to 30 s.
- **A session that owes output is not listened to** (1.8.2, both targets).
  `SS_OUT_ARMED` means the last flush left bytes behind. Until they are gone
  `session_consume_rx_max` takes no command from that session, the epoll mask is
  `EPOLLOUT` alone, and the held bytes count neither as activity nor as backlog.
- **`SS_QUIT` does not close a session, `session_close_due` does** (`src/server.cyr`):
  when its output is out, its socket is dead, or 5 s have passed. A new place that
  condemns a session must not call `drop_session` on it directly.
- **Close a client's socket with `conn_close`, never `sock_close`** (`src/server.cyr`).
  A Linux close over unread input is a reset, and a reset takes back what is still in the
  kernel's send buffer. Reading the input first is not enough, because input that comes in
  after the close does the same. So the socket is shut down for writing and kept for up to
  5 s in one of 64 places, with epoll tags 3 to 66.
- **`MAX_SESSIONS` is target-aware:** 256 on Linux, **7 on AGNOS**. The agnos
  connection table has 8 slots and the listener holds one.
- **`@shutdown`** (behind `YD_ADMIN`) is the **only clean shutdown on AGNOS**,
  whose loop installs no signalfd.
- **Two readers parse a save record, and they must agree.** `_scan_canonical` /
  `_scan_kv` are descent's own first-match scanner, and bayan's TOML parser is
  last-wins on duplicate keys. An authenticated login skips `toml_parse` when the
  scanner vouches for the record. `player_auth_load` refuses a record whose two
  readers disagree about `salt` or `pubkey`, and its tests build the decoy-last
  attack. Touch record reading only with the differential test in view.
- **A signature proves authorship, not field validity.** Players own their
  signing key, so every loaded field is clamped and range-checked.
- **`src/test.cyr` is a no-op stub.** CI must run bare `cyrius test`; the
  explicit `cyrius test src/test.cyr` form ran nothing for the whole 1.1.x line.
- **`lib/` is vendored and committed. Do not edit it.** Never add
  `include "lib/sigil.cyr"`: the monolith redefines descent's whole sigil surface
  and drags in about 13 MB of x509/RSA tables. libro lands the thin sub-bundles
  instead.
- **`[deps.libro]` has no `path` line**, on purpose (1.7.24). To co-develop
  libro, add it locally and build with `CYRIUS_LOCAL=libro`.

## Toolchain

- **Pin:** `cyrius = "6.7.24"` in `cyrius.cyml`. It is the only source of truth;
  CI reads it and the YAML hardcodes no version.
- **Git first (6.7.6+).** A default build always builds the dep's **tag**, with
  its commit pin checked. `CYRIUS_LOCAL=<dep>` / `--local` is the only way a
  local checkout is used. `cyrius deps --locked` checks `lib/` and `cyrius.lock`
  against the tags and writes nothing.
- **`cyrius build` re-vendors the declared stdlib leaves** from the pinned
  snapshot. A hand-swapped `lib/<leaf>.cyr` does not survive a build, so A/B a
  library by moving the pin. When the pin moves while `lib/` holds stale snapshot
  files, re-locking is refused until `cyrius lib sync --full` runs.
- **A reachable undefined function is a build error** ("refusing to emit
  binary"), and it names the stdlib leaf to add. Older toolchains emitted a
  `ud2` that SIGILLed at runtime.
- **`cyrius fmt <file>…`** rewrites in place, and `--check` / `--dry` report;
  several files are accepted. The old `-w` flag is gone.
- **`cyrius audit`** is this project's release gate: fmt, lint, docs, tests and
  bench over `src`, `programs`, `tests`, `benches` and `fuzz`. Lint counts line
  length in bytes, and docs wants a comment on every public `fn`.
  - ⚠ A bench FAIL does not change audit's exit code, so read its bench summary
    line.
  - `cyrius audit --internal` is the compiler's own self-host gate. Do not run it
    here.

## Dependencies

Declared in `cyrius.cyml`:

- **stdlib** — `std` (string, fmt, alloc, io, vec, str, syscalls), plus assert,
  bench, args, net, chrono, result, tagged, fnptr, freelist, **fs** and
  **bayan**.
  - **A leaf descent's own code calls must be listed here.** From 6.6.18 a
    bundle's `.deps` sidecar names only what the bundle itself needs: libro's is
    just `hashmap`, and sigil-mldsa and patra carry `# Requires` blocks. `fs`
    (`dir_list` in `persist.cyr`) and `bayan` (`cyml_*`, `bayan_toml_*`) are
    listed for that reason.
- **libro** `2.15.0` (git, tag only) — the append-only SHA-256 hash-chain audit
  log, through its **FileStore** (`filestore_open` / `filestore_append`).
  - `filestore_append` answers -1 when a record is not in the file (2.15.0), and
    `audit_event` depends on it: it takes the entry back off the chain and warns the
    operator once.
  - It brings sigil's thin sub-bundles (`sigil-mldsa`, `sigil_sha256`,
    `sigil_sha_ni`, `sigil_hex`), which hold descent's whole sigil surface:
    Ed25519, SHA-256 and hex. It also brings patra, which descent never calls.
  - descent calls bayan's TOML lookups by their 1.11.0 names,
    `bayan_toml_get_by_cstr` and `bayan_toml_get_sections_by_cstr`.

⚠ **The transitive downgrade.** `cyrius deps` writes a declared dep's copy *over*
the `lib sync --full` snapshot. So a dep pinning an older tag than the toolchain
folds silently downgrades that file, and `deps --verify` agrees with itself
because the lock is regenerated from the downgraded file. It cost CI parity
twice: sakshi from 1.2.0 to 1.7.21, and patra at 1.7.23.

**The pairing to keep:** libro's `[deps.patra]` and `[deps.sigil]` equal what the
pinned cyrius folds. Today both match (patra 1.17.3, sigil 3.14.9). When moving
the pin, pick the libro tag whose own `cyrius =` matches, and read its pins **at
the tag**:

```sh
sed -n 2p ~/.cyrius/versions/<pin>/lib/patra.cyr          # what the toolchain folds
grep -A3 -F '[deps.patra]' ~/.cyrius/deps/libro/<tag>/cyrius.cyml
rm cyrius.lock && cyrius deps                              # a kept lock holds the old commit
cyrius deps --locked                                       # lib/ + lock == the tags
```

For a full check, copy the manifest and sources somewhere with no siblings, run
`cyrius lib sync --full && cyrius deps` there, and `diff -rq` the two `lib/`
trees; it must print nothing. A tag *newer* than the fold is an upgrade, not this
bug.

## Source layout

```
src/                       13,020 lines
  main.cyr        117      argv dispatch (serve / version / help), VERSION_STRING,
                           include order
  telnet.cyr      435      RFC 854 IAC parser + RFC 1143 negotiation; pure, no I/O
  parser.cyr      830      verb-noun parser: tokenizer, verb table, keyword-prefix
                           resolution, preposition split, all.X / N.X; pure
  world.cyr       438      CYML zone loader, rooms, exits, zone-reset cadence
  mob.cyr         845      mob templates + instances, actor tick, respawn
  item.cyr       1265      objects, corpses + loot, inventory verbs, ground decay,
                           object census, respawn
  combat.cyr      418      RNG, d20 hit + NdM damage, kill/flee, rounds, death/respawn
  classes.cyr     708      the 4 classes, selection phase, 12 abilities, classes_upkeep
  session.cyr    2179      session struct, login phases, dispatch, rendering, the
                           tx/rx queues, mud_now_ms
  persist.cyr    3456      Ed25519 identity, signed record writer + two readers,
                           crash-safe publish, sharded player paths, account cap,
                           libro audit chain + rotation (ADR 0009)
  server.cyr     2315      event loops (Linux epoll + AGNOS poll), listener, tick
                           scheduler, idle reap, closing, save sweep, zone reset,
                           @-admin
  test.cyr         14      [build].test no-op stub (see above)

data/        classes.cyml; zones/hub.{rooms,mobs,objs}.cyml (the 21-room Hub);
             zones/example.rooms.cyml. players/ and audit*.libro are runtime
             output and gitignored.
tests/       cyrius-yeomans-descent.tcyr (10,030 lines, 79 groups); .bcyr / .fcyr
             scaffold stubs; scratch.cyr (the suite's and the benches' own place
             for characters and the audit log); fixtures/ (rejection fixtures for
             rooms, classes, objs, server.cyml)
benches/     bench_telnet, bench_combat, bench_persist, bench_loaders,
             bench_tick_budget
fuzz/        parser_fuzz, record_fuzz
programs/    crypto_smoke (the libro + sigil chain resolves and runs),
             persist_smoke (a save → reload round-trip on disk)
scripts/     agnos-qemu-smoke.sh + agnos_probe.py (the real-kernel harness)
```

## Tests, benches, fuzz

**Tests.** `cyrius test` runs **1657 assertions** in 79 groups, plus the
`[build].test` stub. The suite, `bench_persist`, `bench_tick_budget` and
`persist_smoke` keep their characters in `data/test-players/` and their audit log in
`data/test-audit.libro` (`tests/scratch.cyr`), never in the server's own files, and remove
both when they pass. Timing groups use synthetic clocks,
RNG-dependent assertions retry, and a test must be idempotent.

**Benches.** `cyrius bench` runs five real benches. Each one gates: it asserts a
budget and fails on breach. These are the best of six to ten runs at 1.8.2 on a busy
host, with 1.8.1's beside them from the same minutes:

| Bench | Measures | 1.8.2 | 1.8.1 |
|---|---|---|---|
| `bench_telnet` | IAC parser cost per byte (budget 30 ns) | 8 ns plain, 9 ns mixed | 11, 13 |
| `bench_combat` | 32 players × 64 mobs, p99 (budget 50 ms) | **522 µs** | 960 µs |
| | 256 players co-located, p99 (budget 50 ms) | **29.7 ms** | 60.0 ms |
| `bench_persist` | bump-arena bytes per op | `_build_record` **0 B**, `player_save` **0 B** (max 1,750), `player_auth_load` **13 B** (max 256) | 0, 0, 90 |
| | one verbatim audit event | **240 B** | 1,784 B |
| `bench_loaders` | boot loaders + "a rejected file publishes nothing" (budget 20 ms) | well inside it; 123,120 B kept per room load | the same |
| `bench_tick_budget` | `ident_derive`, against 1,750 µs charged | **514 µs** | 1,880 µs |
| | pre-tick work (budget 50 ms) | 3 ms | 13 ms |

⚠ **`bench_combat`'s broadcast case and `bench_tick_budget`'s calibration are
host-load sensitive.** Both printed FAIL at 1.7.24 on a host saturated by an
unrelated job. In one batch of six runs for the table above, the broadcast case
failed six times on 1.8.1 and four times on 1.8.2, from load alone. Check
`/proc/loadavg`, and A/B against the previous tree, before believing one. The
broadcast cost grows as N²: it breaches 50 ms at about N = 345 (item K).

**Fuzz.** `cyrius fuzz` runs two targets of 100k iterations each, and the
harnesses assert their own coverage:
- `parser_fuzz` drives the M2 parser.
- `record_fuzz` drives the pre-auth record scanner `_scan_kv`.

**The CYML zone and class loaders have no fuzz target.**

## CI

- **`ci.yml`** (push and PR to `main`): install the pinned toolchain, run
  `cyrius deps --locked` (it fails when `lib/` or the lock differs from what the
  tags resolve to), build x86_64, build `--agnos`, run bare `cyrius test`, then run
  `cyrius audit`.
  - The `--agnos` build is compile protection only; nothing in CI executes it.
- **`release.yml`** checks the version, installs the toolchain, builds, and
  creates the release. It gates on `ci.yml` through `workflow_call`.

## Security posture

- **Every loaded record field is bounded:** `_clamp`, exact hex lengths, `class`
  range, passphrase length, and `schema` ≤ current.
- **The two record readers must agree on `salt` and `pubkey`.**
- **The `@`-admin namespace is off unless `YD_ADMIN=1`,** and there is no
  operator authentication yet (M18).
- **TLS is out of scope;** wrap the listener in `stunnel` or an SSH tunnel.
- The `security`, `freeze` and `persist` test groups are the regression floor.

## Lessons carried

Each of these cost at least one release to learn.

- **A rule applied at one site and not its sibling** was the dominant defect for
  seven sweeps (nine of nine in re-run #4). When a fix changes a predicate, grep
  every call site and every caller of the function it lives in, and record that
  list in the fix's comment. It worked: re-run #5's "our own fixes are
  incomplete" signal fell from 7 of 9 to 1 of 12. Two extensions:
  - **Enumerate a guard's class from the WRITER.** `_build_record` has exactly
    four `_fstr` calls; BQ covered three because someone listed them from memory.
  - **A fix can have a mirror image.** BC (1.7.19) and BL (1.7.21) were one code
    path in opposite directions. Moving the check earlier deleted both.
- **Fixing an instance is not fixing the class.** Enumerate first: `grep -n
  ident_derive src/` lists every expensive-line path, and "every loop that
  dispatches lines" lists every place a cap must be aggregate.
- **A comment is not a bound.** Write the number down, then make a bench assert
  it.
- **A finding count measures the instruments, not the code.** Each sweep found
  serious defects exactly where the previous one had no instrument. The QEMU
  harness found BU within minutes, and the first real-kernel persistence test
  found BV.
- **A mutation that fails to fail is a signal about the test.** Recurring causes:
  - `var buf[N]` is N **bytes**.
  - A test reimplements the logic instead of calling it.
  - A budget that is an exact multiple of the cap.
  - Asserting a derived total instead of the thing itself.
- **A test that dies silently reads like a pass.** Anything handed to
  `drop_session` goes through `_freeable_sess`.
- **RSS is the wrong instrument for a bump-arena leak.** Use `alloc_used()`; use
  a control arm for freelist leaks.
- **An instrument can be wrong too.** The stock AGNOS probe reported a frozen
  clock and a stalled loop that were not there. Run a new probe against Linux
  first, and give it a negative control.
- **A number printed beside a PASS checks nothing.** The stall probe printed how much
  the stalled client had left unread, and passed servers that had not been held up at
  all. If a result only counts under a condition, test the condition and fail without it.
- **Zero delay is a special case.** A send path that lost 28 of 40 replies at a round
  trip of 70 ms passed every check on a local link.
- **A socketpair is not a TCP connection.** It has no reset, so the suite passed while a
  shutdown lost a slow client's whole send buffer. What depends on how a connection ends
  is tested over loopback TCP (`test_close_delivers`).

## Picking it up cold

```sh
cyrius deps --locked                                   # lib/ + lock match the tags
cyrius build src/main.cyr build/cyrius-yeomans-descent
cyrius build src/main.cyr build/cyrius-yeomans-descent-agnos --agnos
cyrius test                                            # 1657 assertions
cyrius audit                                           # the release gate — must exit 0
./build/cyrius-yeomans-descent serve 4000              # then: telnet localhost 4000
```

If `cyrius audit` does not exit 0, you have inherited a regression; fix it
before new work. Read, in order:
1. [`CLAUDE.md`](../../CLAUDE.md) for the rules and the release process;
2. this file;
3. [`roadmap.md`](roadmap.md) "What is left";
4. [`../architecture/overview.md`](../architecture/overview.md) for the design;
5. [`../guides/running.md`](../guides/running.md) for the `YD_*` knobs and
   operation.

**Release drill.** Do this beyond `cyrius audit`, for a release that touches
behaviour:
- an adversarial pass at every prompt;
- a playtest in which each class clears the Hub, reconnect restores state, room
  and inventory, resets restock, and `passwd` re-keys;
- surface conformance against [ADR 0007](../adr/0007-frozen-1.0-surface.md);
- version sync across `VERSION`, `CHANGELOG.md` and `VERSION_STRING`.

The 1.x surface is frozen: no new verbs, save fields, zone fields or env knobs
until ADR 0008.

## ADRs

0001–0007 and 0009 are Accepted; **0008 is reserved for M14**. ADR 0006's atomic
publish stands, and holds on AGNOS since its kernel 1.57.17. M18's operator
channel will earn its own ADR.

## Consumers

_None._
