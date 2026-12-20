# The Anki card

Two note types share one script and stylesheet. "Derp Chess Term" (the opening-name cards,
`term_front.html` / `term_back.html`): the front shows a name and one empty bubble per move; the user
plays the moves, both sides, each filling a bubble (Undo, Start over). The back plays the right moves
and fills the bubbles in, green where the front's move at that point matched, orange where it did not
(plain if the front was not played), with ◀ ▶ to step through and Replay. The rest of this page is
about the opening card.

The "Derp Chess" note type: tap a piece, then a square. The card knows no chess rules; it judges a
move only by the position it produces (the card's answer → ✓; a stored verdict for that position →
its sentence, and for a move that loses material or allows mate, the punishing line plays out on the
board; anything else → "Not this card's move"). sync stores the verdicts (`derp_chess/punish.py`).

| File | What it is |
|---|---|
| `front.html`, `back.html`, `style.css` | The note type's templates and styling (the stylesheet serves both note types) |
| `term_front.html`, `term_back.html` | The "Derp Chess Term" templates (fields: `derp_chess/terms.py` FIELDS) |
| `_derp_chess_vN.js` | The board script, stored in Anki's media folder (the `_` keeps it safe from Check Media) |
| `pieces/cburnett/` | Piece images by Colin M.L. Burnett, GPL-2.0-or-later (via lichess) |
| `prototype_notes.json` | Two hand-made cards for trying the note type (`sync.py` writes the real cards) |
| `install_card.py` | Installs or updates all of the above in Anki through AnkiConnect |

## Install

`sync.py` installs and updates the note types, the board script and the pieces, so a user runs nothing here.
`install_card.py` does the same for someone changing the card, and adds the two sample cards as well. With Anki open,
from the repo's folder:

```
.venv/bin/python card/install_card.py --parent "Chess" --dry-run    # shows what would change
.venv/bin/python card/install_card.py --parent "Chess"              # writes, then reads every write back
```

Re-running updates in place: notes are matched by their `Key` field (the position and side to move). Close any open
Anki editor first: it can undo a write.

To review on a phone, sync Anki afterwards; the script and pieces travel with the media.

**On AnkiMobile:** each square is a button, so a tap on the board should reach the card rather than
flip it. If tapping still shows the answer, turn off the tap gestures in AnkiMobile's review settings.
There is no show-answer button: a tap on the front's message box, the name or empty space shows the
answer. On AnkiMobile that is its own tap (question-side tap zones set to Show Answer, the default), since
AnkiMobile has no way for a card to show its answer; desktop Anki and AnkiDroid get their show-answer call.
Space works as always.

## A note's fields

`Key` (the position: FEN without move counters, as `derp_chess/explorer.py` `key()`) · `Side` (`w`/`b`) · `Line` (moves so far, UCI) · `Answer`
(UCI) · `AnswerSAN` · `Strip` / `Next` (the move strip on the front) · `Opening` · `FullLine` ·
`Reached` · `Punishments` (JSON list: `move` UCI, `san`, `kind` = `blunder` / `worse` / `close`, `reply` UCI
moves played out, `text`; a `close` move is still a miss but the card does not turn orange) · `Twin`
(the back's "Don't confuse with" text, e.g. `after 4.d3 → 4…Nf6`; empty when the card has no
near-twin) · `Callout` (JSON `{kind, steps: [{mark, text, setup, play, arrows, at}]}`: the back's ✓ / ✗
boxes (`mark` `check` / `x`), each a button — `setup` UCI moves placed at once, `play` animated, `at`
`{move index: arrows}` held mid-line, then `arrows` `[[from, to], …]`; empty otherwise). The
back shows only the `danger` / `opportunity` tags, as chips; the `side::` / `move::` / `opening::` tags
stay in Anki's browser. The back's move strip is buttons: a tap replays the line from that move.

## Tests

```
node --test tests/test_card_logic.mjs
python3 tests/card_harness.py /tmp/derp-card    # the card as web pages, to look at without Anki
```

`card_harness.py`'s header says how to script taps and screenshot each state.
