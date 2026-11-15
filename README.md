# Derp Chess

Learn chess openings **one move at a time**, in Anki.

Most opening trainers teach whole lines of ten moves or more. Without the experience that gives a long
line its meaning, a beginner ends up memorising an arbitrary string, and it falls apart. Derp Chess
asks for one move per card: first your answer to every common reply one move deep, then two, then
three. Deeper moves unlock only once the earlier cards are learned, and spaced repetition (FSRS)
handles the rest.

- **One clear answer per position**, picked by Stockfish, with no "this is also good" detours.
- **Built from games at your level:** the replies you learn are the ones players at your rating
  actually play (lichess opening explorer), plus moves that showed up in your own games.
- **Mistakes are shown, not lectured:** play a move that loses material and the card plays out the
  punishment on the board, then names what it cost ("3…dxe5 wins your knight for a pawn"). A move
  that is about as good gets a gentler note, and you still try again for the card's move.
- **Interactive cards:** tap a piece, then its square, on desktop or phone.

**Status: in development — not usable yet.**

## What you will need

- [Anki](https://apps.ankiweb.net/) with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on
- [Stockfish](https://stockfishchess.org/)
- A free lichess account and API token
- Python 3

Setup steps arrive with the first working version.

## sync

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

Use matching `--only` scopes when analyzing and applying; the default is `all`.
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

Sync builds the card tree and puts every card into Anki; the ones you have not unlocked yet wait
suspended (hidden from study) and open at a later sync. You start with, as White, your answers
to Black's five most common replies to 1.e4; as Black, your answers to White's five most common first
moves, then to White's common second moves after 1.e4 e5. A card's follow-ups (the opponent's replies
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

**Near-twins and traps.** Two cards are near-twins when the same moves lead to both except the
opponent's last one, and one card's answer played in the other's position loses a pawn or more
(after 3.Bc4 Bc5, 4.d3 is answered 4…Nf6, but after 4.Ng5, 4…Nf6 leaves the knight to take: 4…Qxg5).
The back of such a card says "Don't confuse with: after 4.d3 → 4…Nf6." A card whose position comes
from an opponent's move that itself gives you a pawn or more is a **Danger** when at least 5% of players
at your level answer it with a move that leaves them more than a pawn down (3…Nd4: 33% play 4.Nxe5),
else an **Opportunity** (4.Ng5: 4…Qxg5 takes the knight). Under the label the back walks through it in
numbered steps, each a button that plays its moves on the board: the trap, what players at your level
usually do next (their most played moves, Stockfish's replies) and the best defence; a double attack
gets arrows ("4…Qg5 attacks two things at once: your knight on e5 and your pawn on g2"). The tags
`danger` / `opportunity` find them in Anki's browser; the saved opening plan contains the explanations (`derp_chess/steps.py`).

**Replaying the line.** On the back, tap any move in the move strip: the board goes to the position
before it and plays from there to the card's answer.

**Opening names.** Every opening name your cards pass through ("Italian Game", "Italian Game: Giuoco
Piano") gets a card of its own in `0 Terminology`: the front asks for the name's moves, the back plays
them on the board. Names come from lichess's open list (`derp_chess/openings/`). A name's card waits
(suspended) until you have reviewed an opening card that meets it, then opens at the next sync,
broader names first. On the front you play the name's moves on the board, both sides, each filling
a bubble; the back plays the right moves and colours each bubble green where yours matched at that
point, orange where it did not.

**Puzzles from your own games.** Sync looks through your lichess games (the ones counted for
own-games moves) for the two moments in each game that matter most, and makes a card of each
(`derp_chess/puzzles.py`):
- **Opportunity**: the biggest chance you missed: find the best move.
- **Blunder**: the move that cost you most. Your move plays in, then you move your opponent's pieces
  and find how they punish it.

A moment counts only when the win is concrete: the best line wins two pawns or more, or mates,
within six half-moves. Show game replays the game's last few moves (and counts as an Again). The
back plays the winning line step by step, says what happened in the game, and links to the game on
lichess at that move. New puzzles come biggest swing first. The first sync scans every move of every
game (a few minutes per 10 games); later syncs only scan new games.

**Where the cards go.** Under the parent deck in your settings (`[anki] parent_deck`):

```
<parent>                 new cards a day: 5
├── 0 Terminology        1   opening names
├── 1 Openings           1   shared by White and Black
│   ├── White
│   └── Black
└── 2 Puzzles            3   from your own games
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

To drill one opening, use Custom Study → "Study by card state or tag", or a filtered deck from a tag
search; its cards return to their home deck afterwards.

## License

GPL-3.0 — see `LICENSE`.
