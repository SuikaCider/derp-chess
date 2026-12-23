#!/usr/bin/env python3
"""Ask what Derp Chess needs to know and write ~/DerpChess/settings.toml.

    .venv/bin/python setup_wizard.py

It asks for a lichess token and for the opening you want on each side. Your lichess name, your level and the
opening it suggests come from your lichess account. Running it again keeps your token unless you paste a new
one, and every other line of your settings. The token is never printed. When the deck your cards would go under
already holds cards of your own, it asks before Derp Chess takes that deck over.
"""
from __future__ import annotations

import datetime as dt
import getpass
import json
import re
import shlex
import shutil
import subprocess
import sys
import urllib.error
import webbrowser
from pathlib import Path

import check_setup
sys.path.insert(0, str(Path(__file__).resolve().parent / "card"))
import install_card  # noqa: E402  (card/install_card.py: the AnkiConnect client)
from derp_chess import choices, games
from derp_chess.settings import settings_path
from derp_chess.tree import CHOICES

APP = Path(__file__).resolve().parent
TOKEN_PAGE = "https://lichess.org/account/oauth/token/create?scopes[]=puzzle:read&description=Derp+Chess"
ANKICONNECT = "2055492159"
DAYS_BACK = 90       # a first setup reads this many days of games: enough to see what is played, quick to scan


def fill(text: str, values: dict[tuple[str, str], object]) -> str:
    """The settings `text` with each (section, key) set to its value; comments and other lines stay. A key
    the section lacks is added under its heading."""
    left, section, out = dict(values), "", []
    for line in text.splitlines():
        head = re.match(r"\s*\[([^\[\]]+)\]", line)
        if head:
            section = head[1].strip()
        item = re.match(r"(\s*)([A-Za-z0-9_]+)(\s*=\s*)", line)
        if item and (section, item[2]) in left:
            value = json.dumps(left.pop((section, item[2])), ensure_ascii=False)
            line = item[0] + value + comment(line[item.end():])
        out.append(line)
    for (sec, name), value in left.items():
        row = f"{name} = {json.dumps(value, ensure_ascii=False)}"
        at = next((i for i, ln in enumerate(out) if re.match(rf"\s*\[{re.escape(sec)}\]", ln)), None)
        if at is None:
            out += ["", f"[{sec}]", row]
        else:
            out.insert(at + 1, row)
    return "\n".join(out) + "\n"


def comment(rest: str) -> str:
    """The comment after a value, with the space before it; a # inside quotes is no comment."""
    quoted = False
    for i, c in enumerate(rest):
        if c == '"' and (i == 0 or rest[i - 1] != "\\"):
            quoted = not quoted
        elif c == "#" and not quoted:
            return "   " + rest[i:]
    return ""


def ask_token(old: str) -> tuple[str, dict]:
    """(token, its lichess account). Asks again until lichess accepts one."""
    print("\n1. Your lichess token")
    print("   A token lets Derp Chess read your games and ask lichess which moves players at your level play.")
    print("   It cannot change anything in your account.")
    if not old:
        print("   Your browser opens lichess's form for a new token. Sign in (or make a free account), then:")
        print("   - the name is filled in, and any name will do;")
        print("   - one permission is already on, \"Read puzzle activity\" (which lichess puzzles you solve and miss).")
        print("     Leave it on, and leave all the others off;")
        print("   - press Create at the bottom, then copy the token it shows. It starts with lip_.")
        print(f"   If no page opens: {TOKEN_PAGE}")
        webbrowser.open(TOKEN_PAGE)
    while True:
        hint = "Paste a new token, or press Return to keep the one you have" if old else "Paste the token"
        token = getpass.getpass(f"   {hint} (nothing shows as you paste): ").strip() or old
        if not token:
            continue
        try:
            code, account = check_setup._get(check_setup.ACCOUNT, token)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            print(f"   Could not reach lichess ({e}). Check your internet connection, then try again.")
            continue
        if code == 200 and account.get("username"):
            print(f"   ✅ signed in as {account['username']}")
            return token, account
        print(f"   lichess did not accept that token (answer {code}). Make a new one: {TOKEN_PAGE}")
        old = ""


