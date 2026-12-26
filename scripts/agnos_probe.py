"""Host-side driver for agnos-qemu-smoke.sh.

Drives Yeoman's Descent over TCP while it runs on a real AGNOS kernel under
QEMU, and answers what the Linux test suite cannot. The two it was built for:

  BK — does the clock advance?  descent schedules everything off mud_now_ms().
       Before 1.7.21 that read sys_uptime_ms (#40) on AGNOS, which stands still
       for a foreground `run` program (interrupts are disabled, so the 100 Hz
       timer never fires). With a frozen clock the combat tick never fires: no
       combat, no autosave, no idle reap, no zone reset — while the server keeps
       accepting logins. The clock is the stdlib's now, and it reads #95
       (rdtsc-based) there; this is what checks that it runs.

  BJ — does one stalled client freeze the server?  AGNOS has no non-blocking
       socket mode: a plain write waits until the peer has acknowledged every
       byte. Through 1.8.1 a client that stopped reading parked the
       single-threaded loop and every other player with it. 1.8.2 sends with a
       ceiling of its own (session_send in src/session.cyr). The "stall" scenario
       is the freeze; "burst" is the opposite mistake, a server that moves on and
       leaves a client that IS reading without part of its replies.

Exit 0 if every selected scenario passes.
"""
import os
import re
import socket
import sys
import threading
import time

PORT = int(sys.argv[1])
SCENARIO = sys.argv[2] if len(sys.argv) > 2 else "all"
LOGDIR = sys.argv[3] if len(sys.argv) > 3 else "."
HOST = "127.0.0.1"

PW = "hunter2hunter2"
results = []


def log(msg):
    print(msg, flush=True)


class S:
    """One player connection."""

    def __init__(self, timeout=10, rcvbuf=None):
        if rcvbuf is None:
            self.s = socket.create_connection((HOST, PORT), timeout=timeout)
        else:
            # SO_RCVBUF only shrinks the advertised window if it is set BEFORE
            # connect(), so this path cannot use create_connection.
            self.s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
            self.s.settimeout(timeout)
            self.s.connect((HOST, PORT))
        self.buf = ""
        self.rd(2.0)

    def rd(self, t=1.0):
        self.s.settimeout(t)
        try:
            while True:
                d = self.s.recv(65536)
                if not d:
                    break
                self.buf += d.decode("utf-8", "replace")
        except Exception:
            pass
        return self.buf

    def wr(self, x, t=1.2):
        n = len(self.buf)
        self.s.sendall((x + "\n").encode())
        time.sleep(0.35)
        self.rd(t)
        return self.buf[n:]

    def login(self, name, klass="1"):
        self.wr(name)
        self.wr(PW)
        self.wr(PW, 2.0)
        if "calling" in self.buf.lower() or "choose" in self.buf.lower():
            self.wr(klass, 2.0)
        return self.buf

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


def serial_path():
    return os.path.join(LOGDIR, "serial.log")


def serial_text():
    try:
        with open(serial_path(), "r", errors="replace") as f:
            return f.read()
    except Exception:
        return ""


def wait_for_listener(deadline_s=180):
    """Wait for REAL evidence the guest is serving.

    NOT a TCP connect to the forwarded port: SLIRP accepts `hostfwd` on the host
    side whether or not anything in the guest is listening, so a connect
    succeeds ~1s after QEMU starts and says nothing at all. That false positive
    cost this harness its first two runs — it killed QEMU before the kernel had
    finished booting and then reported five confident, meaningless failures.
    The serial console is the only honest signal.
    """
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        txt = serial_text()
        if "server: listening on port" in txt:
            log(f"  descent is listening ({time.time() - t0:.0f}s into boot)")
            return True
        if "run: exit" in txt:
            return False
        time.sleep(1.0)
    return False


def died_in_guest():
    """Did the ring-3 process die? `run: exit <code>` is the kernel's report;
    142 == 128+14, the #PF kill code."""
    for line in serial_text().splitlines():
        if line.startswith("run: exit"):
            return line.strip()
    return None


def record(name, ok, detail):
    results.append((name, ok, detail))
    log(f"  [{'PASS' if ok else 'FAIL'}] {name} — {detail}")


