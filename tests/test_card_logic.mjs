// Logic tests for the card script (no browser needed):  node --test tests/test_card_logic.mjs
// DERP_CHESS_NOTES=<path> checks another notes file instead of tests/fixtures/prototype_notes.json.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const { core } = require(path.join(here, '..', 'card', '_derp_chess_v32.js'));
const { startPosition, fromPlacement, applyMove, playMoves, placement, parseMoves, findPunishment, sanOf, gradeMoves } = core;
const notesPath = process.env.DERP_CHESS_NOTES || path.join(here, 'fixtures', 'prototype_notes.json');
const notes = JSON.parse(readFileSync(notesPath, 'utf8')).notes;

test('start position', () => {
  assert.equal(placement(startPosition()), 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR');
});

test('an endgame card starts from its FEN', () => {
  const fen = '1k6/8/1K6/8/4Q3/8/8/8 w - - 0 1';
  const p = fromPlacement(fen);
  assert.equal(placement(p), fen.split(' ')[0]);
  assert.equal(placement(playMoves(['e4c6'], p)), '1k6/8/1KQ5/8/8/8/8/8');
  assert.equal(placement(fromPlacement('rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1')), placement(startPosition()));
});

test('castling moves the rook with the king, all four ways', () => {
  const empty = (sqs) => { const p = startPosition(); sqs.forEach((s) => delete p[s]); return p; };
  const w = empty(['f1', 'g1', 'b1', 'c1', 'd1', 'f8', 'g8', 'b8', 'c8', 'd8']);
  assert.equal(placement(applyMove(w, 'e1g1')).split('/')[7], 'R4RK1');
  assert.equal(placement(applyMove(w, 'e1c1')).split('/')[7], '2KR3R');
  assert.equal(placement(applyMove(w, 'e8g8')).split('/')[0], 'r4rk1');
  assert.equal(placement(applyMove(w, 'e8c8')).split('/')[0], '2kr3r');
});

test('en passant removes the passed pawn', () => {
  const p = playMoves(['e2e4', 'a7a6', 'e4e5', 'd7d5', 'e5d6']);
  assert.equal(p.d5, undefined);
  assert.equal(p.d6.pc, 'wP');
});

test('promotion: queen by default, the named piece otherwise', () => {
  const p = { a7: { id: 'x', pc: 'wP' } };
  assert.equal(applyMove(p, 'a7a8').a8.pc, 'wQ');
  assert.equal(applyMove(p, 'a7a8n').a8.pc, 'wN');
});

test('a moving piece keeps its id (so it can slide)', () => {
  const p = playMoves(['g1f3']);
  assert.equal(p.f3.id, 'wg1');
});

for (const n of notes) {
  const f = n.fields;
  const start = playMoves(parseMoves(f.Line));
  const target = applyMove(start, f.Answer);

  test(`${f.Key}: Key matches the position the Line reaches`, () => {
    const side = parseMoves(f.Line).length % 2 === 0 ? 'w' : 'b';
    assert.equal(f.Key, placement(start) + ' ' + side);
    assert.equal(f.Side, side);
  });

  test(`${f.Key}: the answer moves a piece of the side to move`, () => {
    const m = start[f.Answer.slice(0, 2)];
    assert.ok(m, 'no piece on the answer square');
    assert.equal(m.pc[0], f.Side);
  });

  test(`${f.Key}: every punishment is distinct, and found by its position`, () => {
    const seen = new Set([placement(target)]);
    for (const pun of f.Punishments) {
      const pos = applyMove(start, pun.move);
      assert.ok(start[pun.move.slice(0, 2)], `${pun.san}: no piece on ${pun.move.slice(0, 2)}`);
      assert.ok(!seen.has(placement(pos)), `${pun.san}: same position as the answer or another punishment`);
      seen.add(placement(pos));
      assert.equal(findPunishment(start, f.Punishments, pos), pun);
      for (const r of pun.reply) assert.ok(playMoves(pun.reply.slice(0, pun.reply.indexOf(r)), pos)[r.slice(0, 2)], `${pun.san}: reply ${r} moves nothing`);
    }
    assert.equal(findPunishment(start, f.Punishments, target), null);
  });
}

// ---------------------------------------------------------------- term cards: the front's move names, the back's grades

const sansAlong = (line) => {
  const ucis = line.split(' ');
  return ucis.map((u, i) => sanOf(playMoves(ucis.slice(0, i)), u));
};

test('sanOf: pawn moves, piece moves, captures', () => {
  assert.deepEqual(sansAlong('e2e4 d7d5 e4d5 d8d5 b1c3 d5a5 g1f3 c8g4 f1b5 c7c6 b5c6'),
    ['e4', 'd5', 'exd5', 'Qxd5', 'Nc3', 'Qa5', 'Nf3', 'Bg4', 'Bb5', 'c6', 'Bxc6']);
});

test('sanOf: castling both ways, both sides', () => {
  const p = playMoves('e2e4 e7e5 g1f3 b8c6 f1c4 f8c5'.split(' '));
  assert.equal(sanOf(p, 'e1g1'), 'O-O');
  const q = playMoves('d2d4 d7d5 b1c3 b8c6 c1f4 c8f5 d1d2 d8d7'.split(' '));
  assert.equal(sanOf(q, 'e1c1'), 'O-O-O');
  assert.equal(sanOf(applyMove(q, 'e1c1'), 'e8c8'), 'O-O-O');
});

test('sanOf: a second piece that could also go there adds its file, else its rank', () => {
  // QGD: knights on b8 and f6 can both reach d7
  assert.equal(sanOf(playMoves('d2d4 d7d5 c2c4 e7e6 b1c3 g8f6 c1g5'.split(' ')), 'b8d7'), 'Nbd7');
  // rooks on a1 and a5: same file, so the rank
  const r = { a1: { id: 'r1', pc: 'wR' }, a5: { id: 'r2', pc: 'wR' }, h1: { id: 'k', pc: 'wK' } };
  assert.equal(sanOf(r, 'a1a3'), 'R1a3');
  // a rook blocked by a piece in between does not count
  const b = { a1: { id: 'r1', pc: 'wR' }, h1: { id: 'r2', pc: 'wR' }, e1: { id: 'k', pc: 'wK' } };
  assert.equal(sanOf(b, 'a1c1'), 'Rc1');
});

test('sanOf matches every term fixture\'s Strip (check signs aside)', () => {
  const terms = JSON.parse(readFileSync(path.join(here, 'fixtures', 'term_notes.json'), 'utf8')).notes;
  for (const { fields } of terms) {
    const want = fields.Strip.split(' ').map((s) => s.replace(/^\d+\./, '').replace(/[+#]$/, ''));
    assert.deepEqual(sansAlong(fields.Line), want, fields.Name);
  }
});

test('gradeMoves: right where the move at that point matches, wrong elsewhere, nothing when unplayed', () => {
  const name = 'e2e4 e7e5 g1f3 b8c6 f1c4 f8c5'.split(' ');
  assert.deepEqual(gradeMoves(name, []), []);
  assert.deepEqual(gradeMoves(name, name), Array(6).fill('right'));
  // a transposition reaches the same position but the order differs: those two are wrong
  assert.deepEqual(gradeMoves(name, 'e2e4 e7e5 f1c4 b8c6 g1f3 f8c5'.split(' ')),
    ['right', 'right', 'wrong', 'right', 'wrong', 'right']);
  // stopped after three: the rest are wrong
  assert.deepEqual(gradeMoves(name, 'e2e4 e7e5 g1f3'.split(' ')),
    ['right', 'right', 'right', 'wrong', 'wrong', 'wrong']);
});

test('chipTags: danger and opportunity become chips; side, move, opening and the user\'s own tags stay hidden', () => {
  assert.deepEqual(core.chipTags('danger move::04 opening::Italian_Game side::White'), [{ tag: 'danger', label: 'Danger' }]);
  assert.deepEqual(core.chipTags('move::04 opportunity side::Black'), [{ tag: 'opportunity', label: 'Opportunity' }]);
  assert.deepEqual(core.chipTags('move::02 side::Black leech trap'), []);
  assert.deepEqual(core.chipTags(''), []);
  assert.deepEqual(core.chipTags('dangerous constructor'), []);
});

test('stripLabels: one label per half-move of every prototype note, the answer last', () => {
  for (const n of notes) {
    const labels = core.stripLabels(n.fields.Strip, n.fields.AnswerSAN);
    assert.equal(labels.length, parseMoves(n.fields.Line).length + 1, n.fields.Strip);
    assert.equal(labels[labels.length - 1], n.fields.AnswerSAN);
  }
  assert.deepEqual(core.stripLabels('1.e4 e5 2.Nf3', '2…Nc6'), ['1.e4', 'e5', '2.Nf3', '2…Nc6']);
});

test('parseCallout: steps from JSON, plain text from an older sync, nothing from bad JSON', () => {
  const c = core.parseCallout('{"kind":"danger","steps":[{"text":"a","play":["f3d4"]},{"text":"b","setup":["f3e5"],"play":["d8g5"],"arrows":[["g5","e5"]]}]}');
  assert.equal(c.kind, 'danger');
  assert.deepEqual(c.steps[1], { text: 'b', setup: ['f3e5'], play: ['d8g5'], arrows: [['g5', 'e5']], undo: 0, at: {}, mark: '', alt: false, label: '', tone: '' });
  const box = core.parseCallout('{"steps":[{"text":"Instead","play":["d4f5"],"undo":1,"at":{"-1":[["d4","f5"]]},"mark":"check"}]}').steps[0];
  assert.deepEqual([box.undo, box.at, box.mark], [1, { '-1': [['d4', 'f5']] }, 'check']);
  assert.deepEqual(c.steps[0].setup, []);
  const alt = core.parseCallout('{"steps":[{"alt":true,"label":"2…Nf6","tone":"fine","text":"t","play":["g8f6"]}]}').steps[0];
  assert.deepEqual([alt.alt, alt.label, alt.tone], [true, '2…Nf6', 'fine']);
  assert.deepEqual(core.parseCallout('4.Ng5 is a mistake.').steps, [{ text: '4.Ng5 is a mistake.', setup: [], play: [], arrows: [] }]);
  assert.deepEqual(core.parseCallout('{broken').steps, []);
  assert.deepEqual(core.parseCallout('').steps, []);
});

test('back boxes: one colour per arrow target across the card, first word per square', () => {
  const { cardHues, colourRuns } = core;
  // a real Bishop's Opening card: box 1 arrow f6-e4; box 2 arrows c4-f7, f6-e4
  const hue = cardHues([{ arrows: [['f6', 'e4']], at: {} },
                        { arrows: [], at: { '-1': [['c4', 'f7'], ['f6', 'e4']] } }]);
  assert.equal(hue('e4'), 'h0');
  assert.equal(hue('f7'), 'h1');
  assert.equal(hue('f6'), 'h0');            // starts only e4's arrows: their colour
  assert.equal(hue('c4'), 'h1');
  assert.equal(hue('d5'), '');
  const runs = colourRuns("White's bishop aims at f7 at once. 2…Nf6 develops and hits e4. Nf6 again, e4 again.", hue);
  assert.deepEqual(runs.filter((r) => r[1]), [['f7', 'h1'], ['2…Nf6', 'h0'], ['e4', 'h0']]);
  assert.equal(runs.map((r) => r[0]).join(''), "White's bishop aims at f7 at once. 2…Nf6 develops and hits e4. Nf6 again, e4 again.");
  // a square starting arrows of two colours stays plain; a target outranks a start
  const two = cardHues([{ arrows: [['c6', 'e5'], ['c6', 'd4'], ['e5', 'c6']], at: {} }]);
  assert.equal(two('c6'), 'h2');
  const split = cardHues([{ arrows: [['c6', 'e5'], ['c6', 'd4']], at: {} }]);
  assert.equal(split('c6'), '');
  // no arrows: nothing coloured, text kept whole
  assert.deepEqual(colourRuns('Why e4: 1.e4 takes the centre.', cardHues([{ arrows: [], at: {} }])),
                   [['Why e4: 1.e4 takes the centre.', '']]);
  // a square inside a longer word is never coloured
  assert.deepEqual(colourRuns('sale4 e4x', cardHues([{ arrows: [['d3', 'e4']], at: {} }])).filter((r) => r[1]), []);
});
