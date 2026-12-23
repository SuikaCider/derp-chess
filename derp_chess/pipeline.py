"""Durable analysis results. No Anki calls: apply can be retried independently."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import cache, puzzles

FORMAT = 1


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def recipe(settings: dict, scope: str) -> str:
    """Fingerprint output-affecting settings/code, never credentials or daily allowances."""
    package = Path(__file__).parent
    if scope == 'endgames':
        code = {n: hashlib.sha256((package / f'{n}.py').read_bytes()).hexdigest() for n in ('endgames', 'pipeline')}
        code['positions'] = hashlib.sha256((package / 'endgames' / 'positions.toml').read_bytes()).hexdigest()
        return digest({'format': FORMAT, 'code': code, 'parent': settings['anki']['parent_deck'].strip()})
    if scope in ('patterns', 'principles'):
        code = {n: hashlib.sha256((package / f'{n}.py').read_bytes()).hexdigest()
                for n in (scope, 'endgames', 'engine', 'pipeline')}
        code['positions'] = hashlib.sha256((package / scope / 'positions.toml').read_bytes()).hexdigest()
        return digest({'format': FORMAT, 'code': code, 'stockfish': settings.get('stockfish', {}),
                       'parent': settings['anki']['parent_deck'].strip()})
    names = ('puzzles', 'punish', 'steps', 'notes', 'engine', 'pipeline') if scope == 'puzzles' else (
        'tree', 'notes', 'terms', 'twins', 'steps', 'punish', 'engine', 'pipeline', 'direction', 'explorer',
        'alternates', 'purpose', 'puzzles')
    code = {n: hashlib.sha256((package / f'{n}.py').read_bytes()).hexdigest() for n in names}
    if scope == 'openings':
        orchestration = (package.parent / 'sync.py').read_text()
        generation = orchestration.split('def build_openings(', 1)[1].split('def plan_recipe(', 1)[0]
        code['build_openings'] = hashlib.sha256(generation.encode()).hexdigest()
        code.update({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((package / 'openings').glob('*.tsv')) + sorted((package / 'openings').glob('*.toml'))})
    li = settings['lichess']
    config = {k: settings.get(k, {}) for k in ('stockfish', 'puzzles', 'band', 'cards', 'repertoire')}
    if scope == 'puzzles':
        config = {k: settings.get(k, {}) for k in ('stockfish', 'puzzles')}
    config['source'] = {k: li.get(k) for k in ('username', 'games_since', 'games_speeds')}
    config['parent'] = settings['anki']['parent_deck'].strip()
    return digest({'format': FORMAT, 'code': code, 'config': config})


def write_result(path: Path, fingerprint: str, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    value = {'format': FORMAT, 'recipe': fingerprint, 'payload': payload, 'checksum': digest(payload)}
    cache.write_text(path, json.dumps(value, ensure_ascii=False))


def read_result(path: Path, fingerprint: str | None = None) -> dict:
    """A broken or incompatible apply plan stops; never silently applies partial data."""
    value = json.loads(path.read_text())
    if value['format'] != FORMAT or value['checksum'] != digest(value['payload']):
        raise ValueError(f'Invalid saved result: {path}; analyze again')
    if fingerprint is not None and value['recipe'] != fingerprint:
        raise ValueError(f'Settings or analysis rules changed: {path}; analyze again')
    return value


def incremental_puzzles(games, username, since, scan, deep, parent, folder: Path,
                        fingerprint: str, rebuild=False, out=print):
    """Checkpoint every completed game, including zero-card outcomes; retry only missing/changed games."""
    folder.mkdir(parents=True, exist_ok=True)
    eligible = sorted(puzzles.user_games(games, username, since),
                      key=lambda pair: (pair[0].get('createdAt', 0), pair[0]['id']))
    notes, report = [], {'games': 0, 'reused': 0, 'analyzed': 0, 'pending': 0,
                         'opportunity': 0, 'blunder': 0, 'none': 0, 'details': []}
    for index, (game, _) in enumerate(eligible, 1):
        gid = game['id']
        # Ongoing games must never become a permanent "reviewed" checkpoint.
        if game.get('status') in ('created', 'started'):
            report['pending'] += 1
            continue
        path = folder / (digest([username.lower(), gid]) + '.json')
        source = digest(game)
        saved = None
        if path.exists() and not rebuild:
            try:
                value = read_result(path)
            except (ValueError, KeyError, TypeError):
                value = None  # damaged checkpoint is reanalyzed, never treated as reviewed
            if value is not None:
                if value['recipe'] != fingerprint:
                    raise ValueError('Puzzle rules/settings changed; use --rebuild-puzzles for an explicit rebuild')
                if value['payload'].get('source') == source:
                    saved = value['payload']
        if saved is None:
            moves = game.get('moves', '').split()
            puzzles.board_at(moves, len(moves))  # refuse truncated/illegal games before checkpointing
            out(f'  GAME       {index}/{len(eligible)} {gid} · analyzing', flush=True)
            diagnostics = {}
            generated, counts = puzzles.build([game], username, since, scan, deep, parent, diagnostics)
            saved = {'source': source, 'game': gid, 'notes': generated, 'counts': counts,
                     'diagnostics': diagnostics}
            write_result(path, fingerprint, saved)
            report['analyzed'] += 1
        else:
            report['reused'] += 1
        notes.extend(saved['notes'])
        for key in ('games', 'opportunity', 'blunder', 'none'):
            report[key] += saved['counts'][key]
        report['details'].append({'game': gid, 'puzzles': len(saved['notes']), **saved.get('diagnostics', {})})
        out(f'  GAME       {index}/{len(eligible)} {gid} · {len(saved["notes"])} puzzle(s) · saved', flush=True)
    notes.sort(key=lambda n: (-n['swing'], n['fields']['Key']))
    return notes, report