def ask_opening(side: str, suggestion: tuple[str, int, int] | None, current: str = "") -> str:
    """The name of the opening the user chose for `side`: Return takes the marked one."""
    names = list(CHOICES[side][1])
    default = next((n for n in names if n.lower() == current.lower()), None) or (
        suggestion[0] if suggestion else names[0])
    print(f"\n   Your opening as {side}" + (" against 1.e4" if side == "Black" else ""))
    for i, name in enumerate(names, 1):
        notes = []
        if suggestion and name == suggestion[0]:
            notes.append(f"you play this most: {suggestion[1]} of {suggestion[2]} games")
        if current and name == default:
            notes.append("your setting now")
        if not current and not suggestion and name == default:
            notes.append("a good first opening")
        moves = CHOICES[side][1][name][0]
        print(f"   {'→' if name == default else ' '} {i}. {name:<15} {numbered(moves):<28}"
              + (f"({'; '.join(notes)})" if notes else ""))
    while True:
        got = input(f"   A number, or Return for {default}: ").strip()
        if not got:
            return default
        if got.isdigit() and 1 <= int(got) <= len(names):
            return names[int(got) - 1]
        named = next((n for n in names if n.lower() == got.lower()), None)
        if named:
            return named
        print(f"   Type a number from 1 to {len(names)}.")


def numbered(moves: str) -> str:
    """'e4 e5 Nf3' -> '1.e4 e5 2.Nf3'."""
    return " ".join(f"{i // 2 + 1}.{m}" if i % 2 == 0 else m for i, m in enumerate(moves.split()))


