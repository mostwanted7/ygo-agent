"""Recorded self-play duels as one game (the two seats' folders, paired by meta.json's `match`): listed once, opened
from either folder, both seats' messages merged in time order, notes going to the right seat's folder, the demo of
both seats; and the moves of a player without decisions (`act` on events), which the panel's timeline stops at.
The browser checks at the bottom step through an opponent's turn and open a duel from its seat B folder."""

import json
import os
import shutil
import urllib.error
import urllib.request

import pytest

from ygo_agent.web import recorded, server as web
from ygo_agent.web.bus import BUS
from ygo_agent.web.demo import Demo
from ygo_agent.web.pics import PicStore
from ygo_agent.web.render import Renderer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FIXTURE = os.path.join(HERE, "..", "fixtures", "web", "native-place-game")  # a native seat vs a human
A_NAME, B_NAME = "2026-11-01_120000_blackwing-vs-galaxy", "2026-11-01_120000_galaxy-vs-blackwing"
LONE, ONE_AI = "2026-11-01_130000_blackwing-vs-saffira", "2026-11-01_110000_blackwing-vs-opponent"


def rows(folder):
    with open(os.path.join(folder, "game.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def write_rows(folder, rs):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "game.jsonl"), "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r) + "\n" for r in rs)


def seat_folder(games, src, name, seat, deck_name, shift=0.0, result=None, run="/runs/M01-g1"):
    """A copy of a logged game as seat `seat` ("A"/"B") of a self-play duel (its rows `shift` seconds later)."""
    dst = os.path.join(games, name)
    shutil.copytree(src, dst)
    with open(os.path.join(dst, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    meta.update(deck=deck_name.lower(), deck_name=deck_name, mode="selfplay", opponent="?",
                match={"run": run, "match": 1, "game": 1, "seat": seat, "replay": "replay.yrpX"})
    if result:
        meta["result"] = result
    with open(os.path.join(dst, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f)
    if shift:
        write_rows(dst, [{**r, "ts": round(r["ts"] + shift, 4)} for r in rows(dst)])
    return dst


@pytest.fixture
def duel(played, tmp_path):
    """games/: both seats of one self-play duel (the same logged game; seat B's rows a little later), seat A of
    another duel whose seat B logged elsewhere, and a one-AI game (no `match`)."""
    game_dir, _ = played
    games = str(tmp_path / "duels")
    os.makedirs(games)
    seat_folder(games, game_dir, A_NAME, "A", "Blackwing", result="loss")
    seat_folder(games, game_dir, B_NAME, "B", "Galaxy", shift=0.0005, result="win")
    seat_folder(games, game_dir, LONE, "A", "Blackwing", run="/runs/other")
    shutil.copytree(game_dir, os.path.join(games, ONE_AI))
    os.symlink(A_NAME, os.path.join(games, "latest"))
    return games


def key_of(m):
    return m["type"], m.get("id"), (m.get("decision") or {}).get("id"), (m.get("ev") or {}).get("e")


# ---------------------------------------------------------------- pairing and listing

def test_seat_folders_pair_by_their_match(duel):
    lib = recorded.Library(duel)
    pair = {0: A_NAME, 1: B_NAME}
    assert lib.pair(A_NAME) == lib.pair(B_NAME) == pair
    assert lib.seat_of(A_NAME) == (A_NAME, 0) and lib.seat_of(B_NAME) == (A_NAME, 1)
    assert lib.folder(A_NAME, 1) == lib.folder(B_NAME, 1) == os.path.join(duel, B_NAME)
    assert lib.folder(B_NAME, 0) == os.path.join(duel, A_NAME)
    for single in (LONE, ONE_AI):  # seat B logged elsewhere; no match at all
        assert lib.pair(single) is None and lib.seat_of(single) == (single, 0)
        assert lib.folder(single, 1) == os.path.join(duel, single)
    assert recorded.find_pair(os.path.join(duel, B_NAME)) == {0: os.path.join(duel, A_NAME),
                                                              1: os.path.join(duel, B_NAME)}
    assert recorded.find_pair(os.path.join(duel, LONE)) is None


def test_two_seats_of_a_duel_are_one_entry(duel):
    lib = recorded.Library(duel)
    listing = lib.list()
    assert [g["name"] for g in listing] == [LONE, A_NAME, ONE_AI]  # newest first, the pair under seat A's folder
    assert lib.count() == 3 and len(lib.names()) == 4
    pair = listing[1]
    one = lib.summary(A_NAME)
    assert pair["game_id"] == f"rec:{A_NAME}" and pair["folders"] == [A_NAME, B_NAME] and pair["latest"]
    assert pair["title"] == "Blackwing vs Galaxy" and pair["winner"] == "Galaxy"
    assert [(s["seat"], s["name"], s["deck_name"], s["result"]) for s in pair["seats"]] == [
        (0, A_NAME, "Blackwing", "loss"), (1, B_NAME, "Galaxy", "win")]
    assert all(s["label"] for s in pair["seats"])
    assert pair["decisions"] == 2 * one["decisions"] and pair["turns"] == one["turns"]
    assert pair["deck_name"] == "Blackwing" and pair["result"] == "loss"  # seat A's side, as a folder entry has it
    assert lib.game(B_NAME) == {k: v for k, v in pair.items() if k != "latest"}
    assert lib.summary(B_NAME)["name"] == B_NAME  # a folder's own summary stays (a deck's page lists its seat)
    assert not listing[0].get("seats") and not listing[2].get("seats")


# ---------------------------------------------------------------- merged messages

def test_both_seats_merge_in_time_order(duel, db):
    lib = recorded.Library(duel)
    msgs = lib.load(B_NAME, db)
    assert [key_of(m) for m in msgs] == [key_of(m) for m in lib.load(A_NAME, db)]
    assert {m["game_id"] for m in msgs} == {f"rec:{A_NAME}"} and {m["seat"] for m in msgs} == {0, 1}
    assert all(x["ts"] <= y["ts"] for x, y in zip(msgs, msgs[1:]))
    for seat, name in ((0, A_NAME), (1, B_NAME)):  # each seat: exactly its folder's messages, in its order
        alone = recorded.load_game(os.path.join(duel, name), db)
        mine = [m for m in msgs if m["seat"] == seat]
        assert [key_of(m) for m in mine] == [key_of(m) for m in alone]
        assert [m.get("text") for m in mine if m["type"] == "event"] == [m.get("text") for m in alone
                                                                          if m["type"] == "event"]
        start = next(m for m in mine if m["type"] == "game_start")
        assert start["dir"] == os.path.abspath(os.path.join(duel, name)) and start["name"] == name
        assert next(m for m in mine if m["type"] == "game_end")["result"] == "win"  # the copied log's own win
    decisions = [m for m in msgs if m["type"] == "decision"]
    assert {m["seat"] for m in decisions} == {0, 1}
    assert next(m for m in msgs if m["type"] == "meta" and m["seat"] == 1)["deck_name"] == "Galaxy"


def snapshot(turn, hand):
    side = {"lp": 8000, "deck": 30, "extra": [], "gy": [], "ban": [], "mz": [None] * 7, "sz": [None] * 8,
            "hand": [{"id": hand, "c": 0, "l": 2, "s": 0, "p": 10}]}
    return {"turn": turn, "turn_player": 0, "phase": 4, "me": side, "opp": {**side, "hand": []}, "chain": []}


def test_a_snapshot_both_seats_logged_is_kept_once(tmp_path, db):
    """Each seat logs a spectator snapshot at every prompt. The other seat's copy of the same moment goes, unless
    that seat logged events since the copy kept (they would be applied twice when its board is shown)."""
    s1, s2 = snapshot(1, 111), snapshot(2, 222)
    draw = {"t": "event", "e": "draw", "player": 0, "count": 1}
    a = [{"ts": 1.0, "kind": "spectator_state", "msg": {"state": s1}},
         {"ts": 1.5, "kind": "spectator_state", "msg": {"state": s1}},    # the same seat again: kept
         {"ts": 2.0, "kind": "event", "msg": draw},
         {"ts": 3.0, "kind": "spectator_state", "msg": {"state": s2}}]
    b = [{"ts": 1.6, "kind": "spectator_state", "msg": {"state": recorded.opposite_state(s1)}},  # A's: dropped
         {"ts": 2.5, "kind": "event", "msg": draw},
         {"ts": 3.05, "kind": "event", "msg": draw},                                     # logged after A's s2
         {"ts": 3.1, "kind": "spectator_state", "msg": {"state": recorded.opposite_state(s2)}},  # so it stays
         {"ts": 4.0, "kind": "spectator_state", "msg": {"state": recorded.opposite_state(s1)}}]  # another board
    write_rows(str(tmp_path / "a"), a)
    write_rows(str(tmp_path / "b"), b)
    msgs = recorded.load_match({0: str(tmp_path / "a"), 1: str(tmp_path / "b")}, db, "a")
    kept = [(m["seat"], m["ts"]) for m in msgs if m["type"] == "spectator_state"]
    assert kept == [(0, 1.0), (0, 1.5), (0, 3.0), (1, 3.1), (1, 4.0)]
    assert recorded.opposite_state(recorded.opposite_state(s2)) == s2


# ---------------------------------------------------------------- the server: opening, listing, notes

@pytest.fixture
def panel(cfg, db, duel, tmp_path, quiet_bus):
    store = PicStore(str(tmp_path / "edopro"), db=db, cache_dir=str(tmp_path / "cache"), fetch=False)
    srv = web.start(cfg, db, port=0, games_dir=duel, pics=store)
    srv.games = duel
    yield srv
    srv.stop()


def get(srv, path):
    with urllib.request.urlopen(srv.url.rstrip("/") + path, timeout=10) as r:
        return json.loads(r.read())


def note(srv, body):
    req = urllib.request.Request(srv.url + "api/feedback", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_either_folder_opens_the_whole_duel(panel):
    games = get(panel, "/api/games")["recorded"]
    assert [g["name"] for g in games] == [LONE, A_NAME, ONE_AI]
    a, b = get(panel, f"/api/recorded/{A_NAME}"), get(panel, f"/api/recorded/{B_NAME}")
    assert (a["game_id"], a["seat"], b["game_id"], b["seat"]) == (f"rec:{A_NAME}", 0, f"rec:{A_NAME}", 1)
    assert a["messages"] == b["messages"] and b["name"] == B_NAME and b["summary"]["title"] == "Blackwing vs Galaxy"
    one = get(panel, f"/api/recorded/{ONE_AI}")
    assert (one["game_id"], one["seat"]) == (f"rec:{ONE_AI}", 0) and {m["seat"] for m in one["messages"]} == {0}


def test_a_note_goes_to_its_seats_folder(panel):
    b_dir, a_dir = os.path.join(panel.games, B_NAME), os.path.join(panel.games, A_NAME)
    decide = next(r["msg"] for r in rows(b_dir) if r["kind"] == "decide" and r["msg"]["kind"] != "game_over"
                  and (r["msg"].get("state") or {}).get("turn"))
    did, turn = decide["id"], decide["state"]["turn"]
    status, out = note(panel, {"game_id": f"rec:{A_NAME}", "seat": 1, "decision": did, "text": "seat B's note"})
    assert status == 200 and out["file"] == os.path.join(b_dir, "feedback.md")
    assert out["context"] == f"turn {turn}, right after decision #{did}"
    with open(out["file"], encoding="utf-8") as f:
        assert f.read() == f"- (turn {turn}, right after decision #{did}; from Web panel) seat B's note\n"
    assert not os.path.exists(os.path.join(a_dir, "feedback.md"))
    status, out = note(panel, {"game_id": f"rec:{A_NAME}", "seat": 0, "decision": did, "text": "seat A's"})
    assert status == 200 and out["file"] == os.path.join(a_dir, "feedback.md")
    status, out = note(panel, {"game_id": f"rec:{B_NAME}", "seat": 1, "text": "an old link's"})  # B's own id
    assert status == 200 and out["file"] == os.path.join(b_dir, "feedback.md")
    pair = next(g for g in get(panel, "/api/games")["recorded"] if g["name"] == A_NAME)
    assert pair["notes"] == 3 and [s["notes"] for s in pair["seats"]] == [1, 2]
    msgs = get(panel, f"/api/recorded/{B_NAME}")["messages"]
    acks = [(m["seat"], m["text"]) for m in msgs if m["type"] == "feedback_ack"]
    assert (1, "seat B's note") in acks and (0, "seat A's") in acks


def test_the_demo_plays_both_seats(duel, db, bus):
    demo = Demo(os.path.join(duel, B_NAME), db, speed=10000)
    assert demo.name == A_NAME and {m["seat"] for m in demo.messages} == {0, 1}
    demo.play_once()
    msgs = bus.backlog(demo.game_id)
    assert len(msgs) == len(demo.messages) + 2  # each seat's result, published at the end
    assert [m["seat"] for m in msgs[-2:]] == [0, 1] and all(m["type"] == "meta" and m["result"] for m in msgs[-2:])
    (game,) = [g for g in bus.games() if g["game_id"] == demo.game_id]
    assert game["title"] == "Blackwing vs Galaxy" and not game["live"]
    assert {s["dir"] for s in game["seats"]} == {os.path.abspath(os.path.join(duel, n)) for n in (A_NAME, B_NAME)}


# ---------------------------------------------------------------- moves: the `act` of events

def test_events_carry_the_move_they_are(db):
    r = Renderer(db)
    code = next(iter(db.cards))
    name = f'"{db.name(code)}"'
    ev = lambda e, **f: r({"type": "event", "game_id": "g", "seat": 0, "ev": {"t": "event", "e": e, **f}})  # noqa: E731
    hand, to_m = {"c": 1, "l": 2, "s": 0, "p": 10}, {"c": 1, "l": 4, "s": 2, "p": 1}
    cases = [
        (ev("new_turn", turn=3, player=1), {"kind": "turn", "player": 1, "text": "Turn 3"}),
        (ev("summoning", id=code, to=to_m, special=False, window=True),
         {"kind": "summon", "player": 1, "text": f"Normal Summons {name}"}),
        (ev("summoned", id=code, to=to_m, special=False), None),  # the same Summon: no second stop
        (ev("summoning", id=code, to={**to_m, "c": 0}, special=True, window=False),
         {"kind": "summon", "player": 0, "text": f"Special Summons {name}"}),
        (ev("summoning", id=code, to=to_m, special=False, window=True, flip=True),
         {"kind": "summon", "player": 1, "text": f"Flip Summons {name}"}),
        (ev("move", id=0, **{"from": hand, "to": {"c": 1, "l": 8, "s": 1, "p": 10}}, reason=0),
         {"kind": "set", "player": 1, "text": "Sets a Spell/Trap"}),
        (ev("move", id=0, **{"from": hand, "to": {"c": 1, "l": 4, "s": 0, "p": 8}}, reason=0),
         {"kind": "set", "player": 1, "text": "Sets a monster"}),
        (ev("move", id=code, **{"from": hand, "to": {"c": 1, "l": 8, "s": 1, "p": 5}}, reason=0), None),  # activated
        (ev("move", id=code, **{"from": {"c": 0, "l": 1, "s": 0, "p": 10}, "to": {"c": 0, "l": 2, "s": 0, "p": 10}},
            reason=0x40), None),
        (ev("chaining", id=code, card={**to_m, "id": code}, player=1, desc=0, link=1),
         {"kind": "activate", "player": 1, "text": f"activates {name}"}),
        (ev("attack", attacker={**to_m, "id": code}, target=None),
         {"kind": "attack", "player": 1, "text": f"attacks directly with {name}"}),
        (ev("attack", attacker={**to_m, "id": code}, target={"id": 0, "c": 0, "l": 4, "s": 1, "p": 8}),
         {"kind": "attack", "player": 1, "text": f"attacks a face-down monster with {name}"}),
        (ev("draw", player=1, count=1), None),
        (ev("new_phase", phase=4, player=1), None),
    ]
    for msg, want in cases:
        assert msg.get("act") == want, msg["ev"]


def test_a_game_against_a_human_has_their_moves(db):
    """The fixture game: a native seat (seat 0) against a human, who never decides. Their Sets on turn 2, their
    Summon and attack on turn 6 and their activations in between are marked as their moves (player 1)."""
    msgs = recorded.load_game(FIXTURE, db)
    moves, turn = [], 0
    for m in msgs:
        if m["type"] == "event" and m["ev"]["e"] == "new_turn":
            turn = m["ev"]["turn"]
        if m.get("act") and m["act"]["player"] == 1:
            moves.append((turn, m["act"]["kind"]))
    assert moves[:1] == [(1, "activate")]
    assert [k for t, k in moves if t == 2] == ["turn", "set", "set", "set", "set"]
    assert [k for t, k in moves if t == 6] == ["turn", "summon", "attack"]
    assert [t for t, k in moves if k == "turn"] == [2, 4, 6]


REAL_DUELS = os.path.join(ROOT, "games", "tournament-2026-11-23-bo3", "logs")


@pytest.mark.skipif(not os.path.isdir(REAL_DUELS), reason="no tournament logs on this machine")
def test_real_self_play_logs_pair_up(db):
    lib = recorded.Library(REAL_DUELS)
    names, listing = lib.names(), lib.list()
    paired = [g for g in listing if g.get("seats")]
    assert len(names) == len(listing) + len(paired) and paired
    first = paired[0]
    msgs = lib.load(first["folders"][1], db)
    assert {m["seat"] for m in msgs if m["type"] == "decision"} == {0, 1}
    snapshots = sum(1 for n in first["folders"] for r in rows(os.path.join(REAL_DUELS, n))
                    if r["kind"] == "spectator_state")
    assert 0 < sum(1 for m in msgs if m["type"] == "spectator_state") < snapshots


# ---------------------------------------------------------------- in a browser

@pytest.fixture
def browser_panel(cfg, db, duel, tmp_path, quiet_bus):
    from test_web_browser import browser_or_skip
    browser_or_skip()
    shutil.copytree(FIXTURE, os.path.join(duel, "2026-10-21_101010_saffira-vs-opponent"))
    store = PicStore(str(tmp_path / "edopro"), db=db, cache_dir=str(tmp_path / "cache"), fetch=False)
    srv = web.start(cfg, db, port=0, games_dir=duel, pics=store)
    srv.games = duel
    yield srv
    srv.stop()
    BUS.reset()


TL = ("(() => { const g = app.game, r = currentRec(g); return {stop: !!(r && r.stop), kind: r && r.stop ? r.act.kind : "
      "null, id: r && !r.stop ? r.d.id : null, seat: r ? r.seat : null, turn: r ? recTurn(r) : null, "
      "label: document.querySelector('#tl-label').textContent, url: location.search, "
      "current: (document.querySelector('#stream .current') || {}).className || '', "
      "oppSets: app.board.opp.sz.slice(0, 5).filter(Boolean).length, board: app.board.turn, "
      "picked: [...document.querySelectorAll('.zone.picked')].length, errors: app.renderErrors || 0}; })()")


@pytest.mark.integration
def test_stepping_through_the_opponents_turn(browser_panel, tmp_path):
    from test_web_browser import run_check
    url = f"{browser_panel.url}?game=rec:2026-10-21_101010_saffira-vs-opponent&d=5"
    steps = [
        {"wait": "app.game && app.game.stops.length > 0 && app.board"},
        {"eval": TL},                                    # decision #5, turn 1
        {"eval": "step(1)"}, {"eval": TL},               # turn 2 starts: the opponent's
        {"eval": "step(1)"}, {"eval": TL},               # their first Set
        {"eval": "(step(1), step(1), step(1))"}, {"eval": TL},  # the fourth
        {"eval": "step(1)"}, {"eval": TL},               # turn 3 is ours: decision #6
        {"eval": "step(-1)"}, {"eval": TL},              # back on the fourth Set
        {"eval": "[...document.querySelectorAll('#stream .mv')].filter(e => !e.classList.contains('future')).length"},
        {"eval": "document.querySelectorAll('#ticks .tick.mv').length === app.game.stops.length"},
    ]
    values = run_check(url, steps, tmp_path)
    d5, turn2, set1, set4, d6, back = values[1], values[3], values[5], values[7], values[9], values[11]
    assert (d5["id"], d5["turn"], d5["stop"]) == (5, 1, False)
    assert turn2["kind"] == "turn" and turn2["turn"] == 2 and "turnsep" in turn2["current"]
    assert turn2["label"].startswith("Opponent · Turn start") and "stop=" in turn2["url"]
    assert set1["kind"] == "set" and set1["oppSets"] == 1 and "mv" in set1["current"] and set1["picked"] == 1
    assert set4["kind"] == "set" and set4["oppSets"] == 4 and set4["board"] == 2
    assert (d6["id"], d6["turn"], d6["stop"]) == (6, 3, False)
    assert back == set4
    assert values[12] >= 5 and values[13] is True
    assert all(v["errors"] == 0 for v in (d5, turn2, set1, set4, d6, back))
    # The URL of a stop opens the game on it again.
    again = run_check(f"{browser_panel.url}{set4['url']}", [{"wait": "app.game && app.board"}, {"eval": TL}], tmp_path)
    assert again[1]["kind"] == "set" and again[1]["oppSets"] == 4 and again[1]["url"] == set4["url"]


@pytest.mark.integration
def test_a_duel_opened_from_seat_bs_folder(browser_panel, tmp_path):
    from test_web_browser import run_check
    b_dir = os.path.join(browser_panel.games, B_NAME)
    did = [r["msg"]["id"] for r in rows(b_dir) if r["kind"] == "decide" and r["msg"]["kind"] not in ("place", "game_over")][2]
    state = ("({seat: app.seat, multi: app.game.multi, id: app.game.id, stops: timeline(app.game).filter(r => r.stop).length, "
             "cur: [currentRec(app.game).seat, currentRec(app.game).d.id], url: location.search, "
             "tabs: document.querySelectorAll('#seat-tabs button').length, bottom: document.querySelector('#side-me .nm b').textContent, "
             "errors: app.renderErrors || 0})")
    values = run_check(f"{browser_panel.url}?game=rec:{B_NAME}&d={did}", [
        {"wait": "app.game && app.board && app.game.multi"},
        {"eval": state},
        {"eval": "document.querySelector('#seat-tabs [data-seat=\"0\"]').click()"},
        {"eval": state},
    ], tmp_path)
    b, a = values[1], values[3]
    assert b["seat"] == 1 and b["multi"] and b["id"] == f"rec:{A_NAME}" and b["stops"] == 0
    assert b["cur"] == [1, did] and b["bottom"] == "Galaxy" and b["tabs"] == 2 and b["errors"] == 0
    assert f"game=rec%3A{A_NAME}" in b["url"] and "seat=1" in b["url"] and f"d={did}" in b["url"]
    assert a["seat"] == 0 and a["bottom"] == "Blackwing" and a["cur"] == [1, did]
    assert "ds=1" in a["url"] and "seat=" not in a["url"]
