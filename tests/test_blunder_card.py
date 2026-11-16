"""Exercise a generated own-move Blunder card through the rendered browser UI."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import chess
from card_harness import CARD, HOSTILE, render
from test_card_promotion import CHROME
from test_puzzles import B_MOVES, B_TABLE, Engine, game
from derp_chess import puzzles

DRIVER = r"""
<script>
setTimeout(async function () {
  const results = [];
  function check(ok, label) { results.push((ok ? 'PASS ' : 'FAIL ') + label); }
  function wait(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }
  function click(square) { document.querySelector('[data-sq=' + square + ']').click(); }
  const fields = FIXTURE;
  const core = window.DerpChess.core;
  const before = core.playMoves(fields.Line.split(' '));
  function position() {
    const pos = {};
    document.querySelectorAll('.dc-piece:not(.dc-gone)').forEach(img => {
      const coordinates = img.style.transform.match(/translate\((\d+)%[,]\s*(\d+)%\)/);
      const col = Number(coordinates[1]) / 100, row = Number(coordinates[2]) / 100;
      const square = 'abcdefgh'[7 - col] + (row + 1);
      pos[square] = {pc: img.getAttribute('src').match(/_([wb][KQRBNP])\.svg$/)[1]};
    });
    return core.placement(pos);
  }
  try {
    check(fields.Side === 'b' && fields.Bottom === 'b', 'Black moves own pieces');
    check(position() === core.placement(before), 'front starts before the blunder');
    check(document.querySelector('.dc-banner-title').textContent === fields.Intro, 'instruction shown');
    click('g7'); click('g6');
    check(window.__dcCarry.outcome === 'right', 'own better move accepted immediately');
    check(position() === core.placement(core.applyMove(before, 'g7g6')), 'answer moves own pawn');
    document.querySelector('[data-act=reset]').click();
    check(position() === core.placement(before), 'reset restores before position');
    check(document.querySelector('.dc-banner-title').textContent === fields.Intro, 'reset restores instruction');
    document.querySelector('[data-act=line]').click();
    await wait(5000);
    check(position() === core.placement(before), 'Show game returns to before position');
    check(document.querySelector('.dc-banner-sub').textContent === 'Now find the move.', 'Show game banner names no Again');
    click('g7'); click('g6');
    check(window.__dcCarry.outcome === 'right', 'Show game alone is no Again: it shows only the moves before the puzzle');
    document.querySelector('[data-act=reset]').click();
    click('g8'); click('f6');
    check(window.__dcCarry.outcome === 'missed', 'first mistake records Again');
    document.querySelector('[data-act=reset]').click();
    click('g7'); click('g6');
    check(window.__dcCarry.outcome === 'missed', 'correct after mistake and reset stays Again');
    document.querySelector('[data-act=reset]').click();
    document.querySelector('[data-act=line]').click();
    await wait(5000);
    check(position() === core.placement(before), 'Show game returns to before position');
    click('g7'); click('g6');
    check(document.querySelector('.dc-banner-title').textContent.includes('correct'), 'answer works after Show game');
    check(window.__dcCarry.outcome === 'missed', 'Show game keeps an earlier miss as Again');
    document.getElementById('dc').outerHTML = BACK_HTML;
    window.DerpChess.mount(document.getElementById('dc'));
    await wait(400);
    const steps = JSON.parse(fields.Callout).steps;
    check(steps.length === 2, 'two back explanations');
    for (let i = 0; i < steps.length; i++) {
      document.querySelectorAll('.dc-step')[i].click();
      check(position() === core.placement(before), 'box ' + i + ' starts at same before position');
      document.querySelector('[data-act=ctl-pause]').click();
      document.querySelector('[data-act=ctl-next]').click();
      check(position() === core.placement(core.applyMove(before, steps[i].play[0])), 'box ' + i + ' plays its own first move');
    }
  } catch (error) { results.push('FAIL ' + error.stack); }
  const report = document.createElement('pre');
  report.id = 'blunder-results';
  report.textContent = results.join('\n');
  document.body.appendChild(report);
}, 500);
</script>
"""


def fixture():
    engine = Engine(B_TABLE)
    moment = puzzles.moments(B_MOVES.split(), chess.BLACK, engine)[2]
    punishment = puzzles.confirmer(B_MOVES.split(), chess.BLACK, engine)('blunder', moment)
    return puzzles.note(game('gB', B_MOVES, 'black'), chess.BLACK, 'blunder', moment, punishment, engine, '')


def render_fixture(folder):
    note = fixture()
    fields = note['fields']
    front = render((CARD / 'puzzle_front.html').read_text(), fields, 'Test', note['tags'])
    back = render((CARD / 'puzzle_back.html').read_text(), fields, 'Test', note['tags']).split('<script>')[0]
    driver = DRIVER.replace('FIXTURE', json.dumps(fields)).replace('BACK_HTML', json.dumps(back))
    for script in CARD.glob('_derp_chess_v*.js'):
        shutil.copy(script, folder / script.name)
    for piece in (CARD / 'pieces/cburnett').glob('*.svg'):
        shutil.copy(piece, folder / ('_dc_cburnett_' + piece.name))
    page = folder / 'blunder.html'
    page.write_text('<html><head><style>' + HOSTILE + (CARD / 'style.css').read_text()
                    + '</style></head><body class="card nightMode" style="width:390px">'
                    + front + driver + '</body></html>')
    return page


class BlunderCardTests(unittest.TestCase):
    @unittest.skipUnless(Path(CHROME).is_file(), 'headless Chrome is required')
    def test_generated_blunder_card(self):
        with tempfile.TemporaryDirectory(prefix='derp-blunder-') as directory:
            folder = Path(directory)
            page = render_fixture(folder)
            run = subprocess.run([CHROME, '--headless=new', '--no-sandbox',
                                  '--user-data-dir=' + str(folder / 'profile'), '--window-size=500,740',
                                  '--virtual-time-budget=13000', '--dump-dom', page.as_uri()],
                                 capture_output=True, text=True, timeout=45)
            self.assertEqual(run.returncode, 0, run.stderr[-2000:])
            report = run.stdout.split('<pre id="blunder-results">', 1)[-1].split('</pre>', 1)[0]
            self.assertNotIn('FAIL ', report)
            self.assertEqual(report.count('PASS '), 20, report)


if __name__ == '__main__':
    unittest.main()
