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
  punishment on the board.
- **Interactive cards:** tap a piece, then its square, on desktop or phone.

**Status: in development — not usable yet.**

## What you will need

- [Anki](https://apps.ankiweb.net/) with the [AnkiConnect](https://ankiweb.net/shared/info/2055492159) add-on
- [Stockfish](https://stockfishchess.org/)
- A free lichess account and API token
- Python 3

Setup steps arrive with the first working version.

## License

GPL-3.0 — see `LICENSE`.
