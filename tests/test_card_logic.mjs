// Logic tests for the card script (no browser needed):  node --test tests/
// DERP_CHESS_NOTES=<path> checks another notes file instead of card/prototype_notes.json.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const { core } = require(path.join(here, '..', 'card', '_derp_chess_v1.js'));
const { startPosition, applyMove, playMoves, placement, parseMoves, findPunishment } = core;
const notesPath = process.env.DERP_CHESS_NOTES || path.join(here, '..', 'card', 'prototype_notes.json');
const notes = JSON.parse(readFileSync(notesPath, 'utf8')).notes;

test('start position', () => {
  assert.equal(placement(startPosition()), 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR');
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