# --------------------------------------------------------------------------
log("=== descent on a real AGNOS kernel (QEMU) ===")
if not wait_for_listener():
    d = died_in_guest()
    if d:
        log(f"  [FAIL] descent DIED before serving: {d}")
        log("         (142 = 128+14, the kernel's ring-3 page-fault kill code)")
    else:
        log("  [FAIL] descent never began listening — see the serial log")
    sys.exit(1)

# --- Scenario: the server is actually serving ------------------------------
try:
    a = S()
    banner_ok = "descent" in a.buf.lower() or "under-grid" in a.buf.lower() or len(a.buf) > 40
    record("banner", banner_ok, f"{len(a.buf)} bytes of MOTD")
    a.login("agnosone")
    looked = a.wr("look", 1.5)
    # Every room render carries an "Exits:" line (session_show_room). The old
    # check also passed on ANY reply over 60 bytes, which a passphrase or class
    # prompt satisfies just as well as a room.
    in_world = "exits:" in looked.lower()
    record("login+world", in_world,
           "character created and placed in a room" if in_world
           else f"no room render after login: {looked.strip()[:80]!r}")
except Exception as e:
    record("banner", False, f"exception: {e}")
    record("login+world", False, "could not reach the world")
    a = None

# --- Scenario BK: does the clock advance? ----------------------------------
# The observable is energy regeneration. classes_upkeep is the only thing that
# refills energy, and only the tick runs it (ENERGY_REGEN a tick). So: spend
# some with `brace` (Pikeman, 5 energy), then poll `examine me` with no other
# command in between. Any rise proves a tick ran. If the clock is frozen it never
# rises while the session still answers commands, which is exactly the
# signature BK predicts.
#
# Do not go back to a mob fight or to "any unsolicited output". The start room
# holds no mob (mobs wander), and a bare newline gets no reply even on Linux, so
# that version reported a frozen clock on a healthy server (2026-11-02).
def energy_of(txt):
    m = re.search(r"Energy\s+(\d+)/\d+", txt)
    return int(m.group(1)) if m else None


if SCENARIO in ("all", "tick") and a is not None:
    try:
        a.wr("brace", 1.2)
        spent = energy_of(a.wr("examine me", 1.2))
        t0 = time.time()
        now = spent
        while spent is not None and time.time() - t0 < 15.0:
            time.sleep(2.5)
            now = energy_of(a.wr("examine me", 1.2))
            if now is not None and now > spent:
                break
        elapsed = time.time() - t0
        ticked = spent is not None and now is not None and now > spent
        if spent is None:
            detail = "could not read Energy from 'examine me'"
        elif ticked:
            detail = f"energy {spent} -> {now} within {elapsed:.1f}s"
        else:
            detail = f"energy stuck at {spent} for {elapsed:.0f}s — the clock looks frozen"
        record("BK tick advances", ticked, detail)
    except Exception as e:
        record("BK tick advances", False, f"exception: {e}")

# --- Scenario BJ: does a stalled client freeze everyone? -------------------
# Open a client, give it a long list of commands, and read none of the answers,
# while a second player in the same room keeps asking for something. A send that
# waits for the unread client parks the single-threaded loop, and the second
# player's replies stop.
#
# QEMU's SLIRP and the host's sockets buffer what the client does not read, so for
# the first megabytes the guest is never held up at all and ANY server passes. How
# far that goes depends on the host and on the link, so the scenario does not guess:
# every hundredth command is a `say`, which the bystander hears. While those marks
# keep coming the stalled client is still being served. When they have stopped and
# there are more to come, its output is backed up into the guest, and only what the
# bystander is told FROM THEN ON says anything about BJ.
#
# So a run in which that point is never reached fails, as inconclusive. On a slow
# link even 1.8.1, which does freeze, answers the bystander for the first two minutes.
STALL_MARKS = 120
STALL_LOOKS_PER_MARK = 100
STALL_WATCH_S = float(os.environ.get("STALL_WATCH_S", "120"))   # to get that far
STALL_HOLD_S = 15.0     # no mark for this long, with replies timed all the while
STALL_LIMIT_S = 3.0


def highest_mark(txt):
    seen = [int(m) for m in re.findall(r"mark (\d+)", txt)]
    return max(seen) if seen else 0


