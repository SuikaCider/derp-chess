---
name: narrated-game
description: Review a lichess game the player narrated aloud while playing - what they did and did not think about before each move, what it led to, and how long they took. Use when the player says they will record or narrate a game (give them the narration script), or that they have a recording to review.
---

# Narrated game review

An engine shows which moves were wrong. It cannot show why the player chose them. A player who thinks aloud during a
game leaves that behind, so this review sets their words beside the moves, the clock and Stockfish, and finds the
habit to work on. `narrated.py` does the mechanical part; reading the words is yours.

## Before the game: give them the narration script

After each of the opponent's moves, say three things:

1. **Their move and what it does:** "They played bishop g5. It attacks nothing, and it's loose."
2. **Your candidates, including the ones you reject, and why:** "Queen takes g5 or rook takes g5."
3. **Your pick and the reply you expect:** "Queen takes g5, they'll probably save the rook."

Say the piece and the square, never "that" or "it". Narrating costs clock time, so a longer time control helps.

Record on the computer (on a Mac: Voice Memos), started before the game. An iPhone was seen to stop recording seconds
after switching from Voice Memos to the lichess app. Afterwards, **do not open lichess's computer analysis**: it
spoils the first step of the review.

## First time on this computer

It needs `brew install ffmpeg whisper-cpp` and a Whisper model, a 1.6 GB download, so ask before you fetch it:

```
mkdir -p ~/DerpChess/models && curl -L -o ~/DerpChess/models/ggml-large-v3-turbo.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
```

Transcription runs on this computer; the recording is not uploaded. The transcript you read does become part of this
chat.

## 1. Prepare

Get the recording as a file: Voice Memos lets the player drag a memo out to a folder. Then, from the folder that holds
`narrated.py`:

```
.venv/bin/python narrated.py RECORDING
```

It finds the game played during the recording and takes up to about 15 minutes, mostly Stockfish, so run it in the
background. `--help` lists the options, for when it cannot find the game or the recording holds no start time.

Read the `LINED UP` line it prints. When fewer than half of the moves were heard near their time, read the end of
`evidence.md`: if the words run steadily ahead of or behind the moves they describe, run it again with `--shift`. If
they describe another game, name the right one with `--game`.

## 2. The calm round, before any engine

Show the player every board in `positions.md` in one message, as it stands. Ask for a move and a reason for each, by
position number, from the board alone, with no engine. Say that some may be positions they played well, and nothing
more: no count, no hint, nothing they said in the game. Wait for their answers. Ask once more where a reason is missing
or a move could mean two pieces: a right move for a wrong reason is worth finding. When they remember the game, the
calm answers flatter them, so say that in the review. This is what separates the two kinds of mistake:

| In the game | Calm | It means | What helps |
|---|---|---|---|
| wrong | right | they know the idea and lose it under pressure | a habit, or more time on such moves |
| wrong | wrong | they do not know the idea | learning it: a card, a lesson, practice |

If they would rather skip it, go on; the review then cannot tell these two apart, so say so in it.

## 3. The review

Work from `evidence.md`. For each mistake, read what was said from the opponent's previous move to a little after the
player's own. Move times can be about 10 seconds out, so go by what the words describe, not by which side of the move
they fall on. Give each one:

- the board, the move, and the link;
- **how long they took**, against their usual time, and the clock;
- **what they thought about**, quoted: the candidates, the expected reply, the reason;
- **what they did not think about**: the reply, threat or move that never came up;
- **what it led to**: the best answer to their move, and what the opponent really played, which may have let them off;
- Stockfish's move, with the reason in words;
- their calm answer, and which row of the table above it falls in. A calm move that is not Stockfish's may still be
  good, so check it before you call it right or wrong: `.venv/bin/python narrated.py --check "FEN" MOVE`;
- **the cause**, by this rule:

| What they said before the move | Cause |
|---|---|
| named the best answer to their move and thought it was fine, or named the better move and rejected it | misjudged |
| named a reply they expected, and the best answer was another one | assumed the reply |
| named a wrong count of material, attackers or defenders | miscounted |
| none of these | didn't see |

Take the first row that fits. Judge against the best answer, also when the opponent played a weaker one. Sort by what was
said; where they said too little, or the timing leaves open whether they saw it before or after moving, say that and
ask, instead of guessing. The transcript mishears chess words ("cancel" for castle): correct the plain ones in quotes.

Send the review as one message. Give most room to the mistakes that cost the most win chance; one that cost under 10
points, or left them still winning, needs two or three lines.

Then look across the whole game:

- **Time:** were the mistakes quick or slow? Long thinks that still went wrong, quick moves at turning points, time
  spent on moves that did not matter.
- **Foresight:** how often the reply they named was the one played, or the one Stockfish expects. How often they named
  what the opponent's move really threatened.
- **Right move, wrong reason:** a reason that does not hold on the board will fail another day.
- **One idea missed more than once** counts as one thing to learn, and is often the most useful finding.
- **What they thought through well.**

Check every claim about the board (a fork, a guarded square, whether castling was legal) with python-chess in `.venv`
before you write it. A wrong explanation teaches a wrong idea.

End with the one or two habits that would have changed the most, each tied to moves from this game. One game is a small
sample: when `~/DerpChess/reports/` holds earlier `narrated-*/review.md` files, add up the causes across them and say
whether the pattern repeats.

The causes are your reading of their words. Show the player the review, let them correct it, then save it as `review.md`
beside `evidence.md`.
