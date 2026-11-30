"""The decision flow end to end with a scripted backend: fixtures, logging, Bo3 routing, chat."""

import json
import os

import pytest

from helpers import CASES, case_id, load_case
from ygo_agent.agent.bridge_server import Match, Runtime
from ygo_agent.agent.brain import DuelBrain
from ygo_agent.agent.profile import Profile


def run(brain, messages, scripted):
    replies = []
    for m in messages:
        m = json.loads(json.dumps(m))
        if m.get("t") == "event":
            brain.on_event(m)
        else:
            scripted["decision"] = m
            replies.append(brain.on_decide(m))
    return replies


def records(game_dir):
    with open(os.path.join(game_dir, "game.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f]


@pytest.mark.parametrize("path", CASES, ids=case_id)
def test_fixture_plays_through(path, db, cfg, scripted):
    case = load_case(path)
    profile = Profile(path.split(os.sep)[-3], db, cfg)
    brain = DuelBrain(cfg, db, profile, prewarm=False)
    replies = run(brain, case["messages"], scripted)
    brain.close()
    decisions = [m for m in case["messages"] if m.get("t") == "decide"]
    assert [r["id"] for r in replies] == [d["id"] for d in decisions]
    for d, r in zip(decisions, replies):
        if r["choice"] is not None and d["kind"] == "announce_card":
            assert r["choice"][0] in d["options"]  # announce_card replies with the card id itself
        elif r["choice"] is not None and d["kind"] == "select_unselect":
            assert len(r["choice"]) <= 1  # one pick per prompt; the rest is planned
    assert all(r["say"] is None for r in replies)
    # Every decision got its reply logged, with where it came from.
    recs = records(brain.log.dir)
    logged = [r["msg"] for r in recs if r["kind"] == "reply"]
    assert [r["id"] for r in logged] == [d["id"] for d in decisions]
    assert all(r["source"] for r in logged)
    # The prompt is model-neutral and states the configured rules.
    system = scripted["sessions"][0].system_prompt
    assert system.startswith("You are an expert Yu-Gi-Oh! duelist") and "Master Rule 3" in system
    assert "Master Rule 5" not in system and "You are Claude" not in system
    assert "# General strategy" in system and "Quick-Play Spell" in system
    prompts = [p for session in scripted["sessions"] for p in session.prompts]
    assert any("STILL IN YOUR DECK" in p for p in prompts if "CURRENT STATE" in p)


def test_room_flags_set_the_rules(db, cfg, scripted):
    profile = Profile("saffira", db, cfg)
    brain = DuelBrain(cfg, db, profile, prewarm=False, room={"t": "event", "e": "room", "duel_flags": 0x2E800})
    assert brain.rules_key == "MR5"
    assert "Master Rule 5" in brain.system_prompt
    brain.close()


def test_feedback_note_and_spectator_chat(db, cfg, scripted):
    profile = Profile("saffira", db, cfg)
    brain = DuelBrain(cfg, db, profile, prewarm=False)
    brain.on_event({"t": "event", "e": "chat", "player": 1, "position": 0, "message": "!save Veiler", "source": "duelist"})
    brain.on_event({"t": "event", "e": "chat", "player": 0, "position": 0, "message": "my own line", "source": "duelist"})
    brain.on_event({"t": "event", "e": "chat", "player": 7, "position": 0, "message": "nice", "source": "spectator"})
    brain.on_event({"t": "event", "e": "chat", "player": 8, "position": 0, "message": "joined", "source": "system"})
    assert brain.reply({"id": 1, "kind": "game_over"}, None, "game_over")["say"] is None
    assert brain.history == ['A spectator says in chat: "nice"']
    with open(os.path.join(brain.log.dir, "feedback.md"), encoding="utf-8") as f:
        assert "save Veiler" in f.read()
    brain.close()


def ev(e, **fields):
    return {"t": "event", "e": e, **fields}


def test_match_starts_a_fresh_game_for_each_game_of_a_bo3(db, cfg, scripted):
    cfg["chat"] = "banter"  # even a caller bypassing load_config cannot restore outgoing chat
    profile = Profile("saffira", db, cfg)
    match = Match(Runtime(cfg, db, profile), prewarm=False)
    state = {"turn": 1, "turn_player": 0, "phase": 4, "chain": [],
             "me": {"lp": 8000, "hand": [], "mz": [], "sz": [], "gy": [], "ban": [], "deck": 30, "extra": []},
             "opp": {"lp": 8000, "hand": [], "mz": [], "sz": [], "gy": [], "ban": [], "deck": 30, "extra": []}}

    def decide(i, kind="position", **fields):
        d = {"t": "decide", "id": i, "kind": kind, "state": state, "card_id": 56350972, "options": [1], **fields}
        scripted["decision"] = d
        return match.on_message(d)

    assert match.on_message(ev("room", duel_flags=858112, best_of=3)) is None
    assert decide(1, "go_first", options=[])["choice"] == [1]
    match.on_message(ev("start", first=True, lp=[8000, 8000], names=["Agent", "Rival"]))
    game1 = match.brain
    reply = decide(2)
    assert reply["choice"] == [0] and reply["say"] is None
    match.on_message(ev("win", result=1, reason=1))
    end = decide(3, "game_over", result=1, reason=1)
    assert end["choice"] is None and end["say"] is None
    match.on_message(ev("chat", player=1, position=0, message="!good game", source="duelist"))
    assert match.brain is game1  # a note typed after the game still belongs to it
    decide(1)  # game 2: decision ids restart, and a new brain/log takes over
    game2 = match.brain
    assert game2 is not game1 and game2.room["duel_flags"] == 858112
    match.on_message(ev("start", first=False, lp=[8000, 8000], names=["Agent", "Rival"]))
    assert match.brain is game2 and game2.started
    match.close()
    assert game1.log.dir != game2.log.dir
    assert game1.log.dir.endswith("-vs-rival") and "-vs-rival" in game2.log.dir
    assert os.path.exists(os.path.join(game1.log.dir, "feedback.md"))
    assert not os.path.exists(os.path.join(game2.log.dir, "feedback.md"))
    kinds = [r["kind"] for r in records(game1.log.dir)]
    assert kinds[0] == "event" and "reply" in kinds
    with open(os.path.join(game1.log.dir, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    assert meta["deck"] == "saffira" and meta["result"] == "loss" and meta["opponent"] == "Rival"
    assert meta["rules"] == "MR3"
    latest = os.path.join(cfg["games_dir"], "latest")
    assert os.path.realpath(latest) == os.path.realpath(game2.log.dir)


def test_summon_lines_in_the_history(db, cfg, scripted):
    """A Summon that went through at once is one line; one with a decision in its window reads as in progress there,
    then as succeeded; game.md gets the same lines."""
    profile = Profile("saffira", db, cfg)
    brain = DuelBrain(cfg, db, profile, prewarm=False)
    code = profile.main[0]
    name = db.name(code)
    to = {"c": 1, "l": 4, "s": 2, "p": 1}
    state = {"turn": 2, "turn_player": 1, "phase": 4, "chain": [],
             "me": {"lp": 8000, "hand": [], "mz": [None] * 7, "sz": [None] * 8, "gy": [], "ban": [], "deck": 30,
                    "extra": []},
             "opp": {"lp": 8000, "hand": [], "mz": [None] * 7, "sz": [None] * 8, "gy": [], "ban": [], "deck": 30,
                     "extra": []}}
    brain.on_event(ev("start", first=True, lp=[8000, 8000], names=["Agent", "Rival"]))
    brain.on_event(ev("summoning", id=code, to=to, special=True, window=True))
    brain.on_event(ev("summoned", id=code, to=to, special=True))
    assert brain.history[-1] == f'Opponent Special Summons "{name}" to M3 (face-up Attack).'
    brain.on_event(ev("summoning", id=code, to=to, special=True, window=True))
    d = {"t": "decide", "id": 1, "kind": "chain", "forced": False, "state": state,
         "options": [{"a": "activate", "card": {"id": code, "c": 0, "l": 2, "s": -1, "p": 0}, "desc": 0}]}
    scripted["decision"] = d
    brain.on_decide(d)
    prompt = scripted["sessions"][0].prompts[-1]
    assert f'Opponent is Special Summoning "{name}" to M3, face-up Attack (not complete yet' in prompt
    brain.on_event(ev("summoned", id=code, to=to, special=True))
    assert brain.history[-1] == f'Opponent\'s Special Summon of "{name}" succeeded.'
    brain.close()
    with open(os.path.join(brain.log.dir, "game.md"), encoding="utf-8") as f:
        md = f.read()
    assert md.count("Special Summons") == 1 and md.index("is Special Summoning") < md.index("**Decision #1**") < \
        md.index("succeeded")


def test_deck_left_is_the_decklist_minus_what_can_be_seen(db, cfg):
    """The STILL IN YOUR DECK line: the Main Deck minus our visible cards (hand, field and its materials, GY,
    banished, ours the opponent controls); a card the opponent owns doesn't count, an unseen one stays in."""
    from ygo_agent.agent.brain import deck_left
    from ygo_agent.agent.describe import Describer
    from ygo_agent.agent.profile import Profile
    profile = Profile("saffira", db, cfg)
    a, b = profile.main[0], next(i for i in profile.main if i != profile.main[0])
    count = profile.main.count(a)
    empty = {"hand": [], "mz": [None] * 7, "sz": [None] * 8, "gy": [], "ban": [], "extra": []}
    me = {**empty, "hand": [{"id": a}], "gy": [{"id": b, "own": 1}], "deck": len(profile.main) - 4, "lp": 8000}
    me["mz"] = [{"id": 0, "ov": [b]}] + [None] * 6
    opp = {**empty, "sz": [{"id": a, "own": 0}] + [None] * 7, "deck": 40, "lp": 8000}
    left = deck_left(profile, {"me": me, "opp": opp})
    # a: one in hand, one we own on their field; b: one as material (the GY copy is the opponent's)
    assert len(left) == len(profile.main) - 3 and left.count(a) == count - min(count, 2)
    assert left.count(b) == profile.main.count(b) - 1
    state = {"me": me, "opp": opp, "turn": 2, "turn_player": 0, "phase": 4}
    assert "STILL IN YOUR DECK" not in Describer(db).state(state)  # only when the caller knows the decklist
    text = Describer(db).state(state, left)
    line = next(l for l in text.splitlines() if l.startswith("STILL IN YOUR DECK"))
    assert (db.name(b) in line) == (b in left) and "1 of these is not in the Deck" in line  # the deck holds one fewer
