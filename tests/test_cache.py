"""Offline regression checks for interrupted caches, game filters, and engine history."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import chess
import chess.engine
from derp_chess import cache, games
from derp_chess.engine import Engine
from derp_chess.explorer import Explorer


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)

    def test_interrupted_replace_preserves_previous_file(self):
        target = self.folder / "saved.json"
        target.write_text('{"good": true}')
        with patch.object(Path, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                cache.write_text(target, '{"new": true}')
        self.assertEqual(json.loads(target.read_text()), {"good": True})
        self.assertEqual(list(self.folder.iterdir()), [target])

    def engine(self):
        engine = Engine("unused", "17", 1, 1, self.folder)
        return engine

    def test_engine_history_and_clock_have_distinct_keys(self):
        engine = self.engine()
        repeated = chess.Board()
        for san in "Nf3 Nf6 Ng1 Ng8".split():
            repeated.push_san(san)
        same_position = chess.Board(repeated.fen())
        fresh = chess.Board()
        self.assertEqual(repeated.epd(), fresh.epd())
        self.assertNotEqual(engine._identity(repeated), engine._identity(same_position))
        self.assertNotEqual(engine._identity(same_position), engine._identity(fresh))

    def test_old_engine_cache_is_not_reused(self):
        engine, board = self.engine(), chess.Board()
        old = f"line|{board.epd()}|sf17|d1|t1|h64|p12"
        (self.folder / (hashlib.sha1(old.encode()).hexdigest() + ".json")).write_text(
            json.dumps({"cp": 999, "mate": None, "pv": ["e2e4"]}))
        info = {"score": chess.engine.PovScore(chess.engine.Cp(20), chess.WHITE),
                "pv": [chess.Move.from_uci("e2e4")]}
        with patch.object(engine, "_open") as sf:
            sf.return_value.analyse.return_value = info
            self.assertEqual(engine.line(board)["cp"], 20)
            sf.return_value.analyse.assert_called_once()

    def test_engine_corrupt_and_illegal_cached_lines_recompute(self):
        engine, board = self.engine(), chess.Board()
        info = {"score": chess.engine.PovScore(chess.engine.Cp(20), chess.WHITE),
                "pv": [chess.Move.from_uci("e2e4")]}
        with patch.object(engine, "_open") as sf:
            sf.return_value.analyse.return_value = info
            engine.line(board)
            target = next(self.folder.glob("*.json"))
            for broken in ('{"cp":', '{"cp": 20, "mate": null, "pv": ["e2e5"]}'):
                target.write_text(broken)
                self.assertEqual(engine.line(board)["pv"], ["e2e4"])
            self.assertEqual(sf.return_value.analyse.call_count, 3)
            engine.line(board)
            self.assertEqual(sf.return_value.analyse.call_count, 3)

    def test_top_cache_recovery_and_distinct_search_options(self):
        engine, board = self.engine(), chess.Board()
        info = {"score": chess.engine.PovScore(chess.engine.Cp(20), chess.WHITE),
                "pv": [chess.Move.from_uci("e2e4")]}
        with patch.object(engine, "_open") as sf:
            sf.return_value.analyse.return_value = [info]
            self.assertEqual(engine.top(board), [("e4", 20)])
            next(self.folder.glob("*.json")).write_text("[]")
            self.assertEqual(engine.top(board), [("e4", 20)])
            sf.return_value.analyse.return_value = info
            engine.line(board, 1)
            engine.line(board, 2)
            self.assertEqual(len(list(self.folder.glob("*.json"))), 3)

    def test_explorer_recovers_corrupt_cache(self):
        explorer = Explorer("", ["rapid"], self.folder)
        board = chess.Board()
        response = {"white": 1, "draws": 0, "black": 0, "moves": [
            {"san": "e4", "white": 1, "draws": 0, "black": 0}]}
        with patch.object(explorer, "_fetch", return_value=response) as fetch:
            for broken in ("{", '{"moves": [], "white": "bad", "draws": 0, "black": 0}'):
                explorer._file(board, [1600]).write_text(broken)
                self.assertEqual(explorer.moves(board, [1600])[0], 1)
            self.assertEqual(fetch.call_count, 2)
            explorer.moves(board, [1600])
            self.assertEqual(fetch.call_count, 2)

    def fetch_games(self, speeds=None, since=""):
        return games.fetch("Player", since, speeds or ["rapid"], "", self.folder)

    def test_bad_download_keeps_good_copy(self):
        good = '{"id":"one", "moves":"e4", "speed":"rapid"}\n'
        with patch("urllib.request.urlopen", return_value=io.BytesIO(good.encode())):
            self.assertEqual(len(self.fetch_games()[0]), 1)
        saved = next(self.folder.glob("*.ndjson"))
        for bad in ('{"id":', '{"error": "failed"}'):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(bad.encode())):
                result, where = self.fetch_games()
            self.assertEqual(result[0]["id"], "one")
            self.assertIn("saved copy", where)
            self.assertEqual(saved.read_text(), good)

    def test_offline_different_filters_do_not_reuse_export(self):
        good = b'{"id":"one", "moves":"e4", "speed":"blitz"}\n'
        with patch("urllib.request.urlopen", return_value=io.BytesIO(good)):
            self.fetch_games(["blitz"], "2026-01-01")
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            self.assertEqual(self.fetch_games(["rapid"], "2026-01-01")[0], [])
            self.assertEqual(self.fetch_games(["blitz"], "2025-01-01")[0], [])
            self.assertEqual(len(self.fetch_games(["blitz"], "2026-01-01")[0]), 1)

    def test_every_lichess_request_names_the_repo(self):
        """Explorer, game download and the setup check each send a User-Agent carrying the repo link."""
        sent = []

        def urlopen(req, timeout=None):
            sent.append(req.get_header("User-agent"))
            reply = io.BytesIO(b'{"moves": [], "white": 0, "draws": 0, "black": 0, "opening": null}')
            reply.status = 200
            return reply
        import check_setup
        with patch("urllib.request.urlopen", urlopen):
            Explorer("lip_fake", ["rapid"], self.folder)._fetch(chess.Board(), [1600])
            self.fetch_games()
            check_setup._get(check_setup.ACCOUNT, "")
        self.assertEqual(len(sent), 3)
        for agent in sent:
            self.assertIn("https://github.com/SuikaCider/derp-chess", agent)

    def test_legacy_fallback_filters_and_warns_coverage(self):
        rows = [{"id": "rapid", "speed": "rapid", "createdAt": games.since_ms("2026-02-01")},
                {"id": "blitz", "speed": "blitz", "createdAt": games.since_ms("2026-02-01")},
                {"id": "old", "speed": "rapid", "createdAt": games.since_ms("2025-01-01")},
                {"id": "unknown", "createdAt": games.since_ms("2026-02-01")}]
        (self.folder / "player.ndjson").write_text("\n".join(map(json.dumps, rows)))
        with patch("urllib.request.urlopen", side_effect=OSError("offline")):
            result, where = self.fetch_games(since="2026-01-01")
        self.assertEqual([g["id"] for g in result], ["rapid"])
        self.assertIn("coverage unknown", where)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CacheTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"➡️ {'ALL PASS' if result.wasSuccessful() else 'FAILED'} ({result.testsRun} checks)")
    print("Next: run the remaining tests before syncing (README sync)")
    sys.exit(0 if result.wasSuccessful() else 1)