def reply_latency(c, give_up_s):
    """Seconds until `look` is answered with a room, or None if it was not.

    Not just any bytes: the bystander also hears the other client's marks, and one
    of those arriving first would hide a reply that never came.
    """
    c.rd(0.05)   # what is already here belongs to an earlier command
    n = len(c.buf)
    t0 = time.time()
    c.s.sendall(b"look\n")
    while time.time() - t0 < give_up_s:
        c.s.settimeout(max(0.01, give_up_s - (time.time() - t0)))
        try:
            d = c.s.recv(65536)
        except socket.timeout:
            return None
        if not d:
            return None
        c.buf += d.decode("utf-8", "replace")
        if "exits:" in c.buf[n:].lower():
            return time.time() - t0
    return None


if SCENARIO in ("all", "stall"):
    try:
        bystander = S()
        bystander.login("agnoswatch")
        bystander.rd(1.0)

        stalled = S(rcvbuf=4096)
        stalled.login("agnosstall")
        stalled.rd(1.0)
        before = len(stalled.buf)

        # The send runs on its own thread: it blocks once the server is behind, and
        # that must not hold up the measurement.
        script = b"".join(b"look\n" * STALL_LOOKS_PER_MARK + b"say mark %d\n" % k
                          for k in range(1, STALL_MARKS + 1))

        def ask():
            try:
                stalled.s.settimeout(STALL_WATCH_S + 120)
                stalled.s.sendall(script)
            except Exception:
                pass

        asker = threading.Thread(target=ask, daemon=True)
        asker.start()

        heard = 0          # the highest mark the bystander has heard
        slowest_gap = 0.0  # between two marks, while they still came
        worst = 0.0        # the slowest reply
        asked = 0          # replies since the last mark
        held = False
        start = last = time.time()
        while time.time() - start < STALL_WATCH_S and heard < STALL_MARKS:
            lat = reply_latency(bystander, 45.0)
            now = time.time()
            if lat is None:
                worst = None
                break
            worst = max(worst, lat)
            if worst >= STALL_LIMIT_S:
                break
            m = highest_mark(bystander.buf)
            if m > heard:
                slowest_gap = max(slowest_gap, now - last)
                heard, last, asked = m, now, 0
            asked += 1
            if now - last >= max(STALL_HOLD_S, 5 * slowest_gap):
                held = True
                break
            time.sleep(0.2)

        quiet = time.time() - last
        if worst is None:
            detail = f"bystander got NOTHING in 45s, after mark {heard} — the loop is stalled"
        elif worst >= STALL_LIMIT_S:
            detail = f"a reply took {worst:.1f}s — the loop stalled behind the unread client"
        elif not held:
            detail = (f"INCONCLUSIVE — the client that does not read was never held up "
                      f"({heard} of {STALL_MARKS} marks in {time.time() - start:.0f}s), so a quick "
                      f"bystander proves nothing; try a longer STALL_WATCH_S")
        else:
            detail = (f"slowest reply {worst:.3f}s; {asked} of them in the {quiet:.0f}s after the "
                      f"other client's output backed up, at mark {heard} of {STALL_MARKS}")
        ok = held and worst is not None and worst < STALL_LIMIT_S
        record("BJ bystander unaffected", ok, detail)

        # And the other half: it was held up, not cut off. Once it reads again its
        # answers carry on from where they stopped, with none missing: before mark N
        # there are N times a hundred rooms.
        if ok:
            t0 = time.time()
            quiet_since = t0
            while time.time() - t0 < 60 and time.time() - quiet_since < 5:
                n = len(stalled.buf)
                stalled.rd(0.5)
                if len(stalled.buf) > n:
                    quiet_since = time.time()
                if f"mark {STALL_MARKS}" in stalled.buf[-200:]:
                    break
            got = stalled.buf[before:]
            wrong = None
            top = 0
            for m in re.finditer(r"mark (\d+)", got):
                top = int(m.group(1))
                rooms = got[:m.start()].lower().count("exits:")
                if rooms != top * STALL_LOOKS_PER_MARK:
                    wrong = f"{rooms} rooms before mark {top}, not {top * STALL_LOOKS_PER_MARK}"
                    break
            record("BJ held, not cut off", wrong is None and top > heard,
                   wrong or f"{top * STALL_LOOKS_PER_MARK:,} rooms in {len(got):,} characters, none missing, "
                            f"up to mark {top} of {STALL_MARKS}")
        stalled.close()
        bystander.close()
    except Exception as e:
        record("BJ bystander unaffected", False, f"exception: {e}")

