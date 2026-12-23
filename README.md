# Derp Chess

Learn chess openings **one move at a time**, in Anki.

<img src="docs/images/derp-chess-card-front-back.png" width="600" alt="An opening card: the front asks White's 4th move after 3…Nd4; the back plays the trap many players fall for, with arrows on the queen's double attack">

*Left, a card's front: find White's move. Right, its back: 4.Nxd4 is safe, and the trap a third of
players at this level fall for plays out on the board, the queen's double attack drawn as arrows.*

Most opening trainers teach whole lines of ten moves or more. Without the experience that gives a long
line its meaning, a beginner ends up memorising an arbitrary string, and it falls apart. Derp Chess
asks for one move per card: first your answer to every common reply one move deep, then two, then
three. Deeper moves unlock only once the earlier cards are learned, and spaced repetition (FSRS)
handles the rest.

- **One clear answer per position**, picked by Stockfish within the opening you chose. The back then shows
  the other good moves that players at your level pick there, and where each one leads.
- **Your opening:** Italian, Ruy Lopez, Scotch, Vienna, Queen's Gambit or London as White; 1…e5, Sicilian,
  French, Caro-Kann or Scandinavian against 1.e4. Setup suggests the one you already play.
- **Built from games at your level:** the replies you learn are the ones players at your rating
  actually play (lichess opening explorer), plus moves that showed up in your own games.
- **Mistakes are shown, not lectured:** play a move that loses material and the card plays out the
  punishment on the board, then names what it cost ("3…dxe5 wins your knight for a pawn"). A move
  that is about as good gets a gentler note, and you still try again for the card's move.
