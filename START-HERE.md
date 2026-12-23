# Set up Derp Chess: instructions for Claude

Someone has cloned this repo and asked you to set it up for them. They may never have used a terminal. Do every step
you can yourself, tell them in plain words what to do for the rest, one step at a time, and check each step before the
next. Before you ask them for a password, a command or a long wait, say what it is for and what it will do: that is
where people stop. `README.md` says what the app does and how it is used afterwards.

**Done** means: `check_setup.py` prints no FAIL line, and the first sync ends with `➡️ READY`.

## 1. What the app needs

Find what is missing, tell them what you would install, and install it on their yes:

- Python 3.11 or newer. macOS's own `python3` is 3.9, too old, so check `python3 --version`
- Stockfish
- Anki, the desktop app
- on a Mac, Homebrew is the easy way to get whichever are missing. Leave an Anki they already have as it is, and never
  install a second one. Homebrew's installer asks for their Mac password, so they run it themselves in their own
  terminal window; get the command from https://brew.sh. Tell them why: Homebrew is a widely
  used, free installer, macOS wants the password before anything is added to its shared folders, and typing it there
  shows it to the Mac only, not to you.

The app has only been used on macOS. On Windows or Linux, tell them so before you start, and adapt the commands.

Then, in this folder:

```
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt
```

If `python3 --version` is still below 3.11, use the new Python's full path in that line instead (Homebrew's:
`"$(brew --prefix)/bin/python3"`). In a terminal that was open before Homebrew was installed, `brew` itself is at
`/opt/homebrew/bin/brew` on Apple chips and `/usr/local/bin/brew` on Intel.

Anki needs the AnkiConnect add-on, which only they can add: open Anki, then **Tools → Add-ons → Get Add-ons…**, paste
`2055492159` (AnkiConnect's number in Anki's add-on list), press OK, quit Anki and open it again. It lets programs on
this computer, such as Derp Chess, add cards. Anki stays open from here on.

Anyone with cards of their own already should hear this before the first sync:

- Derp Chess puts its decks under one called "Chess" and leaves every other deck, card and deck option alone. That one
  deck gets Derp Chess's own limit of 5 new cards a day, so it must not be a deck they already study from: if they have
  a "Chess" deck with cards of their own, the wizard (step 2) says so, and Return there picks another deck.
- It syncs with AnkiWeb just before it changes anything in Anki and again after, so reviews done on a phone meanwhile
  are kept. It makes no backup of its own: for a copy to go back to, they can use Anki's **File → Export…** first.
- Each sync brings its own cards up to date, so corrections reach them. An edit to a card's content is undone, and so is
  moving it to another deck. What they keep: their review history, the tags they add (and Anki's "marked" and "leech"),
  cards out in Custom Study, and the `Notes for Claude` field, for comments on a card; it shows in Anki's editor, not
  while they study. A card they suspend stays suspended once they have studied it; a new one is reopened.
- New cards a day for its decks are set in the settings (`new_per_day_…`), since sync resets that number in Anki. It
  keeps their other deck options, except the order new cards are picked in.

## 2. Their lichess key and openings

They run this themselves in a terminal window, not through you. It asks for their lichess token, which is a password:
it must not appear in this chat. Give them the line with this folder's full path filled in, and say what it does: it
goes to the app's folder and starts a short list of questions. A mistake does no harm; they can run it again.

```
cd <this folder> && .venv/bin/python setup_wizard.py
```

It opens lichess's form for a new token. Tell them what to do there before they run it:

- Sign in, or make a free account.
- Leave the one permission that is already on, "Read puzzle activity", and leave all the others off. It shows which
  lichess puzzles they solve and miss, which can later show what principles they need to practise. The token can only
  read: it cannot play, post or change anything in their account.
- Press Create, copy the token, and paste it into the terminal, where nothing shows as they paste.

The wizard then reads their level and their last 90 days of games from their account, suggests the openings they
already play, and writes `~/DerpChess/settings.toml`. Tell them to answer `n` when it offers to start the first sync,
so that you can run it and deal with whatever comes up.

Tell them beforehand that they need not know which opening they want: for each side the wizard marks one with `→`, and
Return takes it. That is the one they played most in those games, or, with fewer than 3 games of any on the list, the
Italian as White and 1…e5 as Black, good first openings. If they would rather choose, talk it through with them. Only
the openings on the list can be chosen. Changing later is safe: run the wizard again, and nothing is deleted. Cards they have studied
stay; one whose answer the new opening replaces starts over as a new card at the next sync, which names it, and the
cards after it wait until they have studied it.

Never open or print the settings file whole, since it holds the token. To change another setting, edit only its line.

## 3. Check, then the first sync

```
.venv/bin/python check_setup.py
.venv/bin/python sync.py
```

Every FAIL line says what is wrong; "Troubleshooting" in `README.md` has the fixes. The first sync can take an hour or
more, because lichess answers only a few questions a minute and Stockfish checks every position, so you run it for
them, in the background; on a Mac, `caffeinate -i .venv/bin/python sync.py` keeps the computer from falling asleep
while the lid is open. They can use the computer meanwhile, with Anki left open and no card open in Anki's editor. If they need to close the laptop, that is
fine: they ask you to run it again later, and it carries on from what it saved. Only the first one is this slow.

## 4. Hand over

Show them their new decks in Anki, and tell them the two things they need from now on: study the "Chess" deck, and run
a sync every day or so (or ask you to), which unlocks the next cards. After a break nothing is lost: the locked cards
wait for the next sync. To study on a phone, they sign in to AnkiWeb in Anki and use AnkiMobile or AnkiDroid with the
same account.
