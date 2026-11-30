# Changelog

## 0.1.0 beta 4 (2026-11-30)

The last beta: the next release is 1.0.

**Play**
- Play any deck in EDOPro's deck folder without training it first. Every deck list in the web app (Duel the agent,
  both seats of AI vs AI, Watch it teach, Get coached) has an **Untrained: your EDOPro decks** group: the `.ydk`
  files no trained deck plays (the same file or the same card list). The agent plays them with no playbook; its
  prompt tells it to work out the deck's starters, extenders, search targets, bosses and interruptions from the
  decklist and card texts. Notes from those games are saved, but `learn` needs a trained deck.
- The state the agent reads at each decision lists the cards still in its Main Deck: the decklist minus the copies
  it can see in hand, on the field (Xyz materials included), in the GY, banished, or under the opponent's control.
  This applies to every deck and mode.

## 0.1.0 beta 3 (2026-11-30)

**Replays**
- A recorded AI vs AI game is one game in the web app, as it was live: both AIs' decisions and reasoning in order,
  listed once as "A vs B" with the winner marked, instead of one entry per seat that each showed only one side.
  Opening it from either seat's folder puts that seat at the bottom; a note goes to that seat's `feedback.md`.
- The other player's moves are steps on the timeline, live and recorded: a player who makes no decisions on the
  panel (you in `play`, a WindBot deck AI, the opponent in a coach game) gets a step at the start of their turn and
  one per Summon, Set, activation and attack, so stepping through a game no longer jumps from your turn 1 to turn 3.
- The board turns a Flip Summoned monster face-up and resets the phase at a new turn.

**Play**
- `solo` (duel yourself from two EDOPro windows, no AI) is removed: EDOPro does that by itself. ygo-agent refuses a
  duel between two human seats (`selfplay --a human --b human`, the arena's low-level `host`).
- Removed agent chat, including canned banter and feedback acknowledgments. Human `!notes` still save to the
  game log. Legacy `--chat` flags and config values are accepted but cannot enable chat.
- Games no longer crash when EDOPro's updater rewrites the core library mid-game: the core is loaded from a
  private copy (in `~/.cache/ygo-agent/core`, the newest three kept).
- Starting a game right after stopping one no longer fails with "port 7911 is in use" while the last room's
  connections linger.
- "At least" sum selections (Ritual Tributes) are explained in the prompt, and a selection with a surplus card is
  sent back to the model with the reason instead of being answered by the fallback.
- The games folder keeps the newest 200 games (`games_keep`, 0 keeps all); the latest game, games with notes
  `learn` hasn't used and games written to in the last hour always stay.

**Decks and training**
- Four more trained decks ship with playbooks: Chain Beat, Domain Monarchs, Galaxy-Eyes and Rose Garden. Saffira's
  deck list now matches the owner's current list, and Blackwing's playbook takes a new lesson on holding Icarus Attack.
- Playbooks stay generalized: principles, not match history. The general playbook learned to save a one-shot
  blocker for the biggest attack and to read activation punishers before activating; Domain Monarchs raises its
  lock before opening a chain.
- `learn` checks saved cases with the right backend and runs its preflight checks first.

**Development**
- The test suite runs in parallel (pytest-xdist, in the dev extras: about a minute instead of six and a half;
  `-n 0` for one process). Tests no longer read this machine's `config.local.toml` or the EDOPro deck folder.

## 0.1.0 beta 2 (2026-10-23)

- The train wizard showed the report instead of your questions after "Read the deck"; a deck page mid-training
  now opens the wizard.
- Fixed signed life-point decoding and clamped lethal damage to zero, preventing negative totals from appearing
  as huge positive numbers in the board and logs.
- God view now reveals both hands and Set cards across hosted play, teach, coach and AI-vs-AI games, including
  recorded viewer snapshots. The player and coach still receive only their permitted information.
- Board perspective and reasoning filters are independent. Players keep their colors when the board flips,
  and matching deck names get numbered labels so mirror matches are easier to follow.
- Clarified general and Blackwing playbook guidance on activation locations, immunity, interruption timing and
  optional "when" triggers; tightened the Geargia reference playbook.
- Rewrote the README around installation, the gameplay loop and a compact summary of the measured benchmarks.
- Isolated the trainer CLI defaults test from personal configuration overrides.

This release includes browser and engine regression coverage for the fixes. It does not change model effort
defaults or introduce automatic learning after ordinary games.

## 0.1.0 beta 1 (2026-10-22)

The first release. Everything below works and has been played from EDOPro; it is a beta because it hasn't had much
use yet, and 1.0 waits for that (and for a few decks trained with the new loop). Expect small changes before then.

**Play**
- `ygo-agent play`: the agent hosts a duel room (a headless EDOPro-compatible host on the game's own engine,
  libocgcore); you join it from EDOPro. Master Rule 3 by default, Bo1/Bo3, an EDOPro replay file for every game.
- `play --join`: the older flow, where the agent's bot (a WindBot fork) joins a room you host in EDOPro.
- `selfplay`: AI vs AI, or AI vs one of EDOPro's WindBot deck AIs, in-process or in a room you can spectate.
- `teach`: the agent plays and explains every move for a spectator. `coach`: you play in EDOPro, the agent advises
  each decision live and reviews the game afterwards.

**The web app**
- `ygo-agent web`: start games, watch them live (the board, every decision with its reasoning and plan), browse and
  replay recorded games, manage decks (playbook, tips, pending notes), train a new deck and learn from your notes,
  all from the browser. The terminal commands are unchanged; the app runs them and shows each one's command line.
- A note box on every game: notes land in the game's `feedback.md`, like `!notes` typed in the duel chat.

**Decks and training**
- Three decks ship with playbooks: Saffira, Blackwing and Geargia.
- `ygo-agent train <deck.ydk> --name NAME`: reads every card and its script, interviews you about how the deck plays
  (your answers become `tips.md`), writes the playbook from both, then practises (a short lab of first turns and a
  couple of reviewed games against WindBot deck AIs) and corrects itself. A trained deck is a guidebook the model
  reads, not weights.
- `ygo-agent learn --deck NAME`: folds the notes you typed during games, and tips you added, into the playbook; every
  lesson is checked against the game log and the card scripts, and replayed against the deck's saved cases.
- Regression cases (`replay --save`, `test`), hard rules only for the play model's repeated no-judgment mistakes,
  and `test --ablate-rules` to drop the rules a newer model no longer needs.

**Backends**
- Claude through your Claude Code login (the default, Opus), the Anthropic API, any OpenAI-compatible server
  (Ollama, vLLM, llama.cpp, LM Studio, OpenRouter), and two no-LLM baselines (heuristic, random). Each seat picks its
  own backend profile from the config.

**Tools**
- `ygo-agent doctor` checks the setup; `ygo-agent bench` runs tournaments (win rate, latency, tokens, invalid
  replies) and a blind model exam; `ygo-agent decks` lists the deck profiles.
