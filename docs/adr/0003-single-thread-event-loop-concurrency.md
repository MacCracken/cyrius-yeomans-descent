# 0003 — Single-thread event loop for connection concurrency

**Status**: Accepted
**Date**: 2026-05-24

## Context

A MUD has to fan a single TCP listener out to many simultaneous players and keep them all on the same world clock. Three properties of Yeoman's Descent shape the choice and rule out the obvious "one process per session" pattern:

1. **The 2.5s combat tick is server-wide** ([ADR 0001](0001-tick-based-combat-over-cooldowns.md)). Every engaged combatant — players and mobs — resolves a round in lockstep. The tick reads and writes a single shared combat state.
2. **Rooms hold multiple players at once.** When player A says `kill drone`, every other player in that room must see the resulting prose immediately. Movement, speech, emotes, deaths, loot drops — all are multi-subscriber events on shared room state.
3. **Zone resets are global** and gated on player-presence ([roadmap M7](../development/roadmap.md#m7--zone-resets-v080)). The reset scheduler reads "which rooms currently contain players" across the whole world, then mutates mob and loot tables in rooms it finds empty.

All three are operations on **shared world state**. A connection-isolation concurrency model (each session in its own address space, no shared memory) can only support them via IPC, which moves the problem rather than solving it.

There are also two transport realities that the model has to coexist with:

- The Telnet wire is **byte-at-a-time** with an IAC escape machine ([ADR 0002](0002-raw-tcp-telnet-protocol.md)). Reads block on the network; the parser is already a state machine over incoming bytes.
- The Cyrius stdlib's `lib/net.cyr` exposes the portable BSD-socket surface (`sock_accept` / `sock_send` / `sock_recv`) plus the non-blocking and multiplexing primitives needed for an event loop.

### Candidate concurrency primitives

- **(F) fork-per-accept** — kernel-isolated processes. Used by agora (sibling project, see its ADR 0007). Per-session globals are isolated by address space; kernel reclaims memory at child exit. **No shared memory across sessions** without IPC.
- **(T) thread-per-accept** — one kernel thread per connection over `lib/thread.cyr`. Threads share an address space, so world state is reachable. But every read and write to shared state (room occupancy, combat queues, zone reset tables) needs explicit synchronization, and every helper that touches the world becomes a thread-safety audit target.
- **(E) single-thread event loop** — one kernel thread multiplexes all connections via `poll` / `epoll` over non-blocking sockets, plus a timerfd / sleep for the tick. World state is touched by exactly one thread at a time, by construction.
- **(H) hybrid I/O thread + tick thread** — one thread for socket I/O, one for the tick scheduler, shared queues between them. Useful at scale; an obvious refactor target if the single thread saturates.

### Candidate tick-scheduling primitives

- **(α) `timerfd_create` + read** — kernel-backed periodic fd that delivers ticks into the same `epoll` set as the sockets. The tick is just another readable fd; no special case in the event loop.
- **(β) Manual `clock_gettime` + computed `epoll_wait` timeout** — every loop iteration computes "ms until next tick" and passes it as the timeout. Portable to any platform whose `lib/net.cyr` has a `poll`-shape primitive.
- **(γ) `setitimer` + `SIGALRM`** — periodic signal interrupts the loop. Signal handlers in Cyrius land on the same `rt_sigaction` trampoline that `lib/darshana.cyr` documents as historically fragile.

## Decision

**(E) single-thread event loop**, with **(β) computed `epoll_wait` timeout** as the tick scheduler. One kernel thread owns the listening socket, every connected client fd, and every byte of world state. The loop is:

> **Amended 1.7.21 — THERE ARE TWO DRIVERS, and this record did not admit it.**
>
> (E)+(β) above describes the **Linux/epoll** driver. A **second driver exists for
> AGNOS**, because that target's `epoll` was 3-arg and watched only
> signalfd/timerfd — it could not watch a socket. (It can since AGNOS 1.57.17, and
> its wait takes a timeout; this driver has not been moved onto it.) That arm sweeps
> `g_session_head` with non-blocking `sock_recv`, paced by `sys_sleep_ms(20)`, and
> installs no signalfd, so `@shutdown` is its only exit. Its sends carry their own
> ceiling (`session_send`, 1.8.2), because a plain AGNOS socket write waits for the
> client.
>
> **Amended 1.8.2, for both drivers.** A session that still owes output after its drain
> has its further commands held until it does not, and is closed only when its queue is
> out or 5 s have passed. Without that, a drain that gives up early costs the client
> the replies that no longer fit in its queue. What the kernel still holds after that is
> `conn_close`'s business, and there the two differ. On Linux the server ends its own
> direction and keeps the socket until the client hangs up or 5 s have passed. AGNOS
> cannot end one direction, so there it throws away what it has not read, and closes.
>
> **The concurrency model is unchanged** — still one thread, still single-writer,
> still the same tick. What changed is that **every rule now has two homes**, and
> the code already treats "ADR 0003 has two loops" as established fact when
> justifying constants this ADR never mentions.
>
> **This omission has a measurable cost.** Three of the six releases 1.7.16–1.7.21
> fixed a rule applied to one loop and not its sibling: the unmetered teardown
> (AF), the phase gate (AK/BD), and the shutdown save — which on AGNOS was
> *unreachable code* because that loop's `stop` flag was declared and never
> assigned (BI). **A fix landing in one arm and not the other is this project's
> single most recurrent defect**, and the record that would make the pairing
> obvious is this one. Anything touching the loop must land in both arms, and the
> two must share one budget, one shutdown flag and one tick scheduler.

```
on startup:
  bind, listen, set listener non-blocking, add to epoll set
  next_tick = now + 2500ms

loop forever:
  timeout_ms = max(0, next_tick - now)
  events = epoll_wait(timeout_ms)

  for each event:
    if fd == listener:        accept, set non-blocking, add to epoll set,
                              allocate session, send MOTD
    else:                     read available bytes, feed Telnet parser,
                              when a complete line lands, dispatch to verb
                              parser, queue output

  if now >= next_tick:
    advance_combat_tick()     # resolves every engaged combatant
    flush_pending_zone_resets()
    next_tick = next_tick + 2500ms     # absolute, not "now + 2500" —
                                       # drift-resistant

  for each session with queued output:
    drain its tx buffer to the socket (non-blocking; partial writes re-queue)
```

**In scope**: single kernel thread, non-blocking sockets, `epoll`-shape multiplexing via the relevant `lib/net.cyr` primitive, absolute-time tick scheduling with drift-resistant catch-up, per-session connection structs (not globals) allocated at `accept` and freed at disconnect.

**Out of scope**:

- **Multi-threaded scaling.** The hybrid (H) shape stays in the file as the documented escape hatch for when a single thread saturates. We don't implement it speculatively; we measure first.
- **Multi-process scaling.** Fork-per-accept (F) is rejected outright; agora's choice does not generalize to a MUD.
- **Generic green-thread / fiber runtime.** Out of scope for v1.0; the explicit event loop is more debuggable and the tick gives the loop a natural cadence.
- **Per-connection idle-disconnect handling at this ADR.** Slowloris-style timeout lives in M1's listener implementation; it's a property of the read path, not the concurrency model.

## Consequences

**Positive**

- **World state is single-writer by construction.** No mutexes, no lock-ordering bugs, no torn reads of room occupancy mid-tick. The whole class of concurrency bugs that would dog a threaded MUD is absent.
- **The tick is a first-class part of the loop**, not a side process that has to coordinate with I/O. Combat resolution happens between epoll wakeups; there's no question of "what if a player's command arrives during the tick" — the loop drains input, then advances the tick, then writes output, in sequence.
- **The Telnet IAC machine drops in unchanged.** The parser is already byte-at-a-time and side-effect-free; it doesn't care whether bytes arrive from a blocking read or a non-blocking one. Treating sessions as state machines fed by available bytes is exactly the shape the parser already expects.
- **Deterministic load profile.** CPU work per loop iteration is bounded by `O(active sessions + active combatants)`. Easy to reason about, easy to benchmark (M4 gate: tick drift under load).
- **Low overhead per connection.** No process table entry, no thread stack, no per-connection address space — just a session struct in the bump allocator. The v1.0 target of a few dozen concurrent players sits well inside what one thread handles.
- **Debuggable.** A single stack trace contains the entire server state at the moment of any bug. Crash dumps and logs need no cross-thread reconstruction.

**Negative**

- **One CPU core is the ceiling.** A hot loop that pegs a single core caps total throughput. The hybrid (H) split is the documented escape hatch, but until then the upper bound is real.
- **Any blocking call stalls every player.** A synchronous disk write inside the loop pauses combat, movement, and chat for everyone. The persistence layer (M6) must offer either non-blocking writes or a queue-and-flush model. _(**Mitigated at M6, not resolved — and the wording here overstated it.**
Persistence is libro+sigil ([ADR 0006](0006-persistence-shape.md)), but there is
**no queue**: `player_save` signs and writes synchronously on the loop thread, and
"never-inline" is false for `drop_session`, whose first act is an unconditional
save. What bounds it is three meters — `SAVE_BATCH_MAX = 4` per tick, the ~5-minute
debounce, and `PASS_CHARGE_MAX` — sized after `save_sweep` was measured at 340.9 ms
with 256 dirty sessions, 682% of the drift budget. **Any new save call site must be
charged to one of those meters**, which is a live constraint rather than a solved
problem.)_
- **A bug in one player's command path can hang the world.** A parser infinite loop on a malformed input freezes every other player. The verb parser fuzz harness (M2 gate) earns its keep here — protection that wasn't strictly necessary in a fork-isolated model is necessary now.
- **No "trivial" per-session resource isolation.** A pathological client cannot crash the server (no per-conn address space to corrupt the parent through), but it can consume the loop's CPU budget. Input rate limiting and slowloris-style timeouts move from "operational nicety" to "load-bearing safety net."

**Neutral**

- **Cross-platform reach follows `lib/net.cyr`.** Whatever `epoll`-shape primitive cyrius stdlib exposes is what we use. Linux today; macOS (kqueue-backed in stdlib) and Windows (IOCP-backed in stdlib) follow as stdlib backends mature. **(Amended 1.7.21: this expectation did not survive contact. The second target that actually shipped — AGNOS — needed a hand-written poll loop in `src/server.cyr`, not a stdlib backend, because its `epoll` cannot watch sockets at all. Budget for a hand-written driver per target whose primitive is not epoll-shaped.)**
- **The hybrid (H) refactor is a single split, not a redesign.** If we ever need it: move the tick into a second thread, put a single SPSC queue between it and the I/O thread for input events, and another for output deltas. The world-state owner stays single-writer.
- **Per-session bump-allocator growth is bounded by session count, not session-hours.** Sessions are short-lived relative to the server process; a small per-session arena freed at disconnect handles the long-running-process memory shape without requiring a global allocator change.

## Alternatives considered

- **(F) fork-per-accept.** Rejected. The MUD's defining feature — server-wide combat tick over shared world state — cannot be expressed across address spaces without IPC. Agora's choice (its ADR 0007) is correct *for a BBS where sessions don't interact*; the moment they do, the model breaks. Even if we accepted the IPC cost, the shared-state path would dominate the loop and we'd be paying fork-and-IPC overhead to simulate the event loop we're proposing here.
- **(T) thread-per-accept.** Rejected. Solves the address-space problem but introduces a synchronization problem of equal weight: every room, every mob list, every combat queue, every zone reset table becomes a mutex audit target. The combat tick's read-and-modify pass across all engaged combatants is exactly the pattern that's hardest to lock correctly. Single-writer-by-construction is strictly easier to reason about than "we got the locking right."
- **(H) hybrid I/O + tick split from day one.** Deferred, not rejected. Worth doing if a measured workload says one thread can't keep up; not worth doing speculatively. The split adds a queue, a second thread, and a class of cross-thread bugs that the single-thread loop avoids. Pay that cost when there's evidence.
- **(α) `timerfd` for the tick.** Rejected for v1.0 — Linux-specific, and we want the event loop to portable to whatever `lib/net.cyr` runs on. The computed-timeout (β) shape works on every `poll`-family primitive on every platform cyrius has ever supported.
- **(γ) `SIGALRM` for the tick.** Rejected. Signal-driven scheduling collides with the `rt_sigaction` trampoline concerns documented in `lib/darshana.cyr` and forces every read in the loop to be `EINTR`-aware. The computed timeout is simpler in every direction.
- **A generic green-thread / fiber runtime that lets each session look like blocking code.** Rejected for v1.0. The explicit state-machine event loop is more debuggable, more inspectable in a crash dump, and easier to bound for resource use. A fiber runtime can be retrofitted later if the explicit loop becomes painful — but the painful case (sessions with deeply nested awaitable operations) is not the shape MUD command dispatch takes.