# --- Scenario: replies longer than one segment arrive whole ----------------
# The other half of BJ. AGNOS keeps one segment in flight per connection, so a
# server that moves on from a client leaves the rest of a long reply queued. If the
# client's next command then runs, its answer meets a queue that is not empty and
# what does not fit is dropped, and a close throws the queue away. Neither may
# happen to a client that IS reading, however long its round trip. A local link does
# not show it, so run this one with LINK_DELAY_US=40000 as well: a server that waits
# 20 ms and moves on passes without the delay, and with it 12 of the 40 rooms arrive
# and no farewell.
BURST_LOOKS = 40


def read_until(c, done, limit_s):
    """Read until `done(text so far)` or `limit_s`; returns the text."""
    n0 = len(c.buf)
    t0 = time.time()
    while time.time() - t0 < limit_s and not done(c.buf[n0:]):
        c.rd(0.2)
    c.rd(0.5)      # and anything that should not be there
    return c.buf[n0:]


if SCENARIO in ("all", "burst"):
    try:
        c = S()
        c.login("agnosburst")
        c.rd(1.0)
        trips = [reply_latency(c, 10.0) for _ in range(5)]
        if None not in trips:
            log(f"  a command's round trip: {sorted(trips)[2] * 1000:.0f} ms")
        c.rd(1.0)
        c.s.sendall(b"look\n" * BURST_LOOKS)
        said = read_until(c, lambda t: t.lower().count("exits:") >= BURST_LOOKS, 20)
        rooms = said.lower().count("exits:")
        record("burst replies whole", rooms == BURST_LOOKS,
               f"{rooms} of {BURST_LOOKS} room renders arrived")
        # A farewell behind more than one segment, with the close right after it.
        c.s.sendall(b"look\n" * 7 + b"quit\n")
        said = read_until(c, lambda t: "Farewell." in t, 10)
        rooms = said.lower().count("exits:")
        record("farewell before the close", "Farewell." in said and rooms == 7,
               f"{rooms} of 7 rooms, {len(said)} characters, ending {said[-24:].strip()!r}")
        c.close()
    except Exception as e:
        record("burst replies whole", False, f"exception: {e}")

# --- Scenario: persistence round-trip on a real kernel ---------------------
# running.md has declared AGNOS persistence unverified end-to-end since 1.7.8.
if SCENARIO in ("all", "persist") and a is not None:
    try:
        # Start from a fresh login. `a` has said nothing since the first scenarios,
        # and on a slow link that can be longer than the server's five idle minutes.
        try:
            a.wr("quit", 1.5)
        except OSError:
            pass
        a.close()
        time.sleep(1.5)
        a = S()
        a.login("agnosone")
        a.wr("get notice", 1.5)
        held = "notice" in a.wr("i", 1.5).lower()
        a.wr("quit", 1.5)
        a.close()
        time.sleep(1.5)
        b = S()
        b.login("agnosone")
        kept = held and "notice" in b.wr("i", 1.5).lower()
        # On FAIL, look in the guest's /data/players for a stranded <name>.cyml.tmp.
        # Before AGNOS 1.57.17 the ext2 rename could not replace an existing file,
        # so every save after a character's first was lost (item BV).
        if kept:
            detail = "inventory survived logout on a real kernel"
        elif held:
            detail = "inventory LOST across logout — the save did not publish (is the kernel older than 1.57.17?)"
        else:
            detail = "nothing to keep: the notice in the start room could not be picked up"
        record("persistence round-trip", kept, detail)
        b.close()
    except Exception as e:
        record("persistence round-trip", False, f"exception: {e}")

log("")
passed = sum(1 for _, ok, _ in results if ok)
log(f"=== {passed}/{len(results)} scenarios passed ===")
sys.exit(0 if passed == len(results) else 1)