def stockfish(configured: str = "") -> dict:
    """The Stockfish settings: the program the settings name, or the one on PATH when that one is missing or
    does not run; {} when neither does."""
    for name in (configured, "stockfish"):
        path = shutil.which(name) if name else None
        if not path:
            continue
        try:
            out = subprocess.run([path], input="uci\nquit\n", capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
            continue
        found = re.search(r"^id name Stockfish (\S+)", out, re.M)
        if found:
            if configured not in ("", "stockfish", name):
                print(f"   Stockfish at {configured} is missing or does not run, so your settings now name {path}")
            return {("stockfish", "path"): path, ("stockfish", "version"): found[1]}
    return {}


def wait_for_anki(settings: dict) -> bool:
    """Walk the user through AnkiConnect until Anki answers; False when they skip it."""
    print("\n3. Anki")
    if check_setup.check_anki(settings)[0] == check_setup.FAIL:
        print("   a. Open Anki. The first time, it asks for a language.")
        print(f"   b. In Anki's menu: Tools → Add-ons → Get Add-ons…, paste {ANKICONNECT}, press OK.")
        print("      This is AnkiConnect, the add-on that lets Derp Chess put cards in Anki.")
        print("   c. Quit Anki and open it again.")
    while check_setup.check_anki(settings)[0] == check_setup.FAIL:
        if input("   Press Return when Anki is open again (or type skip): ").strip().lower() == "skip":
            return False
        if check_setup.check_anki(settings)[0] == check_setup.FAIL:
            print("   Anki does not answer yet. Is it open, and does Tools → Add-ons list AnkiConnect?")
    print("   ✅ Anki answers")
    return True


def own_cards(anki, deck: str) -> int:
    """How many cards `deck` (its subdecks included) holds when none of them is Derp Chess's; 0 otherwise."""
    quoted = re.sub(r'([\\"*_])', r"\\\1", deck)
    if anki("findNotes", query=f'"deck:{quoted}" "note:Derp Chess*"'):
        return 0
    return len(anki("findCards", query=f'"deck:{quoted}"'))


def choose_deck(settings: dict) -> str | None:
    """Derp Chess limits the new cards a day of the deck its cards go under. When that deck already holds the
    user's own cards, say so and ask: the deck name to use instead, or None to leave the setting as it is.
    Return takes a new deck, so it never changes the one they study."""
    a = settings.get("anki", {})
    parent = str(a.get("parent_deck", "")).strip()
    if not parent:
        return None
    anki = install_card.Anki(a.get("ankiconnect_url", install_card.DEFAULT_URL))
    try:
        count = own_cards(anki, parent)
        if not count:
            return None
        spare, number = "Derp Chess", 1
        while own_cards(anki, spare):
            number += 1
            spare = f"Derp Chess {number}"
        limit = a.get("new_per_day_parent", 5)
        deck = parent
        while True:
            print(f'\n   Your Anki already has a deck "{deck}" with {count} card(s) of your own.')
            print(f"   Derp Chess would change that deck's new-card limit to its own, {limit} new cards a day.")
            got = input(f'   Return: use a new deck, "{spare}", and leave yours as it is.\n'
                        f'   Or type another deck name, or "{deck}" to use it anyway: ').strip()
            if not got:
                return spare
            if got.lower() == deck.lower():
                return deck
            if got.lower() in ("y", "yes", "n", "no"):
                continue
            count = own_cards(anki, got)
            if not count:
                return got
            deck = got
    except OSError:          # Anki stopped answering: nothing to look at
        return None


def save(path: Path, text: str) -> None:
    """Write the settings so that only this user can read them (they hold the token)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.touch(mode=0o600)
    new.write_text(text)
    new.replace(path)


def main() -> int:
    import tomllib
    path = settings_path()
    fresh = not path.is_file()
    text = (APP / "settings.example.toml" if fresh else path).read_text()
    try:
        now = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        print(f"STOP: {path} has a typo: {e}. Correct it, or move the file away and run .venv/bin/python setup_wizard.py again.")
        return 1
    print("Derp Chess setup: a lichess token, an opening for each side, then Anki.")

    token, account = ask_token(str(now.get("lichess", {}).get("token", "")).strip())
    user = account["username"]
    other = user.lower() != str(now.get("lichess", {}).get("username", "")).strip().lower()
    values: dict[tuple[str, str], object] = {("lichess", "token"): token, ("lichess", "username"): user}
    if fresh or other:       # level, speed and games come from the account, and only when it is a new one
        kind = choices.speed(account)
        rating, groups = choices.ratings(account, kind)
        since = (dt.date.today() - dt.timedelta(days=DAYS_BACK)).isoformat()
        values.update({("lichess", "games_speeds"): [kind], ("lichess", "games_since"): since,
                       ("band", "speeds"): [kind], ("band", "ratings"): groups})
        level = f"rated {rating} in {kind}" if rating is not None else "no rated games yet, so a beginner's level"
        print(f"   ✅ your level: {level}. Your cards come from games of players at about that rating.")
    else:
        kind = now.get("lichess", {}).get("games_speeds", ["rapid"])
        since = now.get("lichess", {}).get("games_since", "")

    print("\n2. Your openings")
    print("   Reading your lichess games…")
    played, source = games.fetch(user, since, [kind] if isinstance(kind, str) else kind, token, path.parent / "games")
    if source != "downloaded":
        print(f"   Your games: {source}")
    had = {} if fresh else now.get("repertoire", {})
    for side, (setting, _) in CHOICES.items():
        values[("repertoire", setting)] = ask_opening(side, choices.suggest(played, user, side),
                                                      str(had.get(setting, "")))
    values.update(stockfish(str(now.get("stockfish", {}).get("path", "")).strip()))
    save(path, fill(text, values))
    print(f"   ✅ settings saved in {path}")

    if not wait_for_anki(tomllib.loads(path.read_text())):
        print("\nSetup is not finished: when Anki is ready, run .venv/bin/python setup_wizard.py again. It keeps your answers.")
        return 1
    settings = tomllib.loads(path.read_text())
    deck = choose_deck(settings)
    if deck and deck != settings["anki"]["parent_deck"]:
        save(path, fill(path.read_text(), {("anki", "parent_deck"): deck}))
        print(f'   ✅ your cards will go under the deck "{deck}"')
    print()
    if check_setup.main():
        return 1
    print("\nThe first sync builds your cards. It can take an hour or more, because lichess answers only a few "
          "questions a minute.\nIt saves as it goes: if it stops, run it again and it carries on.")
    if input("Start it now? [Y/n] ").strip().lower() in ("", "y", "yes"):
        return subprocess.run([sys.executable, str(APP / "sync.py")], cwd=APP).returncode
    print(f"\nWhen you are ready:  cd {shlex.quote(str(APP))} && .venv/bin/python sync.py")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Run .venv/bin/python setup_wizard.py to go on; what you had saved is kept.")
        sys.exit(1)
