/*
 * Derp Chess card script, note type version 33.
 * Copyright (C) Derp Chess contributors. License: GPL-3.0-or-later (see LICENSE).
 *
 * The card knows no chess rules. It moves pieces where it is told, and judges a move only by the
 * position it produces: the card's answer position -> correct; a stored punishment position -> the
 * punishing sequence plays out (kind 'also' = another right answer, an endgame card's equally fast move;
 * feel 'draw' = the mistake an endgame card teaches, shown in red); anything else -> "Not this card's move".
 *
 * Templates call DerpChess.mount(el) on the element with id "dc"; its data-face is "front" or "back"
 * and its hidden [data-f] children hold the note's fields.
 */
(function (root) {
  'use strict';

  var VERSION = 33;
  var BOARD_REST = 302;     // px of a card that is not board: a 660 px window (a 6.1-inch iPhone in AnkiMobile) keeps the full board
  var FILES = 'abcdefgh';
  var SVG_NS = 'http://www.w3.org/2000/svg';
  var STEP_MS = 450;       // pause between moves when a line plays out (◀ Pause ▶ can stop it)
  var RETRY_MS = 1000;      // after a miss, how long before the board slides back for another try
  var PUNISH_STEP_MS = 450; // pause between moves when a punishment plays out on the front
  var HOLD_MS = 2000;       // a double attack inside it: arrows and words stay this long
  var LAST_MS = 2500;       // the punishment's last position stays this long before the board slides back
  var STEP_HOLD_MS = 1000;  // a back step: arrows on a move inside its line stay this long
  var ANSWER_MS = 700;      // the ✓ button of an opening back: the answer, with its arrows, before the line goes on
  var INTRO_MS = 900;       // a Blunder puzzle: the position before the user's move shows this long
  var PIECE_PREFIX = '_dc_cburnett_';

  var timers = [];
  var token = 0;

  // ---------------------------------------------------------------- position model (no DOM)
  // A position maps square -> { id, pc }. pc is colour + type ('wN'); id follows the piece so it can
  // slide from square to square.

  // An endgame card starts from its Start field (a FEN; its piece placement is used), not the opening
  // position: readCard sets BASE for the card on screen (one card at a time, like `token`).
  var BASE = null;
  function fromPlacement(fen) {
    var pos = {}, rows = String(fen).trim().split(' ')[0].split('/');
    for (var r = 0; r < 8 && r < rows.length; r++) {
      var f = 0;
      for (var i = 0; i < rows[r].length; i++) {
        var ch = rows[r].charAt(i);
        if (/[1-8]/.test(ch)) { f += +ch; continue; }
        var sq = FILES[f] + (8 - r), up = ch.toUpperCase(), c = ch === up ? 'w' : 'b';
        pos[sq] = { id: c + sq, pc: c + up };
        f++;
      }
    }
    return pos;
  }

  function startPosition() {
    if (BASE) return copy(BASE);
    var back = 'RNBQKBNR', pos = {};
    for (var i = 0; i < 8; i++) {
      var f = FILES[i];
      pos[f + '1'] = { id: 'w' + f + '1', pc: 'w' + back[i] };
      pos[f + '2'] = { id: 'w' + f + '2', pc: 'wP' };
      pos[f + '7'] = { id: 'b' + f + '7', pc: 'bP' };
      pos[f + '8'] = { id: 'b' + f + '8', pc: 'b' + back[i] };
    }
    return pos;
  }

  function copy(pos) {
    var p = {};
    for (var k in pos) if (Object.prototype.hasOwnProperty.call(pos, k)) p[k] = pos[k];
    return p;
  }

  // uci: 'g1f3', 'e1g1' (castling: the king's move; the rook follows), 'e7e8q' (promotion).
  function applyMove(pos, uci) {
    var from = uci.slice(0, 2), to = uci.slice(2, 4), promo = uci.charAt(4);
    var p = copy(pos);
    var m = p[from];
    if (!m) return p;
    delete p[from];
    var colour = m.pc.charAt(0), type = m.pc.charAt(1), pc = m.pc;
    if (type === 'P' && from.charAt(0) !== to.charAt(0) && !p[to]) {
      delete p[to.charAt(0) + from.charAt(1)];                       // en passant
    }
    if (type === 'K' && Math.abs(FILES.indexOf(from.charAt(0)) - FILES.indexOf(to.charAt(0))) === 2) {
      var r = from.charAt(1);
      var rookFrom = (to.charAt(0) === 'g' ? 'h' : 'a') + r, rookTo = (to.charAt(0) === 'g' ? 'f' : 'd') + r;
      if (p[rookFrom]) { p[rookTo] = p[rookFrom]; delete p[rookFrom]; }
    }
    if (type === 'P' && (to.charAt(1) === '8' || to.charAt(1) === '1')) {
      pc = colour + (promo || 'q').toUpperCase();
    }
    p[to] = { id: m.id, pc: pc };
    return p;
  }

  // "-N" in a list = back N moves (a step shows a threat, then takes it back).
  function playMoves(moves, from) {
    var p = from || startPosition(), before = [];
    for (var i = 0; i < moves.length; i++) {
      var m = moves[i];
      if (m.charAt(0) === '-') {
        var k = Math.min(parseInt(m.slice(1), 10) || 0, before.length);
        if (k) { p = before[before.length - k]; before.length -= k; }
        continue;
      }
      before.push(p);
      p = applyMove(p, m);
    }
    return p;
  }

  // The piece-placement part of a FEN: the key two positions are compared by.
  function placement(pos) {
    var rows = [];
    for (var r = 8; r >= 1; r--) {
      var row = '', empty = 0;
      for (var i = 0; i < 8; i++) {
        var m = pos[FILES[i] + r];
        if (!m) { empty++; continue; }
        if (empty) { row += empty; empty = 0; }
        row += m.pc.charAt(0) === 'w' ? m.pc.charAt(1) : m.pc.charAt(1).toLowerCase();
      }
      if (empty) row += empty;
      rows.push(row);
    }
    return rows.join('/');
  }

  function parseMoves(text) {
    return String(text || '').trim().split(/\s+/).filter(function (s) { return s.length > 0; });
  }

  // The punishment whose resulting position equals pos, or null.
  function findPunishment(start, punishments, pos) {
    var here = placement(pos);
    for (var i = 0; i < punishments.length; i++) {
      if (placement(applyMove(start, punishments[i].move)) === here) return punishments[i];
    }
    return null;
  }

  // ---------------------------------------------------------------- reading the note

  function field(el, name) {
    var f = el.querySelector('[data-f="' + name + '"]');
    return f ? f.textContent.trim() : '';
  }

  function readCard(el) {
    var card = {
      face: el.getAttribute('data-face') === 'back' ? 'back' : 'front',
      key: field(el, 'Key'),
      side: field(el, 'Side') === 'b' ? 'b' : 'w',
      line: parseMoves(field(el, 'Line')),
      answer: field(el, 'Answer'),
      answerSan: field(el, 'AnswerSAN'),
      fullLine: field(el, 'FullLine'),
      punishments: [],
      error: ''
    };
    var startFen = field(el, 'Start');
    BASE = startFen ? fromPlacement(startFen) : null;
    var raw = field(el, 'Punishments');
    if (raw) {
      try { card.punishments = JSON.parse(raw); } catch (e) { card.error = 'The Punishments field is not valid JSON.'; }
    }
    card.start = playMoves(card.line);
    card.target = applyMove(card.start, card.answer);
    return card;
  }

  // ---------------------------------------------------------------- timers (one card at a time)

  function later(ms, fn) {
    var mine = token;
    timers.push(setTimeout(function () { if (mine === token) fn(); }, ms));
  }

  function clearTimers() {
    for (var i = 0; i < timers.length; i++) clearTimeout(timers[i]);
    timers = [];
  }

  // ---------------------------------------------------------------- pausing and stepping a line
  // A line that plays itself (a punishment on the front, Show line, a step on the back) can be paused
  // and stepped. show(n, animate) draws the position after n of its `total` moves (0 = before the
  // first); delay(n) is the wait before move n+1. With onEnd, the line ends `endMs` after its last
  // move (or at once on ▶ there); without it, the last position stays and the middle button replays.
  // `first` = the move count it starts from (0 when absent); a replay starts at 0.
  function stepper(o) {
    var n = o.first || 0, paused = false, gen = 0, over = false;
    function label() { if (o.label) o.label(n >= o.total && !o.onEnd ? 'Replay' : paused ? 'Play' : 'Pause'); }
    function tick() {
      var mine = ++gen;
      if (paused) return;
      if (n >= o.total) {
        label();
        if (o.onEnd) later(o.endMs || 0, function () { if (mine === gen && !paused) end(); });
        return;
      }
      later(o.delay(n), function () { if (mine !== gen || paused) return; n++; o.show(n, true); tick(); });
    }
    function end() { if (over) return; over = true; gen++; o.onEnd(); }
    return {
      start: function () { o.show(n, !!o.slideIn); label(); tick(); },
      toggle: function () {
        if (over) return;
        if (n >= o.total && !o.onEnd) { n = 0; paused = false; o.show(0, false); label(); tick(); return; }
        paused = !paused;
        label();
        if (paused) gen++; else tick();
      },
      next: function () {
        if (over) return;
        paused = true; gen++;
        if (n < o.total) { n++; o.show(n, true); } else if (o.onEnd) { end(); return; }
        label();
      },
      prev: function () {
        if (over) return;
        paused = true; gen++;
        if (n > 0) { n--; o.show(n, true); }
        label();
      }
    };
  }

  // The ◀ Pause ▶ row (.dc-ctl) takes the place of the element marked .dc-hide-playing while a line
  // plays; it borrows that element's height so nothing below moves. A back has no such element: the
  // row keeps its own height and appears under the board while a line plays.
  function controls(el, on) {
    var ctl = el.querySelector('.dc-ctl'), other = el.querySelector('.dc-hide-playing');
    if (on && ctl && !el.classList.contains('dc-playing')) ctl.style.height = other && other.offsetHeight ? other.offsetHeight + 'px' : '';
    el.classList.toggle('dc-playing', !!on);
  }
  function ctlLabel(el) {
    return function (text) { var b = el.querySelector('[data-act="ctl-pause"]'); if (b) b.textContent = text; };
  }

  // ---------------------------------------------------------------- the board

  function squareAt(col, row, flipped) {
    return flipped ? FILES.charAt(7 - col) + (row + 1) : FILES.charAt(col) + (8 - row);
  }

  function cellOf(sq, flipped) {
    var f = FILES.indexOf(sq.charAt(0)), r = Number(sq.charAt(1));
    return flipped ? { col: 7 - f, row: r - 1 } : { col: f, row: 8 - r };
  }

  function buildBoard(boardEl, flipped) {
    boardEl.innerHTML = '';
    var squares = {};
    var grid = document.createElement('div');
    grid.className = 'dc-squares';
    for (var row = 0; row < 8; row++) {
      for (var col = 0; col < 8; col++) {
        var sq = squareAt(col, row, flipped);
        // A real <button> per square: AnkiMobile leaves taps on buttons to the card instead of
        // treating them as "show answer" gestures.
        var d = document.createElement('button');
        d.type = 'button';
        d.setAttribute('data-sq', sq);
        d.setAttribute('aria-label', sq);
        var dark = (FILES.indexOf(sq.charAt(0)) + Number(sq.charAt(1))) % 2 === 1;
        d.className = 'dc-sq ' + (dark ? 'dc-dark' : 'dc-light');
        if (col === 0) {
          var rl = document.createElement('span'); rl.className = 'dc-rank'; rl.textContent = sq.charAt(1); d.appendChild(rl);
        }
        if (row === 7) {
          var fl = document.createElement('span'); fl.className = 'dc-file'; fl.textContent = sq.charAt(0); d.appendChild(fl);
        }
        squares[sq] = d;
        grid.appendChild(d);
      }
    }
    var layer = document.createElement('div');
    layer.className = 'dc-pieces';
    boardEl.appendChild(grid);
    boardEl.appendChild(layer);
    var arrows = document.createElementNS(SVG_NS, 'svg');
    arrows.setAttribute('class', 'dc-arrows');
    arrows.setAttribute('viewBox', '0 0 8 8');
    boardEl.appendChild(arrows);
    return { el: boardEl, squares: squares, layer: layer, arrows: arrows, imgs: {}, flipped: flipped };
  }

  // animate=false places pieces without sliding (first paint, Reset).
  function drawPieces(board, pos, animate) {
    var seen = {};
    for (var sq in pos) {
      if (!Object.prototype.hasOwnProperty.call(pos, sq)) continue;
      var m = pos[sq], img = board.imgs[m.id], fresh = !img;
      if (fresh) {
        img = document.createElement('img');
        img.className = 'dc-piece dc-still';
        img.alt = '';
        img.draggable = false;
        board.imgs[m.id] = img;
        board.layer.appendChild(img);
      }
      var src = PIECE_PREFIX + m.pc + '.svg';
      if (img.getAttribute('src') !== src) img.setAttribute('src', src);
      var c = cellOf(sq, board.flipped);
      if (!animate) img.classList.add('dc-still');
      img.style.transform = 'translate(' + (c.col * 100) + '%,' + (c.row * 100) + '%)';
      img.classList.remove('dc-gone');
      seen[m.id] = true;
      if (fresh || !animate) { void img.offsetWidth; unstill(img); }
    }
    for (var id in board.imgs) {
      if (Object.prototype.hasOwnProperty.call(board.imgs, id) && !seen[id]) board.imgs[id].classList.add('dc-gone');
    }
  }

  function unstill(img) {
    var raf = root.requestAnimationFrame || function (f) { return setTimeout(f, 16); };
    raf(function () { img.classList.remove('dc-still'); });
  }

  // Arrows from square to square (a double attack: the attacker to each thing it hits); [] clears them.
  // A third item ('you' / 'reply') makes it a puzzle front's colour cue: coloured, starting at its ring.
  function drawArrows(board, pairs) {
    var svg = board.arrows;
    if (!svg) return;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    (pairs || []).forEach(function (p) {
      var a = cellOf(p[0], board.flipped), b = cellOf(p[1], board.flipped);
      var x1 = a.col + 0.5, y1 = a.row + 0.5, x2 = b.col + 0.5, y2 = b.row + 0.5;
      var dx = x2 - x1, dy = y2 - y1, len = Math.sqrt(dx * dx + dy * dy) || 1, ux = dx / len, uy = dy / len;
      var head = 0.42, w = 0.17, ex = x2 - ux * 0.18, ey = y2 - uy * 0.18, bx = ex - ux * head, by = ey - uy * head;
      var cue = p[2] ? ' dc-cue-' + p[2] : '', start = (p[2] === 'you' || p[2] === 'reply') ? 0.46 : 0.25;
      var line = document.createElementNS(SVG_NS, 'line');
      line.setAttribute('x1', x1 + ux * start); line.setAttribute('y1', y1 + uy * start);
      line.setAttribute('x2', bx); line.setAttribute('y2', by);
      line.setAttribute('class', 'dc-arrow-line' + cue);
      var tip = document.createElementNS(SVG_NS, 'polygon');
      tip.setAttribute('points', [ex, ey, bx - uy * w * 1.6, by + ux * w * 1.6, bx + uy * w * 1.6, by - ux * w * 1.6].join(' '));
      tip.setAttribute('class', 'dc-arrow-head' + cue);
      svg.appendChild(line);
      svg.appendChild(tip);
    });
  }

  // A puzzle front's colour cues: the game move's piece ringed with an arrow in red, the
  // reply Intro names in purple. Built from the Punishments entry sync marks with game_label; none = null.
  function gameCues(card) {
    var g = null;
    card.punishments.forEach(function (p) { if (!g && p && p.game_label && p.move) g = p; });
    if (!g) return null;
    var c = { you: g.game_label, reply: null, list: [{ uci: g.move, who: 'you' }] };
    if (g.reply_label && g.reply && g.reply[0]) {
      c.reply = g.reply_label;
      c.list.push({ uci: g.reply[0], who: 'reply' });
    }
    return c;
  }

  function drawCues(board, list) {
    drawArrows(board, list.map(function (c) { return [c.uci.slice(0, 2), c.uci.slice(2, 4), c.who]; }));
    list.forEach(function (c) {
      var a = cellOf(c.uci.slice(0, 2), board.flipped);
      var ring = document.createElementNS(SVG_NS, 'circle');
      ring.setAttribute('cx', a.col + 0.5); ring.setAttribute('cy', a.row + 0.5); ring.setAttribute('r', 0.44);
      ring.setAttribute('class', 'dc-cue-ring dc-cue-' + c.who);
      if (board.arrows) board.arrows.appendChild(ring);
    });
  }

  // The banner's Intro with the cued moves' words coloured to match their arrows (text nodes, no HTML).
  function colourTitle(el, cues) {
    var t = el.querySelector('.dc-banner-title');
    if (!t || !cues) return;
    var text = t.textContent, at = 0;
    t.textContent = '';
    [[cues.you, 'you'], [cues.reply, 'reply']].forEach(function (m) {
      var i = m[0] ? text.indexOf(m[0], at) : -1;
      if (i < 0) return;
      t.appendChild(document.createTextNode(text.slice(at, i)));
      var s = document.createElement('span');
      s.className = 'dc-cue-' + m[1];
      s.textContent = m[0];
      t.appendChild(s);
      at = i + m[0].length;
    });
    t.appendChild(document.createTextNode(text.slice(at)));
  }

  function markSquares(board, marks) {
    for (var sq in board.squares) {
      if (!Object.prototype.hasOwnProperty.call(board.squares, sq)) continue;
      var d = board.squares[sq];
      d.classList.toggle('dc-last', sq === marks.lastFrom || sq === marks.lastTo);
      d.classList.toggle('dc-sel', sq === marks.sel);
      d.classList.toggle('dc-hint', sq === marks.hint);
    }
  }

  function squareFromEvent(ev) {
    var t = ev.target;
    while (t && t.getAttribute && !t.getAttribute('data-sq')) t = t.parentNode;
    return t && t.getAttribute ? t.getAttribute('data-sq') : null;
  }

  // How the front went, handed to the back of the same card: 'right' (first try), 'missed' (any
  // wrong move), 'shown' (watched the line) or null (no move). Desktop Anki keeps one page for both
  // sides (window survives); sessionStorage covers a reader that reloads between them.
  var CARRY = 'derp-chess-carry';

  function remember(key, outcome) {
    var v = { key: key, outcome: outcome };
    root.__dcCarry = v;
    try { root.sessionStorage.setItem(CARRY, JSON.stringify(v)); } catch (e) { /* storage off */ }
  }

  function recall(key) {
    var v = root.__dcCarry;
    if (!v) {
      try { v = JSON.parse(root.sessionStorage.getItem(CARRY) || 'null'); } catch (e) { v = null; }
    }
    return v && v.key === key ? v.outcome : null;
  }

  // Whole-card colour after a move: 'right' (green), 'wrong' (orange) or '' (neutral).
  function setFeel(feel) {
    var b = document.body;
    if (!b) return;
    b.classList.toggle('dc-feel-right', feel === 'right');
    b.classList.toggle('dc-feel-wrong', feel === 'wrong');
    b.classList.toggle('dc-feel-draw', feel === 'draw');
  }

  // ---------------------------------------------------------------- the front: one move, judged

  var CHECK_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12.5l5 5L20 6.5"/></svg>';
  var X_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 6l12 12M18 6L6 18"/></svg>';

  function setBanner(el, icon, title, sub) {
    var i = el.querySelector('.dc-icon');
    if (i) {
      i.className = 'dc-icon' + (icon ? ' dc-icon-' + icon : '');
      i.innerHTML = icon === 'check' ? CHECK_SVG : icon === 'x' ? X_SVG : '';
    }
    var t = el.querySelector('.dc-banner-title'), s = el.querySelector('.dc-banner-sub');
    if (t) t.textContent = title;
    if (s) s.textContent = String(sub || '').replace(/…/g, '…\u2060');   // a word joiner: '7…Nf3#' never splits
  }

  function mountFront(el, card, board) {
    var st;
    var missed = false;     // any wrong move on this showing of the card
    var shown = false;      // watching the answer's line keeps this showing an Again, including after Reset
                            // (a puzzle's game replay shows only the moves before it, so it never does)
    var cur = null;         // the line playing now (stepper), if any
    var cues = gameCues(card), cuesOn = !!cues;   // the colour cues: up until the first tap; back on Reset or a miss
    function showCues() { if (cues && cuesOn) drawCues(board, cues.list); }
    function hideCues() { if (cuesOn) { cuesOn = false; drawArrows(board, []); } }
    var promotion = document.createElement('div');
    promotion.className = 'dc-buttons dc-promotion';
    promotion.hidden = true;
    promotion.setAttribute('aria-label', 'Choose promotion piece');
    el.querySelector('.dc-banner-text').appendChild(promotion);
    [['q', 'Queen'], ['r', 'Rook'], ['b', 'Bishop'], ['n', 'Knight']].forEach(function (choice) {
      var button = document.createElement('button');
      button.type = 'button';
      button.textContent = choice[1];
      button.setAttribute('data-promotion', choice[0]);
      button.addEventListener('click', function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        if (!st.promotion) return;
        var uci = st.promotion + choice[0];
        st.promotion = null;
        st.pos = applyMove(st.pos, uci);
        judge(uci);
      });
      promotion.appendChild(button);
    });

    function fresh() {
      return { pos: card.start, sel: null, last: card.line[card.line.length - 1] || null, result: null, hint: false, busy: false, promotion: null };
    }

    function paint(animate) {
      promotion.hidden = !st.promotion;
      var last = st.last;
      markSquares(board, {
        lastFrom: last ? last.slice(0, 2) : null, lastTo: last ? last.slice(2, 4) : null,
        sel: st.sel, hint: st.hint && !st.result ? card.answer.slice(0, 2) : null
      });
      drawPieces(board, st.pos, animate);
      var hb = el.querySelector('[data-act="hint"]');
      if (hb) hb.setAttribute('aria-pressed', st.hint && !st.result ? 'true' : 'false');
    }

    function idleBanner() {
      if (card.error) { setBanner(el, 'x', card.error, 'Edit the note to fix it.'); return; }
      if (st.hint) setBanner(el, '', 'Hint: the ringed piece moves.', 'Where it goes is still up to you.');
      else if (field(el, 'Intro')) { setBanner(el, '', field(el, 'Intro'), 'Tap a piece, then the square it moves to.'); colourTitle(el, cues); }
      else setBanner(el, '', 'Tap a piece, then the square it moves to.', 'One move. The card checks the final position.');
    }

    // After a miss, the board slides back to the card's position so the user can try again; the
    // banner keeps saying what went wrong.
    function rewind(title, sub, icon) {
      cur = null;
      controls(el, false);
      st = fresh();
      drawArrows(board, []);
      cuesOn = !!cues;
      showCues();
      paint(true);
      setFeel('');
      setBanner(el, icon === undefined ? 'x' : icon, title, sub);
    }

    function judge(uci) {
      st.last = uci;
      st.sel = null;
      st.hint = false;
      if (placement(st.pos) === placement(card.target)) {
        st.result = 'right';
        paint(true);
        setFeel('right');
        remember(card.key, shown ? 'shown' : missed ? 'missed' : 'right');
        setBanner(el, 'check', card.answerSan + ' — correct',
          shown ? 'You watched the replay, so this one is an Again.' :
          missed ? 'You missed first, so this one is an Again.' : 'Show the answer, then grade yourself.');
        return;
      }
      var also = findPunishment(card.start, card.punishments, st.pos);
      if (also && also.kind === 'also') {      // an endgame card: as fast as the card's move, so right too
        st.result = 'right';
        paint(true);
        setFeel('right');
        remember(card.key, shown ? 'shown' : missed ? 'missed' : 'right');
        setBanner(el, 'check', also.san + ' — correct',
          shown ? 'You watched the replay, so this one is an Again.' :
          missed ? 'You missed first, so this one is an Again.' : 'Show the answer, then grade yourself.');
        return;
      }
      missed = true;
      remember(card.key, shown ? 'shown' : 'missed');
      st.busy = true;
      var pun = also;
      if (pun && pun.kind === 'close') {
        // about as good as the card's move: still a miss, but no orange
        var title = pun.san + ' is not this card’s move';
        st.result = 'close';
        paint(true);
        setBanner(el, '', title, pun.text || '');
        later(RETRY_MS, function () { rewind(title, (pun.text ? pun.text + ' ' : '') + 'Try again.', ''); });
        return;
      }
      setFeel(pun && pun.feel === 'draw' ? 'draw' : 'wrong');   // red: the mistake an endgame card teaches
      if (pun) {
        st.result = 'punished';
        paint(true);
        setBanner(el, 'x', pun.san + ' is incorrect', 'Watch the reply…');
        var arr = pun.arrows || {};    // a double attack inside the line: arrows + its words, held
        var reply = pun.reply || [], from = st.pos, title = pun.san + ' is incorrect';
        cur = stepper({
          total: reply.length, endMs: LAST_MS, slideIn: true, label: ctlLabel(el),
          delay: function (n) { return PUNISH_STEP_MS + (n > 0 && arr[n - 1] ? HOLD_MS : 0); },
          show: function (n, animate) {
            st.pos = playMoves(reply.slice(0, n), from);
            st.last = n ? reply[n - 1] : uci;
            paint(animate);
            drawArrows(board, arr[n - 1] ? arr[n - 1].pairs : []);
            setBanner(el, 'x', title, n === reply.length ? (pun.text || '') : arr[n - 1] ? arr[n - 1].text : 'Watch the reply…');
          },
          onEnd: function () { drawArrows(board, []); rewind(title, (pun.text ? pun.text + ' ' : '') + 'Try again.'); }
        });
        if (reply.length) controls(el, true);
        cur.start();
        return;
      }
      st.result = 'wrong';
      paint(true);
      setBanner(el, 'x', field(el, 'Miss') || 'Not this card’s move', '');
      later(RETRY_MS, function () { rewind(field(el, 'Miss') || 'Not this card’s move', 'Try again.'); });
    }

    function tap(sq) {
      if (st.busy || st.result || st.promotion || card.error) return;
      hideCues();
      var m = st.pos[sq];
      if (m && m.pc.charAt(0) === card.side) {
        st.sel = st.sel === sq ? null : sq;
        paint(true);
        return;
      }
      if (!st.sel) return;
      var uci = st.sel + sq;
      var moving = st.pos[st.sel].pc;
      if ((moving === 'wP' && sq.charAt(1) === '8') || (moving === 'bP' && sq.charAt(1) === '1')) {
        st.promotion = uci;
        paint(false);
        setBanner(el, '', 'Promote to which piece?', '');
        return;
      }
      st.pos = applyMove(st.pos, uci);
      judge(uci);
    }

    function reset() {
      clearTimers();
      token++;
      cur = null;
      controls(el, false);
      st = fresh();
      cuesOn = !!cues;
      drawArrows(board, []);
      showCues();
      paint(true);
      setFeel('');
      idleBanner();
    }

    function showLine() {
      clearTimers();
      token++;
      setFeel('');
      var sf = parseInt(field(el, 'ShowFrom'), 10), game = !isNaN(sf);
      if (!game) { shown = true; remember(card.key, 'shown'); }
      hideCues();
      st = fresh();
      var base = game ? playMoves(card.line.slice(0, sf)) : startPosition();
      st.pos = base;
      st.last = null;
      st.busy = true;
      st.result = 'shown';
      paint(true);
      setBanner(el, '', game ? 'Your game, the last few moves…' : BASE ? 'Playing the answer…' : 'Playing the line from move 1…', '');
      var moves = game ? card.line.slice(sf) : card.line.concat([card.answer]);
      cur = stepper({
        total: moves.length, endMs: 1500, label: ctlLabel(el),
        delay: function () { return STEP_MS; },
        show: function (n, animate) {
          st.pos = playMoves(moves.slice(0, n), base);
          st.last = n ? moves[n - 1] : (game && sf ? card.line[sf - 1] : null);
          paint(animate);
          if (n !== moves.length) return;
          if (game) setBanner(el, '', 'Back at the puzzle', 'Now find the move.');
          else setBanner(el, '', 'Line: ' + card.fullLine, 'You watched the answer, so this one is an Again.');
        },
        onEnd: function () { cur = null; controls(el, false); if (game) { st = fresh(); paint(false); } else st.busy = false; }
      });
      controls(el, true);
      cur.start();
    }

    function toggleHint() {
      if (st.busy || st.result || st.promotion) return;
      hideCues();
      st.hint = !st.hint;
      paint(true);
      idleBanner();
    }

    st = fresh();
    remember(card.key, null);   // a new showing of this card starts clean
    var intro = field(el, 'Intro');
    if (intro && field(el, 'Bottom') !== card.side) { // Blunder: play in the user's move
      st.pos = playMoves(card.line.slice(0, -1));
      st.last = card.line[card.line.length - 2] || null;
      st.busy = true;
      paint(false);
      setBanner(el, '', intro, '');
      colourTitle(el, cues);
      later(INTRO_MS, function () {
        st = fresh(); paint(true); showCues();
        setBanner(el, '', intro, 'Tap a piece, then the square it moves to.'); colourTitle(el, cues);
      });
    } else {
      paint(false);
      showCues();
      idleBanner();
    }

    board.el.addEventListener('click', function (ev) {
      var sq = squareFromEvent(ev);
      if (sq) tap(sq);
    });
    var acts = { hint: toggleHint, line: showLine, reset: reset,
                 'ctl-prev': function () { if (cur) cur.prev(); },
                 'ctl-pause': function () { if (cur) cur.toggle(); },
                 'ctl-next': function () { if (cur) cur.next(); } };
    var buttons = el.querySelectorAll('[data-act]');
    for (var i = 0; i < buttons.length; i++) {
      (function (b) {
        b.addEventListener('click', function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          var fn = acts[b.getAttribute('data-act')];
          if (fn) fn();
        });
      })(buttons[i]);
    }
  }

  // ---------------------------------------------------------------- the back: the answer, played once

  // The back keeps the front's layout and colour: the board stays where it was, the strip's chip now
  // holds the answer, and the banner says how the front went.
  var BACK_BANNER = {
    right: ['check', 'right', 'Correct, first try', ''],
    missed: ['x', 'wrong', 'Missed first: grade Again', ''],
    shown: ['', 'wrong', 'Line watched: grade Again', '']
  };

  // The tags the back shows as chips: only the ones the app gives a meaning; side::, move::,
  // opening:: and the user's own tags stay in Anki's browser. The Callout sentence sits under the chip.
  var CHIPS = { danger: 'Danger', opportunity: 'Opportunity', blunder: 'Blunder' };
  function chipTags(tags) {
    return String(tags || '').split(/\s+/).filter(function (t) { return CHIPS.hasOwnProperty(t); })
      .map(function (t) { return { tag: t, label: CHIPS[t] }; });
  }

  // The back's move strip as buttons, one per half-move (the answer last): a tap sets the board to the
  // position before that move, then plays it and every move after it up to the answer, the move being
  // played lit in the strip. On an opening back the answer itself plays its ✓ button's line instead (v33). Buttons, not plain elements: on AnkiMobile a tap on a plain element is a
  // review tap, which on the answer side could grade the card.
  function stripLabels(strip, answerSan) {
    return parseMoves(strip).concat(answerSan ? [answerSan] : []);
  }

  function tappableStrip(el, stripEl, card, board) {
    var moves = card.line.concat([card.answer]);
    var labels = stripLabels(field(el, 'Strip'), card.answerSan);
    if (labels.length !== moves.length) return;          // leave the plain strip rather than mislabel moves
    stripEl.innerHTML = '';
    stripEl.classList.add('dc-strip-tap');
    var btns = labels.map(function (label, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'dc-mv' + (i === moves.length - 1 ? ' dc-mv-answer' : '');
      b.setAttribute('data-act', 'mv' + i);
      b.textContent = label;
      b.addEventListener('click', function (ev) {
        ev.stopPropagation();
        if (i === moves.length - 1 && answerPlay) {
          btns.forEach(function (o) { o.classList.remove('dc-mv-now'); });
          answerPlay();
        } else play(i);
      });
      stripEl.appendChild(b);
      return b;
    });
    function show(n, animate) {           // the position after the first n moves
      var last = n ? moves[n - 1] : null;
      markSquares(board, { lastFrom: last ? last.slice(0, 2) : null, lastTo: last ? last.slice(2, 4) : null });
      drawPieces(board, playMoves(moves.slice(0, n)), animate);
      btns.forEach(function (b, j) { b.classList.toggle('dc-mv-now', j === n - 1); });
    }
    function play(i) {
      clearTimers();
      token++;
      drawArrows(board, []);
      stepsOff();
      show(i, false);
      for (var j = i; j < moves.length; j++) {
        (function (n) { later(400 + STEP_MS * (n - i), function () { show(n + 1, true); }); })(j);
      }
    }
  }

  // The Callout field: {"kind": "danger" | "opportunity", "steps": [{text, setup, play, arrows}]} (JSON),
  // or plain text from an older sync. Each step is a button: a tap sets the board to the card's position
  // plus `setup` (no animation), plays `play` move by move, then draws `arrows` ([[from, to], …]). Optional:
  // `undo` = start that many half-moves before the card's position; `at` = {move index: arrows} drawn and
  // held right after that move ("-1" = before the first); `mark` = 'x' / 'check' shows ✗ / ✓ for the number.
  // `label` = the step's short button name (v31: opening cards show every step as a button in one row, words
  // in one box under it); `alt` = an alternate move (v30), whose button, once tapped, takes the colour of
  // `tone` (fine / worse / bad).
  function parseCallout(text) {
    var t = String(text || '').trim();
    if (!t) return { steps: [] };
    if (t.charAt(0) !== '{') return { steps: [{ text: t, setup: [], play: [], arrows: [] }] };
    try {
      var c = JSON.parse(t);
      return { kind: c.kind || '', steps: (c.steps || []).map(function (s) {
        return { text: String(s.text || ''), setup: s.setup || [], play: s.play || [], arrows: s.arrows || [], undo: s.undo || 0, at: s.at || {}, mark: s.mark || '',
                 alt: !!s.alt, label: String(s.label || ''), tone: String(s.tone || '') };
      }) };
    } catch (e) { return { steps: [] }; }
  }

  var stepsOff = function () {};
  var answerPlay = null;    // plays the ✓ button's line of the opening back on screen; null on any other card

  // Colour-coded boxes: each arrow's target square gets one colour for the whole card (first come, first
  // served); arrows are drawn in their target's colour, and a box's first word naming that square (the
  // square, or a move landing there) shares it. A square that only starts arrows takes their colour when
  // they all share one; a square that starts arrows of two colours stays plain.
  var HUES = ['h0', 'h1', 'h2', 'h3'];
  function cardHues(steps) {
    var all = [];
    steps.forEach(function (s) {
      all = all.concat(s.arrows || []);
      Object.keys(s.at || {}).forEach(function (k) { all = all.concat(s.at[k]); });
    });
    var hue = {}, from = {}, n = 0;
    all.forEach(function (a) { if (!(a[1] in hue)) hue[a[1]] = HUES[n++ % HUES.length]; });
    all.forEach(function (a) {
      var h = hue[a[1]];
      from[a[0]] = (a[0] in from && from[a[0]] !== h) ? '' : h;
    });
    return function (sq) { return hue[sq] || from[sq] || ''; };
  }
  function tint(list, hueOf) {
    return (list || []).map(function (a) { return [a[0], a[1], hueOf(a[1])]; });
  }
  // [[text, hue], …] covering `text` in order; hue '' = plain.
  var MOVE_WORD = /(\d+(?:\.|…))?(?:[KQRBN]?[a-h]?[1-8]?x?([a-h][1-8])(?:=[QRBN])?[+#]?)(?![\w])/g;
  function colourRuns(text, hueOf) {
    var out = [], at = 0, m, said = {};
    MOVE_WORD.lastIndex = 0;
    while ((m = MOVE_WORD.exec(text))) {
      var h = hueOf(m[2]);
      if (!h || said[m[2]] || (m.index > 0 && /\w/.test(text.charAt(m.index - 1)))) continue;
      said[m[2]] = true;
      if (m.index > at) out.push([text.slice(at, m.index), '']);
      out.push([m[0], h]);
      at = m.index + m[0].length;
    }
    if (at < text.length) out.push([text.slice(at), '']);
    return out;
  }
  function colourWords(t, text, hueOf) {
    t.textContent = '';
    colourRuns(text, hueOf).forEach(function (r) {
      if (!r[1]) { t.appendChild(document.createTextNode(r[0])); return; }
      var w = document.createElement('span');
      w.className = 'dc-cue-' + r[1];
      w.textContent = r[0];
      t.appendChild(w);
    });
  }

  function mountSteps(el, card, board) {
    answerPlay = null;
    var box = el.querySelector('.dc-steps');
    if (!box) return;
    var steps = parseCallout(field(el, 'Callout')).steps, hues = cardHues(steps);
    box.innerHTML = '';
    // card v31: a card whose steps all carry a label (opening cards) shows them as buttons under the board's
    // controls, with one text box under them for the tapped button's words; so every button is reachable
    // without scrolling the board away. v32: two rows: the card's own steps (the ✓ answer, and a trap card's
    // boxes) share a full-width first row in larger buttons, the alternates sit in a second row below it
    var chips = steps.length > 0 && steps.every(function (s) { return s.label; });
    // v33: that text box is a button too: a tap plays the line of the words it shows (a plain element would be
    // a review tap on AnkiMobile)
    var chipMain = null, chipAlts = null, chipText = null, shownStep = 0;
    if (chips) {
      chipMain = document.createElement('div');
      chipMain.className = 'dc-chips dc-chips-main';
      box.appendChild(chipMain);
      if (steps.some(function (s) { return s.alt; })) {
        chipAlts = document.createElement('div');
        chipAlts.className = 'dc-chips dc-chips-alts';
        box.appendChild(chipAlts);
      }
      chipText = document.createElement('button');
      chipText.type = 'button';
      chipText.setAttribute('data-act', 'words');
      chipText.className = 'dc-chip-text';
      chipText.addEventListener('click', function (ev) { ev.stopPropagation(); tapStep(shownStep); });
      box.appendChild(chipText);
    }
    var rows = steps.map(function (s, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('data-act', 'step' + i);
      if (chips) {
        b.className = 'dc-chip' + (s.alt ? ' dc-chip-alt' : ' dc-chip-' + (s.mark || 'n'));
        if (!s.alt && (s.mark === 'x' || s.mark === 'check')) {
          var ic = document.createElement('span');
          ic.className = 'dc-chip-icon';
          ic.innerHTML = s.mark === 'check' ? CHECK_SVG : X_SVG;
          b.appendChild(ic);
        }
        b.appendChild(document.createTextNode(s.label));
        b.addEventListener('click', function (ev) {
          ev.stopPropagation();
          tapStep(i);
        });
        (s.alt ? chipAlts : chipMain).appendChild(b);
        return b;
      }
      b.className = 'dc-step';
      var n = document.createElement('span');
      n.className = 'dc-step-n';
      var live = s.play.length || s.arrows.length;
      if (s.mark === 'x' || s.mark === 'check') {
        n.className += ' dc-mark-' + s.mark;
        n.innerHTML = s.mark === 'check' ? CHECK_SVG : X_SVG;
      } else n.textContent = live ? '▶ ' + (i + 1) : String(i + 1);
      var t = document.createElement('span');
      t.className = 'dc-step-text';
      colourWords(t, s.text, hues);
      b.appendChild(n);
      b.appendChild(t);
      if (live) b.addEventListener('click', function (ev) { ev.stopPropagation(); run(i); });
      box.appendChild(b);
      return b;
    });
    function tapStep(i) { if (steps[i].play.length || steps[i].arrows.length) run(i); else show(i); }
    function show(i) {
      var s = steps[i];
      shownStep = i;
      rows.forEach(function (r) { r.classList.remove('dc-step-now'); });
      rows[i].classList.add('dc-step-now');
      if (s.alt && s.tone) rows[i].classList.add('dc-alt-' + s.tone);
      colourWords(chipText, s.text, hues);
      chipText.className = 'dc-chip-text dc-chip-text-' + (s.alt ? (s.tone || 'n') : (s.mark || 'n'));
    }
    if (chips) {
      show(0);
      steps.forEach(function (s, i) {       // the last ✓ of the card's own is the answer's button
        if (s.mark === 'check' && !s.alt && s.play.length) answerPlay = function () { run(i); };
      });
    }
    var cur = null;
    stepsOff = function () {
      rows.forEach(function (r) { r.classList.remove('dc-step-now'); });
      cur = null;
      controls(el, false);
    };
    var ctlActs = { 'ctl-prev': 'prev', 'ctl-pause': 'toggle', 'ctl-next': 'next' };
    Object.keys(ctlActs).forEach(function (a) {
      var b = el.querySelector('[data-act="' + a + '"]');
      if (b) b.addEventListener('click', function (ev) { ev.preventDefault(); ev.stopPropagation(); if (cur) cur[ctlActs[a]](); });
    });
    function run(i) {
      var s = steps[i];
      clearTimers();
      token++;
      stepsOff();
      if (chips) show(i); else rows[i].classList.add('dc-step-now');
      drawArrows(board, []);
      var origin = s.undo ? playMoves(card.line.slice(0, card.line.length - s.undo)) : card.start;
      var from = playMoves(s.setup, origin), last = s.setup[s.setup.length - 1] || card.line[card.line.length - 1 - s.undo] || null;
      if (!s.play.length) {                 // a "why" step: arrows only
        markSquares(board, { lastFrom: last ? last.slice(0, 2) : null, lastTo: last ? last.slice(2, 4) : null });
        drawPieces(board, from, false);
        later(400, function () { drawArrows(board, tint(s.arrows, hues)); });
        return;
      }
      // a ✓ line starts with the answer already on the board, held only briefly; one that first shows the
      // threat the answer stops starts before it
      var own = chips && s.mark === 'check' && !s.setup.length && !s.undo;
      var isAnswer = function (n) { return own && n > 0 && (s.play[n - 1] === card.answer || s.play[n - 1].charAt(0) === '-'); };
      cur = stepper({
        total: s.play.length, label: ctlLabel(el), first: isAnswer(1) && s.play.length > 1 ? 1 : 0,
        delay: function (n) { return isAnswer(n) ? ANSWER_MS : (n ? STEP_MS : 250) + (s.at[n - 1] ? STEP_HOLD_MS : 0); },
        show: function (n, animate) {
          var mv = n ? s.play[n - 1] : last;
          if (mv && mv.charAt(0) === '-') mv = null;
          markSquares(board, { lastFrom: mv ? mv.slice(0, 2) : null, lastTo: mv ? mv.slice(2, 4) : null });
          drawPieces(board, playMoves(s.play.slice(0, n), from), animate);
          drawArrows(board, tint(s.at[n - 1] || (n === s.play.length ? s.arrows : []), hues));
        }
      });
      controls(el, true);
      cur.start();
    }
  }

  function mountBack(el, card, board) {
    var outcome = recall(card.key);
    var b = BACK_BANNER[outcome] || ['', '', 'No move tried', ''];
    setFeel(b[1]);
    setBanner(el, b[0], b[2], b[3]);
    var answerMarks = { lastFrom: card.answer.slice(0, 2), lastTo: card.answer.slice(2, 4) };
    if (outcome === 'right') {
      // the user just played it: show it as it stands, no replay
      markSquares(board, answerMarks);
      drawPieces(board, card.target, false);
    } else {
      var last = card.line[card.line.length - 1] || null;
      markSquares(board, { lastFrom: last ? last.slice(0, 2) : null, lastTo: last ? last.slice(2, 4) : null });
      drawPieces(board, card.start, false);
      later(350, function () {
        markSquares(board, answerMarks);
        drawPieces(board, card.target, true);
      });
    }
    mountSteps(el, card, board);
    var stripEl = el.querySelector('.dc-strip');
    if (stripEl) tappableStrip(el, stripEl, card, board);
    var tagsEl = el.querySelector('.dc-tags');
    if (tagsEl) {
      tagsEl.innerHTML = '';
      chipTags(field(el, 'Tags')).forEach(function (c) {
        var chip = document.createElement('span');
        chip.className = 'dc-chip dc-chip-' + c.tag;
        chip.textContent = c.label;
        tagsEl.appendChild(chip);
      });
    }
  }

  // ---------------------------------------------------------------- a term card: the name's moves

  // A move written the short way, for the term front's bubbles (the user's own moves): piece letter,
  // x for a capture, the square; when a second piece of the same kind could also go there, its file
  // (or rank) is added. No check sign: the card knows no checks.
  function reaches(pos, from, to, type) {
    var f0 = FILES.indexOf(from.charAt(0)), r0 = Number(from.charAt(1));
    var df = FILES.indexOf(to.charAt(0)) - f0, dr = Number(to.charAt(1)) - r0;
    var adf = Math.abs(df), adr = Math.abs(dr);
    if (type === 'N') return adf * adr === 2;
    if (type === 'K') return adf <= 1 && adr <= 1;
    var straight = df === 0 || dr === 0, diag = adf === adr;
    if (type === 'R' ? !straight : type === 'B' ? !diag : !(straight || diag)) return false;
    var sf = df > 0 ? 1 : df < 0 ? -1 : 0, sr = dr > 0 ? 1 : dr < 0 ? -1 : 0;
    for (var k = 1; k < Math.max(adf, adr); k++) {
      if (pos[FILES.charAt(f0 + sf * k) + (r0 + sr * k)]) return false;
    }
    return true;
  }

  function sanOf(pos, uci) {
    var from = uci.slice(0, 2), to = uci.slice(2, 4), m = pos[from];
    if (!m) return uci;
    var type = m.pc.charAt(1);
    var capture = !!pos[to] || (type === 'P' && from.charAt(0) !== to.charAt(0));
    if (type === 'K' && Math.abs(FILES.indexOf(from.charAt(0)) - FILES.indexOf(to.charAt(0))) === 2) {
      return to.charAt(0) === 'g' ? 'O-O' : 'O-O-O';
    }
    if (type === 'P') {
      var p = (capture ? from.charAt(0) + 'x' : '') + to;
      if (to.charAt(1) === '8' || to.charAt(1) === '1') p += '=' + (uci.charAt(4) || 'q').toUpperCase();
      return p;
    }
    var others = [];
    for (var sq in pos) {
      if (Object.prototype.hasOwnProperty.call(pos, sq) && sq !== from && pos[sq].pc === m.pc && reaches(pos, sq, to, type)) others.push(sq);
    }
    var dis = '';
    if (others.length) {
      var sameFile = others.some(function (o) { return o.charAt(0) === from.charAt(0); });
      var sameRank = others.some(function (o) { return o.charAt(1) === from.charAt(1); });
      dis = !sameFile ? from.charAt(0) : !sameRank ? from.charAt(1) : from;
    }
    return type + dis + (capture ? 'x' : '') + to;
  }

  // The move bubbles: one per half-move. Empty ones show only the move number ("1.", blank for Black's
  // reply); a played one shows its move. The front has no move names (it would give them away), so
  // its bubbles take the user's own moves as they are played.
  function plyLabel(i, san) { return (i % 2 === 0 ? (i / 2 + 1) + '.' : '') + san; }

  function buildBubbles(stripEl, count, sans) {
    stripEl.innerHTML = '';
    var out = [];
    for (var i = 0; i < count; i++) {
      var b = document.createElement('span');
      b.className = 'dc-ply';
      b.setAttribute('data-empty', i % 2 === 0 ? (i / 2 + 1) + '.' : ' ');
      b.setAttribute('data-move', sans[i] || '');
      stripEl.appendChild(b);
      out.push(b);
    }
    return out;
  }

  function paintBubbles(bubbles, at, grade) {
    bubbles.forEach(function (b, i) {
      var done = i < at;
      b.textContent = done ? b.getAttribute('data-move') : b.getAttribute('data-empty');
      b.classList.toggle('dc-ply-done', done);
      b.classList.toggle('dc-ply-now', i === at - 1);
      b.classList.toggle('dc-ply-right', done && grade[i] === 'right');
      b.classList.toggle('dc-ply-wrong', done && grade[i] === 'wrong');
    });
  }

  // Per bubble: 'right' where the user's move at that point is the name's move, 'wrong' anywhere else
  // (a different move, or none played); no grades at all when nothing was played.
  function gradeMoves(moves, played) {
    if (!played.length) return [];
    return moves.map(function (mv, i) { return played[i] === mv ? 'right' : 'wrong'; });
  }

  function wireButtons(el, acts) {
    var buttons = el.querySelectorAll('[data-act]');
    for (var i = 0; i < buttons.length; i++) {
      (function (b) {
        b.addEventListener('click', function (ev) {
          ev.preventDefault();
          ev.stopPropagation();
          var fn = acts[b.getAttribute('data-act')];
          if (fn) fn();
        });
      })(buttons[i]);
    }
  }

  // Front: the name, the starting position and empty bubbles. The user plays the name's moves, both
  // sides, from move 1; each move fills the next bubble. Nothing is judged here: the moves go to the
  // back, which colours each bubble green (the name's move at that point) or orange (anything else,
  // or not played).
  function termFront(el, key, moves, board, bubbles) {
    var played = [], sel = null;

    function paint(animate) {
      var last = played[played.length - 1] || null;
      markSquares(board, { lastFrom: last ? last.slice(0, 2) : null, lastTo: last ? last.slice(2, 4) : null, sel: sel });
      drawPieces(board, playMoves(played), animate);
      paintBubbles(bubbles, played.length, []);
      remember(key, played.join(' '));
    }

    function tap(sq) {
      if (played.length >= moves.length) return;
      var pos = playMoves(played);
      var turn = played.length % 2 === 0 ? 'w' : 'b';
      var m = pos[sq];
      if (m && m.pc.charAt(0) === turn) { sel = sel === sq ? null : sq; paint(true); return; }
      if (!sel) return;
      var uci = sel + sq;
      bubbles[played.length].setAttribute('data-move', plyLabel(played.length, sanOf(pos, uci)));
      played.push(uci);
      sel = null;
      paint(true);
    }

    paint(false);
    board.el.addEventListener('click', function (ev) {
      var sq = squareFromEvent(ev);
      if (sq) tap(sq);
    });
    wireButtons(el, {
      undo: function () { if (played.length) played.pop(); sel = null; paint(true); },
      restart: function () { played = []; sel = null; paint(true); }
    });
  }

  // Back: the same layout; the board plays the name's moves from the start and the bubbles fill in,
  // stopping on the position the name stands for; ◀ ▶ step through it, Replay starts over. When the
  // front was played, each bubble is green where the user's move at that point was the name's move and
  // orange where it was not (or was never played); a front left unplayed leaves the bubbles plain.
  function mountTerm(el) {
    var back = el.getAttribute('data-face') === 'back';
    var key = field(el, 'Key');
    var moves = parseMoves(field(el, 'Line'));
    var board = buildBoard(el.querySelector('.dc-board'), field(el, 'Side') === 'b');
    var stripEl = el.querySelector('.dc-term-strip');
    var bubbles = stripEl ? buildBubbles(stripEl, moves.length, back ? parseMoves(field(el, 'Strip')) : []) : [];

    if (!back) { termFront(el, key, moves, board, bubbles); return; }

    var grade = gradeMoves(moves, parseMoves(recall(key)));
    var at = 0;

    function show(n, animate) {
      at = Math.max(0, Math.min(moves.length, n));
      var last = at ? moves[at - 1] : null;
      markSquares(board, { lastFrom: last ? last.slice(0, 2) : null, lastTo: last ? last.slice(2, 4) : null });
      drawPieces(board, playMoves(moves.slice(0, at)), animate);
      paintBubbles(bubbles, at, grade);
    }

    function stop() { clearTimers(); token++; }

    function play() {
      stop();
      show(0, false);
      moves.forEach(function (mv, i) {
        later(400 + STEP_MS * i, function () { show(i + 1, true); });
      });
    }

    wireButtons(el, {
      prev: function () { stop(); show(at - 1, true); },
      next: function () { stop(); show(at + 1, true); },
      replay: play
    });
    play();
  }

  // ---------------------------------------------------------------- entry point

  // Showing the answer: no button for it. On AnkiMobile a tap on a plain element (the message box, the
  // name, empty space) is a review tap, which shows the answer; taps on <button>s and the board go to the
  // card. AnkiMobile gives card scripts no show-answer call (the unofficial one fakes a second tap, which
  // on the answer side could grade the card), so the card leaves that tap to AnkiMobile. Desktop Anki and
  // AnkiDroid get the same click through their own show-answer call; Space works as always.
  function flipOnTap(el) {
    el.addEventListener('click', function (ev) {
      if (ev.target && ev.target.closest && ev.target.closest('button, a, .dc-board')) return;
      flip();
    });
  }

  function flip() {
    if (typeof root.pycmd === 'function') root.pycmd('ans');
    else if (root.AnkiDroidJS && typeof root.showAnswer === 'function') root.showAnswer();
  }

  function mountCard(el) {
    if (!el) return;
    clearTimers();
    token++;
    BASE = null;            // a card with its own start (Endgame, Pattern) must not leave it to the next card: AnkiMobile keeps this script loaded between cards
    setFeel('');            // the page body outlives the card on desktop Anki
    if (el.getAttribute('data-face') !== 'back') flipOnTap(el);
    if (el.getAttribute('data-kind') === 'term') { mountTerm(el); return; }
    var deck = el.querySelector('.dc-deck');
    if (deck && !deck.children.length) deck.textContent = deck.textContent.replace(/::/g, ' › ');
    var card = readCard(el);
    var prompt = el.querySelector('.dc-prompt-text');
    if (prompt) prompt.textContent = field(el, 'Prompt') || (card.side === 'w' ? 'White to move' : 'Black to move');
    el.classList.toggle('dc-side-b', card.side === 'b');
    var board = buildBoard(el.querySelector('.dc-board'), (field(el, 'Bottom') || card.side) === 'b');   // a puzzle keeps the user's side at the bottom
    if (card.face === 'back') mountBack(el, card, board);
    else mountFront(el, card, board);
  }

  // ---------------------------------------------------------------- fitting the phone screen

  // Every message the front's banner can show for this card (keep in step with mountFront's setBanner
  // calls): the banner keeps the height of the tallest, so nothing under it moves after a miss.
  function frontMessages(el, card) {
    var c = [['', 'Tap a piece, then the square it moves to.', 'One move. The card checks the final position.'],
             ['', 'Hint: the ringed piece moves.', 'Where it goes is still up to you.'],
             ['check', card.answerSan + ' — correct', 'You missed first, so this one is an Again.'],
             ['check', card.answerSan + ' — correct', 'Show the answer, then grade yourself.'],
             ['x', field(el, 'Miss') || 'Not this card’s move', 'Try again.']];
    var intro = field(el, 'Intro');
    if (intro) c.push(['', intro, 'Tap a piece, then the square it moves to.']);
    if (field(el, 'ShowFrom')) c.push(['', 'Back at the puzzle', 'Now find the move.']);
    else c.push(['', 'Line: ' + card.fullLine, 'You watched the answer, so this one is an Again.']);
    card.punishments.forEach(function (p) {
      var text = p.text || '';
      if (p.kind === 'also') { c.push(['check', p.san + ' — correct', 'You missed first, so this one is an Again.'], ['check', p.san + ' — correct', 'Show the answer, then grade yourself.']); return; }
      if (p.kind === 'close') { c.push(['', p.san + ' is not this card’s move', (text ? text + ' ' : '') + 'Try again.']); return; }
      var title = p.san + ' is incorrect';
      c.push(['x', title, 'Watch the reply…'], ['x', title, text], ['x', title, (text ? text + ' ' : '') + 'Try again.']);
      var arr = p.arrows || {};
      Object.keys(arr).forEach(function (k) { c.push(['x', title, arr[k].text || '']); });
    });
    return c;
  }

  function reserveBanner(el) {
    var ban = el.querySelector('.dc-banner'), ic = el.querySelector('.dc-icon');
    var t = el.querySelector('.dc-banner-title'), s = el.querySelector('.dc-banner-sub');
    if (!ban || !ic || !t || !s || el.getAttribute('data-face') === 'back') return;
    var keep = [ic.className, ic.innerHTML, Array.prototype.slice.call(t.childNodes), s.textContent], most = 0;   // the title's nodes: Intro's coloured words survive
    ban.style.minHeight = '';
    frontMessages(el, readCard(el)).forEach(function (m) {
      setBanner(el, m[0], m[1], m[2]);
      most = Math.max(most, ban.getBoundingClientRect().height);
    });
    ic.className = keep[0]; ic.innerHTML = keep[1]; s.textContent = keep[3];
    t.textContent = '';
    keep[2].forEach(function (n) { t.appendChild(n); });
    ban.style.minHeight = Math.ceil(most) + 'px';
  }

  // The front's strip drawn like the back's: the back's move chips (plain text here) and the "?" chip as
  // wide as the answer, so the strip wraps the same on both faces and the board stays put on the flip.
  function frontStrip(el) {
    if (el.getAttribute('data-face') === 'back' || el.getAttribute('data-kind') === 'term') return;
    var strip = el.querySelector('.dc-strip'), next = el.querySelector('.dc-next'), txt = el.querySelector('.dc-strip-text');
    if (!strip || !next) return;
    var chip = next.textContent.trim(), labels = parseMoves(txt ? txt.textContent : '');
    if (labels.length === parseMoves(field(el, 'Line')).length) {     // tappableStrip makes the back's chips only then
      strip.innerHTML = '';
      strip.classList.add('dc-strip-tap');
      labels.forEach(function (l) {
        var b = document.createElement('span');
        b.className = 'dc-mv';
        b.textContent = l;
        strip.appendChild(b);
      });
      next = document.createElement('span');
      next.className = 'dc-mv dc-mv-answer';
      strip.appendChild(next);
    }
    next.textContent = field(el, 'AnswerSAN');
    var wide = next.getBoundingClientRect().width;
    next.textContent = chip || '?';
    next.style.minWidth = Math.ceil(wide) + 'px';
  }

  // A long opening name wraps under the prompt: then it drops its leading dot.
  function nameDot(el) {
    var n = el.querySelector('.dc-prompt-name'), t = el.querySelector('.dc-prompt-text');
    if (!n || !t) return;
    n.classList.remove('dc-wrapped');
    n.classList.toggle('dc-wrapped', n.getBoundingClientRect().top > t.getBoundingClientRect().top + 4);
  }

  // One board size for the window, the same on every card and both faces: as wide as the text; a window
  // shorter than the card's budget (BOARD_REST + board) makes it smaller, never under 240 px. The card's width
  // and the window's height are not final when the card appears: AnkiMobile shrinks the window as its bottom bar
  // loads, without a resize event (709 -> 647 px within 0.25 s), so mount measures again.
  function sizeBoard(el) {
    var w = el.getBoundingClientRect().width - 32, h = (root.innerHeight || 0) - BOARD_REST;
    el.style.setProperty('--dc-board', Math.floor(Math.max(240, h > 0 ? Math.min(w, h) : w)) + 'px');
  }

  var onResize = null, onVisible = null, watcher = null, mounts = 0;
  function mount(el) {
    if (!el) return;
    var me = ++mounts;
    mountCard(el);
    frontStrip(el);
    nameDot(el);
    sizeBoard(el);
    reserveBanner(el);
    function again() { if (me === mounts) { nameDot(el); sizeBoard(el); } }
    if (watcher) watcher.disconnect();
    watcher = null;
    if (root.ResizeObserver) {
      watcher = new root.ResizeObserver(again);
      watcher.observe(el);
    }
    if (root.requestAnimationFrame) root.requestAnimationFrame(again);
    if (root.setTimeout) { root.setTimeout(again, 250); root.setTimeout(again, 1000); }
    if (root.visualViewport && root.visualViewport.addEventListener) {
      if (onVisible) root.visualViewport.removeEventListener('resize', onVisible);
      onVisible = again;
      root.visualViewport.addEventListener('resize', onVisible);
    }
    if (!root.addEventListener) return;
    if (onResize) root.removeEventListener('resize', onResize);
    onResize = again;
    root.addEventListener('resize', onResize);
  }

  var api = {
    version: VERSION,
    mount: mount,
    core: {
      startPosition: startPosition, fromPlacement: fromPlacement, applyMove: applyMove, playMoves: playMoves,
      placement: placement, parseMoves: parseMoves, findPunishment: findPunishment,
      sanOf: sanOf, gradeMoves: gradeMoves, chipTags: chipTags, stripLabels: stripLabels,
      parseCallout: parseCallout, cardHues: cardHues, colourRuns: colourRuns
    }
  };
  root.DerpChess = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
