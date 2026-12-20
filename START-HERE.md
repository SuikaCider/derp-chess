# Set up Derp Chess: instructions for Claude

Someone has cloned this repo and asked you to set it up for them. They may never have used a terminal. Do every step
you can yourself, tell them in plain words what to do for the rest, one step at a time, and check each step before the
next. `README.md` says what the app does and how it is used afterwards.

**Done** means: `check_setup.py` prints no FAIL line, and the first sync ends with `➡️ READY`.

## 1. What the app needs

Find what is missing, tell them what you would install, and install it on their yes:

- Python 3.11 or newer
- Stockfish
- Anki, the desktop app
- on a Mac, Homebrew is the easy way to get all three. Its installer asks for their password, so they run it
  themselves in their own terminal; get the command from https://brew.sh.

The app has only been used on macOS. On Windows or Linux, tell them so before you start, and adapt the commands.

Then, in this folder:

```
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
```

Anki needs the AnkiConnect add-on, which only they can add: open Anki, then **Tools → Add-ons → Get Add-ons…**, paste
`2055492159`, press OK, quit Anki and open it again. Anki stays open from here on. Anyone with cards already should
know: Derp Chess adds its own decks under one called "Chess" (`parent_deck` in the settings) and changes no others.

## 2. Their lichess key and openings

They run this themselves in a terminal window, not through you. It asks for their lichess token, which is a password:
it must not appear in this chat. Give them the line with this folder's full path filled in:

```
cd <this folder> && .venv/bin/python setup_wizard.py
```

It opens lichess's form for a new token. Tell them what to do there before they run it: sign in or make a free account,
leave every permission switched off (the app needs none, so the token cannot change anything in their account), press
Create, copy the token, and paste it into the terminal, where nothing shows as they paste.

The wizard then reads their level from their account, suggests the openings they
already play, and writes `~/DerpChess/settings.toml`. Tell them to answer `n` when it offers to start the first sync,
so that you can run it and deal with whatever comes up. If they have no favourite opening, help them pick one.

Never open or print the settings file whole, since it holds the token. To change another setting, edit only its line.

## 3. Check, then the first sync

```
.venv/bin/python check_setup.py
.venv/bin/python sync.py
```

Every FAIL line says what is wrong; "Troubleshooting" in `README.md` has the fixes. The first sync can take an hour or
more, because lichess answers only a few questions a minute, so run it in the background. They should keep Anki open
and the computer awake, and close any card open in Anki's editor. If it stops, run it again: it carries on from what
it saved.

## 4. Hand over

Show them their new decks in Anki, and tell them the two things they need from now on: study the "Chess" deck, and run
a sync every day or so (or ask you to), which unlocks the next cards. To study on a phone, they sign in to AnkiWeb in
Anki and use AnkiMobile or AnkiDroid with the same account.
