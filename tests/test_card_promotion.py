"""Exercise promotion entry through the rendered card's actual click handlers."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from card_harness import CARD, HOSTILE, render

CHROME = shutil.which('google-chrome') or '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
DRIVER = r"""
<script>
setTimeout(function () {
  const results = [];
  function check(ok, label) { results.push((ok ? 'PASS ' : 'FAIL ') + label); }
  function clickSquare(square) { document.querySelector('[data-sq=' + square + ']').click(); }
  const original = document.getElementById('dc').outerHTML;
  for (const side of ['w', 'b']) {
    for (const piece of ['q', 'r', 'b', 'n']) {
      document.getElementById('dc').outerHTML = original;
      const el = document.getElementById('dc');
      const from = side === 'w' ? 'a7' : 'a2';
      const to = side === 'w' ? 'a8' : 'a1';
      el.querySelector('[data-f=Side]').textContent = side;
      el.querySelector('[data-f=Line]').textContent = side === 'w' ? 'a8a6 a2a7' : 'a1a3 a7a2';
      el.querySelector('[data-f=Answer]').textContent = from + to + piece;
      el.querySelectorAll('.dc-promotion').forEach(element => element.remove());
      window.DerpChess.mount(el);
      clickSquare(from);
      clickSquare(to);
      check(!el.querySelector('.dc-promotion').hidden, side + piece + ' chooser opens');
      check(window.__dcCarry.outcome === null, side + piece + ' waits for choice');
      el.querySelector('[data-promotion=' + piece + ']').click();
      check(window.__dcCarry.outcome === 'right', side + piece + ' answer accepted');
      check(el.querySelector('.dc-promotion').hidden, side + piece + ' chooser closes');
    }
  }
  document.querySelector('[data-act=reset]').click();
  clickSquare('a2'); clickSquare('a1');
  document.querySelector('[data-act=reset]').click();
  check(document.querySelector('.dc-promotion').hidden, 'reset cancels chooser');
  const banner = document.querySelector('.dc-banner-title').textContent;
  document.querySelector('[data-promotion=n]').click();
  check(document.querySelector('.dc-banner-title').textContent === banner, 'cancelled choice cannot answer');
  document.getElementById('dc').outerHTML = original;
  const opportunity = document.getElementById('dc');
  opportunity.querySelectorAll('.dc-promotion').forEach(element => element.remove());
  for (const [name, value] of [['Bottom', 'w'], ['Intro', 'You played a3, but a much better one was available. Can you find it?']]) {
    const field = document.createElement('div');
    field.setAttribute('data-f', name);
    field.hidden = true;
    field.textContent = value;
    opportunity.appendChild(field);
  }
  window.DerpChess.mount(opportunity);
  check(opportunity.querySelector('.dc-banner-title').textContent.startsWith('You played a3'), 'opportunity instruction shown');
  clickSquare('a7'); clickSquare('a8');
  check(!opportunity.querySelector('.dc-promotion').hidden, 'opportunity starts on current board and accepts input immediately');
  opportunity.querySelector('[data-act=reset]').click();
  check(opportunity.querySelector('.dc-banner-title').textContent.startsWith('You played a3'), 'reset preserves opportunity instruction');
  const report = document.createElement('pre');
  report.id = 'promotion-results';
  report.textContent = results.join('\n');
  document.body.appendChild(report);
}, 500);
</script>
"""


class PromotionTests(unittest.TestCase):
    @unittest.skipUnless(Path(CHROME).is_file(), 'headless Chrome is required')
    def test_click_entry(self):
        fields = dict(Key='promotion', Side='w', Line='a8a6 a2a7', Answer='a7a8n',
                      AnswerSAN='a8=N', Strip='', Next='', Opening='', Punishments='[]', FullLine='')
        body = render((CARD / 'front.html').read_text(), fields, 'Test', [])
        with tempfile.TemporaryDirectory(prefix='derp-promotion-') as directory:
            folder = Path(directory)
            for script in CARD.glob('_derp_chess_v*.js'):
                shutil.copy(script, folder / script.name)
            for piece in (CARD / 'pieces/cburnett').glob('*.svg'):
                shutil.copy(piece, folder / ('_dc_cburnett_' + piece.name))
            page = folder / 'promotion.html'
            page.write_text('<html><head><style>' + HOSTILE + (CARD / 'style.css').read_text()
                            + '</style></head><body class="card nightMode" style="width:390px">'
                            + body + DRIVER + '</body></html>')
            run = subprocess.run([CHROME, '--headless=new', '--no-sandbox',
                                  '--user-data-dir=' + str(folder / 'profile'), '--window-size=500,660',
                                  '--virtual-time-budget=2500', '--dump-dom', page.as_uri()],
                                 capture_output=True, text=True, timeout=45)
            self.assertEqual(run.returncode, 0, run.stderr[-2000:])
            report = run.stdout.split('<pre id="promotion-results">', 1)[-1].split('</pre>', 1)[0]
            self.assertEqual(report.count('PASS '), 37, report)
            self.assertNotIn('FAIL ', report)


if __name__ == '__main__':
    unittest.main()