- **Interactive cards:** tap a piece, then its square, on desktop or phone.
- **Beyond openings:** opening names, classic endgames, checkmate patterns and the principles that decide a
  move, each in a deck of its own ([Where the cards go](#where-the-cards-go)). Puzzles from your own games
  are there too, off until you turn them on.
- **Your own games:** each sync refreshes a report of where you lose and miss material, and with
  [Claude Code](https://claude.com/claude-code) you can review a game you
  [talked through while playing](#review-a-game-you-talked-through).

Works on macOS. Windows and Linux are untested.

## Setup

You need no paid accounts for the app itself. It has been used on macOS only.

### With Claude

1. Get [Claude Code](https://claude.com/claude-code), which needs a Claude account.
2. Clone this repo, and open its folder in Claude Code:

   ```
   git clone https://github.com/SuikaCider/derp-chess.git ~/derp-chess && cd ~/derp-chess && claude
   ```

3. Say: **"Read START-HERE.md and set this up for me."**

Claude installs what is missing and walks you through the rest: a free lichess token, the openings you want, and the
Anki add-on.

### By hand

1. Install Python 3.11 or newer (macOS's own `python3` is 3.9, too old), Stockfish, [Anki](https://apps.ankiweb.net) and its add-on
   [AnkiConnect](https://ankiweb.net/shared/info/2055492159).
2. Clone this repo, and from its folder, with Anki open, run:

   ```
   python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
   .venv/bin/python setup_wizard.py
   ```

To study on your phone too, sign in to AnkiWeb in Anki (the **Sync** button) and use AnkiMobile or AnkiDroid with
the same account. Derp Chess syncs AnkiWeb each time it runs.

### Changing your settings

Your settings are in `~/DerpChess/settings.toml`, outside the program's folder, so an update never touches them. To
choose another opening or paste a new token, run `.venv/bin/python setup_wizard.py` again from the program's folder. For the rest, open the file with
`open -e ~/DerpChess/settings.toml`; a comment beside each line says what it does. The ones people change most:

- `parent_deck = "Chess"`: the Anki deck your cards go under. It is created if it does not exist. Don't name a deck
  you already study from: sync sets that deck's new cards a day to `new_per_day_parent` (5).
- `new_per_day_…`: how many new cards a day each deck gives.
- `ratings = [1000, 1200]`: whose games decide which replies you learn (1000 = players rated 1000–1199). Move it up as
  your rating grows.
- Puzzles from your own games: set `new_per_day_puzzles = 2` and `new_puzzles_per_week = 15`.

When you change an opening, the old one's cards you never studied are put away (suspended) at the next sync. The ones
you have studied stay, and nothing is deleted. One whose answer the new opening replaces starts over as a new card, and
the cards after it wait until you have studied it.

## Your first sync

Setup offers to start it. `sync` builds your cards and puts them in Anki. Close any card you have open in Anki's editor first
(an open editor can undo a write), keep Anki open, and run:

```
cd ~/derp-chess && .venv/bin/python sync.py
```

**The first sync takes a long time, an hour or more:** it asks lichess about every position and
Stockfish about every move, and lichess answers only a few positions a minute. It saves every
answer, so later syncs take seconds to minutes. You can leave it running; if it stops, run it
again and it carries on from what it saved.

**It worked when** the last lines say `➡️ READY` and your parent deck in Anki holds the decks below.

## Daily use

Study the parent deck in Anki (desktop or phone). Every day or so, with Anki open, run sync again
from the `derp-chess` folder:

```
cd ~/derp-chess && .venv/bin/python sync.py
```

It unlocks the next cards for the ones you have learned, and never duplicates or deletes a card.

## Updating

From the `derp-chess` folder:

```
git pull && .venv/bin/python -m pip install -r requirements.txt
```

Your settings and saved answers in `~/DerpChess/` stay as they are. If you use puzzles and the next sync says
`Puzzle rules/settings changed`, run `.venv/bin/python sync.py --only puzzles --rebuild-puzzles` once.

## Troubleshooting

`.venv/bin/python check_setup.py`, run from the `derp-chess` folder, prints one line per check and changes nothing. For
each 🛑 FAIL:

| Line | What it says | Fix |
|---|---|---|
| PYTHON or CHESS | too old, or not found | Do the steps under [By hand](#by-hand) again |
| SETTINGS | no settings file, or a line still empty | Run `.venv/bin/python setup_wizard.py` again |
| SETTINGS | has a typo | Usually a curly quote mark: in `~/DerpChess/settings.toml`, replace each `“` or `”` with a straight `"` |
| STOCKFISH | not found, or another version | Run `.venv/bin/python setup_wizard.py` again: it writes the version you have |
| LICHESS | refused the token (401), or belongs to another account | Run `.venv/bin/python setup_wizard.py` again and paste a new token |
| LICHESS | could not reach lichess | Check your internet connection and run the check again |
| ANKI | did not answer | Open Anki. If it is open, check that Tools → Add-ons lists AnkiConnect, then restart Anki |

`ANKI ⚠️ parent deck … not found` is not a failure: sync creates the deck.

When sync stops with a message, it says what to do next. A failed write to Anki can be retried with
`.venv/bin/python sync.py --apply-only`, without repeating the analysis.

## How it works

### sync

With Anki open (and AnkiConnect installed), from this folder:

```
.venv/bin/python sync.py --dry-run    # preview Anki changes; saves local analysis/reports
.venv/bin/python sync.py              # analyze, save results, apply, read back, sync AnkiWeb
```

Analysis and Anki updates can also run separately:

| Command | Result |
|---|---|
| `.venv/bin/python sync.py --analyze-only --only puzzles` | Review new/changed games and save puzzle results without connecting to Anki |
| `.venv/bin/python sync.py --apply-only --only puzzles` | Apply the saved puzzle plan, without downloading games or running Stockfish |
| `.venv/bin/python sync.py --analyze-only --only openings` | Save opening and terminology content |
| `.venv/bin/python sync.py --apply-only --only openings` | Apply that content using current review progress |
| `.venv/bin/python sync.py --only puzzles --rebuild-puzzles --analyze-only` | Explicitly review old games again after changing puzzle rules/settings |

`--only` also takes `endgames`, `patterns` and `principles`. Use matching `--only` scopes when analyzing and
applying; the default is `all`.
`--apply-only --dry-run` previews a saved plan without changing Anki. Every apply still enforces the
current weekly allowance and reads current review progress. If a write fails, retry `--apply-only`;
do not repeat analysis. A settings/rules mismatch refuses an old plan and requires fresh analysis.
Only one `sync.py` runs per data folder at a time: a second one stops at once and changes nothing.

Completed game results, including **no qualifying puzzle**, live in `~/DerpChess/analysis/games/`.
A changed game is reviewed again; interrupted or invalid games are never marked complete. New games
are reviewed oldest first. Candidate notes remain saved even when the weekly cap defers them, so
later weeks can admit them without reanalysis. The game export is refreshed to discover new/changed
games, but unchanged game records do not trigger move analysis or regenerate puzzle text.

Saved apply plans live in `~/DerpChess/analysis/plans/`. Opening content is also reused while its
settings and the opponent moves met in your games are unchanged. Every command saves a dated text
report in `~/DerpChess/reports/`, with progress, reuse counts, per-game selection counts and broad
rejection reasons. `confirmation_rejected` combines deeper-engine disagreement, no viable alternative,
and missing confirmed payoff; it is not a diagnosis of a single chess motif.

### Which cards open when

Sync builds the card tree and puts every card into Anki; the ones you have not unlocked yet wait
suspended (hidden from study) and open at a later sync. You start with, as White, your answers
to Black's five most common replies to your first move; as Black, your answers to White's five most common
first moves, then to White's common second moves after your answer to 1.e4. A card's follow-ups (the opponent's replies
to your answer) unlock once Anki has grown that card's interval to 7 days (`gate_days`), so run sync
every day or so. Replies you met in your own lichess games (`games_speeds`, `games_since`) get cards
too when at least 3% of players at your level play them. When a line runs out of replies, sync says
"LINE DONE": go deeper (lower `min_reach_percent`) or pick a new opening. Running it again updates
cards in place; it never duplicates or deletes one. Close any open Anki editor first: it can undo a write.

**Positions you keep meeting come first.** A card whose position you reached in at least 4 of your
games in the last 14 days (`boost_games`, `boost_days`) opens at once, without waiting for the 7-day
gate, and goes to the front of your new cards, the most often met first. Near-twins still stay
apart, and cards you have studied keep their place. Sync lists these cards under `BOOST`.

Before it writes anything, sync syncs Anki with AnkiWeb, so cards you studied on your phone count as
studied. It then lines up the cards you have not studied yet: shallowest first, White and Black
taking turns, near-twins at least 7 places apart (below). Cards you have studied keep their place.

### Near-twins and traps

Two cards are near-twins when the same moves lead to both except the opponent's last one, and one
card's answer played in the other's position loses a pawn or more (after 3.Bc4 Bc5, 4.d3 is answered
4…Nf6, but after 4.Ng5, 4…Nf6 leaves the knight to take: 4…Qxg5). The back of such a card says
"Don't confuse with: after 4.d3 → 4…Nf6." A near-twin you have not studied waits until each of its
twins was first studied at least 7 days ago; other cards open in its place (sync lists them under
`TWIN HOLD`). A card whose position comes from an opponent's move that itself gives you a pawn or
more is a **Danger** when at least 5% of players at your level answer it with a move that leaves them
more than a pawn down (3…Nd4: 33% play 4.Nxe5), else an **Opportunity** (4.Ng5: 4…Qxg5 takes the
knight). Under the label the back walks through it in numbered steps, each a button that plays its
moves on the board: the trap, what players at your level usually do next (their most played moves,
Stockfish's replies) and the best defence; a double attack gets arrows ("4…Qg5 attacks two things at
once: your knight on e5 and your pawn on g2"). The tags `danger` / `opportunity` find them in Anki's
browser; the saved opening plan contains the explanations (`derp_chess/steps.py`).

**Replaying the line.** On the back, tap any move in the move strip: the board goes to the position
before it and plays from there to the card's answer.

### Opening names

Every opening name your cards pass through ("Italian Game", "Italian Game: Giuoco Piano") gets a card
of its own in `0 Terminology`: the front asks for the name's moves, the back plays them on the board.
Names come from lichess's open list (`derp_chess/openings/`). A name's card waits (suspended) until you
have reviewed an opening card that meets it, then opens at the next sync, broader names first. On the
front you play the name's moves on the board, both sides, each filling a bubble; the back plays the
right moves and colours each bubble green where yours matched at that point, orange where it did not.

### Puzzles from your own games

Off until you turn them on ([Changing your settings](#changing-your-settings)). Sync then looks through your lichess games (the ones counted for own-games moves) for the two moments in
each game that matter most, and makes a card of each (`derp_chess/puzzles.py`):
- **Opportunity**: the biggest chance you missed: find the best move.
- **Blunder**: the move that cost you most. Your move plays in, then you move your opponent's pieces
  and find how they punish it.

A moment counts only when the win is concrete: the best line wins two pawns or more, or mates,
within six half-moves. Show game replays the game's last few moves (and counts as an Again). The
back plays the winning line step by step, says what happened in the game, and links to the game on
lichess at that move. New puzzles come biggest swing first. The first sync scans every move of every
game (a few minutes per 10 games); later syncs only scan new games.

### Endgames, checkmate patterns and principles

`3 Endgames` holds classic winning endgame positions (king and pawn, mating with a queen or rook,
avoiding stalemate), one technique per card, graded by the lichess tablebase: every move that wins as
fast as the best is right, a slower win is a gentle miss, and the one mistake a card exists to teach
(stalemate, say) flashes red. `4 Patterns` holds classic checkmate patterns (back-rank, smothered,
Anastasia's, Arabian, hook) from the lichess puzzle database, dealt one of each kind in turn. `5 Principles`
holds positions where one idea decides the move (a trapped piece, counting guards, cutting off the king, looking
at every check before taking back, …), four to an idea; the front does not name the idea, the back does.

### The report on your games

Each full sync also writes a report to `~/DerpChess/reports/`: where you lost or missed material, how often, and how
long you thought. On its own: `.venv/bin/python tools/anatomy.py`. The first one searches every game and is slow; it runs
after your cards are in Anki.

### Review a game you talked through

Say your thoughts aloud while you play a lichess game, and record them (Voice Memos will do). Then open the
`derp-chess` folder in [Claude Code](https://claude.com/claude-code) and ask it to review the recording. The
instructions it follows are in `.claude/skills/narrated-game/SKILL.md`: it transcribes the recording on your
computer, lines your words up with the moves and the clock, has Stockfish check each move, asks you about the key
positions before it tells you what went wrong, then shows what you did and did not look at. This part needs a Claude
account and two more programs, which Claude helps you install.

### Where the cards go

Under the parent deck in your settings (`[anki] parent_deck`):

```
<parent>                 new cards a day: 5
├── 0 Terminology        1   opening names
├── 1 Openings           1   shared by White and Black
│   ├── White
│   └── Black
├── 2 Puzzles            0   from your own games (off)
├── 3 Endgames           1   classic endgame positions
├── 4 Patterns           1   classic checkmate patterns
└── 5 Principles         1   ideas that decide a move
```

Each deck gets a preset (deck options) of its own, copied from your parent deck's preset the first
time, so none of your other decks change. New cards come in the order to learn them: shallowest
first, most often faced first, White and Black alternating. Study from the parent deck (or
`1 Openings`) to get that order.

Everything finer than the side is a **tag**, not a deck (Anki's manual advises against many small
decks: related cards bunch up and give each other away):

| Tag | Example | Find them in Browse |
|---|---|---|
| `opening::…` | `opening::Italian_Game::Two_Knights_Defense` (the nearest opening name) | `tag:opening::Italian_Game` also finds every variation under it |
| `side::…` | `side::White` | |
| `move::…` | `move::03` | |

Tags you add yourself stay, as do Anki's "marked" and "leech"; sync only manages its own (`opening::`, `side::`,
`move::`, `derp_chess::` and the one-word kinds such as `danger`).

To drill one opening, use Custom Study → "Study by card state or tag", or a filtered deck from a tag
search; its cards return to their home deck afterwards. A sync during a session leaves those cards where they are.

## What's in the folder

```
derp-chess/
├── README.md                     this page
├── START-HERE.md                 Claude reads this to walk you through setup
├── LICENSE                       GPL-3.0
├── requirements.txt              the one Python package it needs
├── settings.example.toml         example settings
│
├── setup_wizard.py               1. run once: writes your settings
├── check_setup.py                2. checks that everything is ready
├── sync.py                       3. builds and updates the Anki cards
│
├── tools/                        optional extras
│   ├── anatomy.py                report on your games
│   └── narrated.py               review a game you talked through
│
├── derp_chess/                   the code behind the commands
│   ├── __init__.py
│   │   ── opening cards ──
│   ├── tree.py                   which positions get a card, and its answer
│   ├── explorer.py               lichess opening statistics
│   ├── punish.py                 what the card says about wrong moves
│   ├── steps.py                  danger / opportunity / common-mistake boxes
│   ├── alternates.py             buttons for other moves people play
│   ├── purpose.py                what the answer move does
│   ├── direction.py              "where it heads"
│   ├── twins.py                  near-identical positions
│   ├── terms.py                  opening-name cards
│   ├── openings/                 opening names, and the notes on where each one heads
│   │   ── other cards ──
│   ├── puzzles.py                puzzles from your own games
│   ├── endgames.py               + endgames/positions.toml
│   ├── patterns.py               + patterns/positions.toml (checkmates)
│   ├── principles.py             + principles/positions.toml
│   │   ── your games ──
│   ├── games.py                  your lichess games
│   ├── anatomy.py                the game report's workings
│   ├── narrated.py               the narrated review's workings
│   │   ── shared ──
│   ├── engine.py                 runs Stockfish
│   ├── notes.py                  turns a card into an Anki note
│   ├── pipeline.py               saves results between steps
│   ├── cache.py                  saved downloads and searches
│   ├── choices.py                what setup works out from lichess
│   └── settings.py               reads your settings
│
├── card/                         how the cards look and behave in Anki
│   ├── README.md
│   ├── front.html                back.html
│   ├── puzzle_front.html         puzzle_back.html
│   ├── endgame_front.html        endgame_back.html
│   ├── term_front.html           term_back.html
│   ├── style.css
│   ├── _derp_chess_v32.js        the interactive board
│   ├── pieces/cburnett/          piece images
│   └── install_card.py           only for people changing the card
│
├── docs/images/                  this page's pictures
│
├── tests/
│   ├── test_*.py                 the tests
│   ├── test_card_logic.mjs       tests for the board
│   ├── card_harness.py           shows the cards as web pages
│   ├── render_real.py            the same, with your real cards
│   ├── mutations/                checks that the tests catch planted bugs
│   └── fixtures/                 saved sample data
│
├── .claude/skills/narrated-game/ Claude's guide to reviewing a narrated game
└── .gitignore
```

Your own data stays out of this folder, so an update never touches it. Setup makes `~/DerpChess/` when it saves your
settings, and the rest appears as you use the app:

```
~/DerpChess/
├── settings.toml                 your settings and lichess token
├── games/                        your downloaded games
├── cache/                        saved lichess and Stockfish answers
├── analysis/                     reviewed games and planned cards
├── reports/                      sync logs and game reports
└── models/                       speech model, only for narrated games
```

## License

GPL-3.0 — see `LICENSE`.
