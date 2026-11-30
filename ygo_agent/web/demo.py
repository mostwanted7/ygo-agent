"""Demo mode: a recorded game published to the bus at a watchable pace, as if it were being played right now (for
trying the panel out, and for recording the README's GIF)."""

import os
import threading
import time

from .bus import BUS
from .recorded import find_pair, load_game, load_match

QUIET_EVENTS = ("chain_end", "draw", "chat", "room")
FINAL_META = ("result", "ended", "stats")


def pace(prev, msg):
    """Seconds to wait before `msg` at speed 1: roughly the real rhythm, squeezed so nothing drags."""
    kind = msg.get("type")
    if kind == "event":
        e = (msg.get("ev") or {}).get("e")
        if e == "new_turn":
            return 1.6
        if e in QUIET_EVENTS or not msg.get("text"):
            return 0.05
        return 0.6 if e in ("attack", "chaining", "summoning", "damage", "win") else 0.35
    if kind == "decision":
        hidden = (msg.get("decision") or {}).get("kind") == "place"
        return 0.05 if hidden else 0.5
    if kind == "reply":
        if prev and prev.get("type") == "decision" and (prev.get("decision") or {}).get("kind") == "place":
            return 0.05
        if msg.get("source") in ("backend", "pilot", "human"):  # the "thinking" the panel shows, then time to read
            return min(max(msg.get("seconds") or 1.0, 1.0), 6.0) + (1.2 if msg.get("why") else 0)
        return 0.4
    if kind in ("advice", "human_choice"):
        return 0.8
    return 0


class Demo:
    """One seat's folder; for a self-play duel whose other seat logged next to it, both seats (as the live panel
    showed them)."""

    def __init__(self, game_dir, db, speed=2.0, bus=BUS, loop=False):
        self.game_dir = game_dir
        pair = find_pair(os.path.realpath(game_dir))
        if pair:
            self.name = os.path.basename(pair[0])
            self.messages = load_match(pair, db, self.name)
        else:
            self.name = os.path.basename(os.path.realpath(game_dir))
            self.messages = load_game(game_dir, db, self.name)
        self.speed = max(float(speed), 0.01)
        self.bus = bus
        self.loop = loop
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.game_id = None

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            self.play_once()
            if not self.loop:
                return
            self.stop_event.wait(5)

    def play_once(self):
        self.game_id = f"demo:{self.name}:{int(time.time())}"
        prev, outcome = None, {}
        for msg in self.messages:
            if self.stop_event.wait(pace(prev, msg) / self.speed):
                return
            out = {k: v for k, v in msg.items() if k not in ("seq", "recorded")}
            out.update(game_id=self.game_id, ts=round(time.time(), 3))
            if out["type"] == "game_start":
                out["demo"] = True
            elif out["type"] == "meta":
                # A finished game's meta.json knows the result; the demo is live until its game_end.
                outcome.setdefault(out.get("seat", 0), {}).update({k: out.pop(k) for k in FINAL_META if k in out})
            self.bus.publish(out)
            prev = msg
        for seat, final in sorted(outcome.items()):
            if final:
                self.bus.publish({"type": "meta", "game_id": self.game_id, "seat": seat, "ts": round(time.time(), 3),
                                  **final})
