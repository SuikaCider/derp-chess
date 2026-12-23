"""Offline checks for incremental review, durable plans, and apply retries."""
import ast
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync
import test_sync as fixtures
from derp_chess import pipeline


def game(gid, stamp=1, moves='e4 e5'):
    return {'id': gid, 'createdAt': stamp, 'moves': moves, 'status': 'mate',
            'players': {'white': {'user': {'id': 'player'}}}}


def build_empty(games, *args):
    return [], {'games': 1, 'opportunity': 0, 'blunder': 0, 'none': 1}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        sync.install_card.failures.clear()

    def review(self, games, fingerprint='v1', rebuild=False):
        return pipeline.incremental_puzzles(games, 'player', '', None, None, 'Chess', self.folder,
                                             fingerprint, rebuild, out=lambda *a, **k: None)

    def test_zero_result_is_checkpointed_and_new_games_only_are_analyzed(self):
        with patch.object(pipeline.puzzles, 'build', side_effect=build_empty) as build:
            self.review([game('old')])
            build.reset_mock()
            _, report = self.review([game('new', 2), game('old')])
            self.assertEqual([c.args[0][0]['id'] for c in build.call_args_list], ['new'])
            self.assertEqual((report['analyzed'], report['reused'], report['none']), (1, 1, 2))

    def test_interruption_retries_only_unfinished_games_oldest_first(self):
        def fail_second(gs, *args):
            if gs[0]['id'] == 'second':
                raise RuntimeError('interrupted')
            return build_empty(gs)
        with patch.object(pipeline.puzzles, 'build', side_effect=fail_second):
            with self.assertRaises(RuntimeError):
                self.review([game('second', 2), game('first')])
        with patch.object(pipeline.puzzles, 'build', side_effect=build_empty) as build:
            self.review([game('second', 2), game('first')])
            self.assertEqual([c.args[0][0]['id'] for c in build.call_args_list], ['second'])

    def test_changed_game_reanalyzed_and_changed_rules_require_explicit_rebuild(self):
        with patch.object(pipeline.puzzles, 'build', side_effect=build_empty) as build:
            self.review([game('one')])
            self.review([game('one', moves='d4 d5')])
            self.assertEqual(build.call_count, 2)
            with self.assertRaisesRegex(ValueError, '--rebuild-puzzles'):
                self.review([game('one')], fingerprint='v2')
            self.review([game('one')], fingerprint='v2', rebuild=True)
            self.assertEqual(build.call_count, 3)

    def test_ongoing_and_invalid_games_are_not_checkpointed(self):
        with patch.object(pipeline.puzzles, 'build', side_effect=build_empty) as build:
            _, r = self.review([dict(game('ongoing'), status='started')])
            self.assertEqual(r['pending'], 1)
            with self.assertRaises(ValueError):
                self.review([game('bad', moves='e4 impossible')])
            build.assert_not_called()
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_corrupt_checkpoint_recomputed(self):
        with patch.object(pipeline.puzzles, 'build', side_effect=build_empty) as build:
            self.review([game('one')])
            next(self.folder.glob('*.json')).write_text('{')
            self.review([game('one')])
            self.assertEqual(build.call_count, 2)

    def test_existing_candidates_survive_incremental_run_and_can_be_admitted_later(self):
        def selected(gs, *args):
            gid=gs[0]['id']
            return [{'fields': {'Key': gid+'#0'}, 'tags': ['blunder'], 'deck': 'Chess', 'swing': 40}], {
                'games': 1, 'opportunity': 0, 'blunder': 1, 'none': 0}
        with patch.object(pipeline.puzzles, 'build', side_effect=selected):
            self.review([game('one')])
        with patch.object(pipeline.puzzles, 'build', side_effect=AssertionError('must reuse')):
            notes, _ = self.review([game('one')])
        anki=fixtures.FakeAnki(); r=sync.Report(out=lambda _:None)
        self.assertEqual(sync.admit_puzzles(anki, notes, 0, r)[1], 1)
        self.assertEqual(len(sync.admit_puzzles(anki, notes, 15, r)[0]), 1)

    def test_plan_roundtrip_tamper_and_settings_mismatch(self):
        path=self.folder/'plan.json'; data={'created':'now', 'puzzles': {'notes': []}}
        pipeline.write_result(path, 'v1', data)
        self.assertEqual(pipeline.read_result(path,'v1')['payload'], data)
        with self.assertRaises(ValueError): pipeline.read_result(path,'v2')
        saved=json.loads(path.read_text()); saved['payload']['created']='tampered'
        path.write_text(json.dumps(saved))
        with self.assertRaises(ValueError): pipeline.read_result(path,'v1')

    def test_apply_retry_does_not_analyze_duplicate_or_overwrite_user_notes(self):
        a=fixtures.FakeAnki()
        def anki(action, **kw):
            return 6 if action=='version' else a(action, **kw)
        s={'anki':{'parent_deck':'Chess'},'cards':{}}
        result={'puzzles':{'notes':[{'fields':{'Key':'one#0'},'tags':['blunder'],'deck':'Chess::2 Puzzles','swing':30}],
                           'eligible_games':[]}}
        with patch.object(sync.install_card,'install_note_type',return_value='current'), \
             patch.object(sync,'analyze',side_effect=AssertionError('no analysis')), \
             patch.object(sync.games_mod,'fetch',side_effect=AssertionError('no fetch')), \
             patch.object(sync,'Engine',side_effect=AssertionError('no engine')):
            self.assertEqual(sync.apply_analysis(s,result,anki=anki),0)
            nid=next(iter(a.notes)); a.notes[nid]['fields']['Notes for Claude']='Keep this'
            self.assertEqual(sync.apply_analysis(s,result,anki=anki),0)
            self.assertEqual(len(a.notes),1)
            self.assertEqual(a.notes[nid]['fields']['Notes for Claude'],'Keep this')
            self.assertEqual(a.writes.count('sync'),4)

    def test_analysis_only_saves_plan_without_anki_and_apply_only_skips_analysis(self):
        s={'_dir':self.folder,'lichess':{},'anki':{'parent_deck':'Chess'},'cards':{}}
        result={'created':'now','scope':'puzzles','puzzles':{'notes':[], 'eligible_games':[]}}
        with patch.object(sync.settings_mod,'load',return_value=s), \
             patch.object(sys,'argv',['sync.py','--only','puzzles','--analyze-only']), \
             patch.object(sync,'analyze',return_value=result), \
             patch.object(sync.install_card,'Anki',side_effect=AssertionError('analysis must not use Anki')):
            self.assertEqual(sync.main(),0)
        plan=self.folder/'analysis/plans/puzzles.json'
        self.assertEqual(pipeline.read_result(plan,sync.plan_recipe(s,'puzzles'))['payload'],result)
        with patch.object(sync.settings_mod,'load',return_value=s), \
             patch.object(sys,'argv',['sync.py','--only','puzzles','--apply-only']), \
             patch.object(sync,'analyze',side_effect=AssertionError('apply must not analyze')), \
             patch.object(sync,'apply_analysis',return_value=0) as apply:
            self.assertEqual(sync.main(),0)
            self.assertEqual(apply.call_args.args[1],result)

    def test_duplicate_order_repair_does_not_touch_studied_or_other_models(self):
        a=fixtures.FakeAnki(); r=sync.Report(out=lambda _:None)
        notes=fixtures.wave_notes();sync.sync_notes(a,notes,False,r)
        ids=sorted(a.cards)
        for cid in ids[:2]: a.cards[cid]['due']=10
        a.cards[ids[2]].update(type=2,queue=2,due=999)
        a.cards[99999]={'cardId':99999,'type':0,'due':20}
        original=copy.deepcopy(a.cards)
        sync.sync_order(a,notes,False,r)
        self.assertFalse(r.failures)
        self.assertEqual([a.cards[cid]['due'] for cid in ids[:2]],[21,22])
        self.assertEqual(a.cards[ids[2]],original[ids[2]])
        self.assertEqual(a.cards[99999],original[99999])
        a.writes.clear();sync.sync_order(a,notes,False,r)
        self.assertEqual(a.writes,[])

    def test_one_sync_at_a_time(self):
        with tempfile.TemporaryDirectory() as d:
            first=sync.hold_lock(Path(d))
            self.assertIsNotNone(first)
            self.assertIsNone(sync.hold_lock(Path(d)))
            first.close()
            again=sync.hold_lock(Path(d))
            self.assertIsNotNone(again); again.close()

    def test_duplicate_repair_reads_every_new_card_in_batches(self):
        a=fixtures.FakeAnki(); r=sync.Report(out=lambda _:None)
        notes=fixtures.wave_notes();sync.sync_notes(a,notes,False,r)
        ids=sorted(a.cards)
        for cid in ids[:2]: a.cards[cid]['due']=10
        for k in range(1200):
            a.cards[200000+k]={'cardId':200000+k,'type':0,'due':k}
        a.cards[200000+1199]['due']=5000
        reads=[];orig=a.a_cardsInfo
        a.a_cardsInfo=lambda cards:(reads.append(len(cards)),orig(cards))[1]
        sync.sync_order(a,notes,False,r)
        self.assertFalse(r.failures)
        self.assertTrue(all(n<=500 for n in reads),reads)
        self.assertEqual(sorted(a.cards[cid]['due'] for cid in ids[:2]),[5001,5002])

    def apply_openings(self, anki):
        """sync.apply_analysis with five opening cards, two of them locked, and their name cards (all locked)."""
        cs=[fixtures.card('White','e4 e5','Nf3',60),fixtures.card('White','e4 c5','Nf3',30),
            fixtures.card('White','e4 e5 Nf3 Nc6','Bc4',30),fixtures.card('White','e4 e5 Nf3 Nc6 Bc4 Bc5','c3',20),
            fixtures.card('Black','e4','e5',70,group='first moves')]
        w,b=([c for c in cs if c.side==side] for side in ('White','Black'))
        met,_=fixtures.T.met(cs,fixtures.NAMES)
        content={'white':[vars(c) for c in w],'black':[vars(c) for c in b],
                 'notes':[fixtures.N.note(c,'Chess') for c in fixtures.N.ordered(w,b)],
                 'terms':[fixtures.T.note(t,'Chess') for t in met],
                 'term_dependencies':{t.key:sorted(t.keys) for t in met}}
        s={'anki':{'parent_deck':'Chess','new_per_day_openings':0},'cards':{},'repertoire':{}}
        def call(action,**kw):
            return 6 if action=='version' else {} if action=='getReviewsOfCards' else anki(action,**kw)
        with patch.object(sync.install_card,'install_note_type',return_value='current'), \
             contextlib.redirect_stdout(io.StringIO()):
            return sync.apply_analysis(s,{'openings':content,'reached':{}},anki=call)

    def new_and_open(self, a):
        return sorted(n['fields'].get('FullLine') or n['fields']['Name'] for i,n in a.notes.items()
                      if a.cards[i+1]['type']==0 and a.cards[i+1]['queue']!=-1)

    def test_a_sync_stopped_while_adding_leaves_no_locked_card_open(self):
        whole=fixtures.FakeAnki(); self.assertEqual(self.apply_openings(whole),0)
        right=self.new_and_open(whole)
        self.assertEqual(len(right),3)
        for stop in range(2,len(whole.notes)+1):
            a=fixtures.FakeAnki(); add,n=a.a_addNote,[0]
            def dying(note):
                n[0]+=1
                if n[0]==stop: raise TimeoutError('timed out')
                return add(note)
            a.a_addNote=dying
            with self.assertRaises(TimeoutError): self.apply_openings(a)
            self.assertLessEqual(set(self.new_and_open(a)),set(right),f'stopped at card {stop}')
            a.a_addNote=add
            self.assertEqual(self.apply_openings(a),0)
            self.assertEqual(self.new_and_open(a),right,f'stopped at card {stop}, then run again')

    def test_a_note_that_reads_back_wrong_leaves_no_locked_card_open(self):
        a=fixtures.FakeAnki(); add=a.a_addNote
        def lossy(note):
            nid=add(note); a.notes[nid]['tags']=[]
            a.a_addNote=add
            return nid
        a.a_addNote=lossy
        self.assertEqual(self.apply_openings(a),1)
        self.assertEqual(self.apply_openings(a),0)
        self.assertEqual(len(self.new_and_open(a)),3)

    def test_openings_recipe_covers_every_module_their_text_comes_from(self):
        """A module the opening cards import and the recipe leaves out: its update would keep the old text."""
        package=Path(pipeline.__file__).parent
        s={'lichess':{},'anki':{'parent_deck':'Chess'}}
        read=[]; real=Path.read_bytes
        with patch.object(Path,'read_bytes',lambda p:(read.append(p.stem),real(p))[1]):
            pipeline.recipe(s,'openings')
        ours={p.stem for p in package.glob('*.py')}
        used=set()
        for name in set(read)&ours-{'pipeline'}:
            for node in ast.walk(ast.parse((package/f'{name}.py').read_text())):
                if isinstance(node,ast.ImportFrom) and node.level:
                    used|={node.module} if node.module else {x.name for x in node.names}
        # cache only stores; games is read as its results, which the content's own fingerprint holds
        self.assertEqual(used&ours-set(read)-{'cache','games'},set())

    # An openings failure in a scope-all sync skips openings; the puzzles still apply.
    def outage_run(self, argv, openings_error=None, endgames=None, per_week=15, principles=None):
        s={'_dir':self.folder,'lichess':{},'stockfish':{'path':'sf','version':'x','depth':1,'threads':1},
           'anki':{'parent_deck':'Chess','new_puzzles_per_week':per_week},'cards':{}}
        a=fixtures.FakeAnki()
        def anki(action, **kw):
            return 6 if action=='version' else a(action, **kw)
        note={'fields':{'Key':'one#0'},'tags':['blunder'],'deck':'Chess::2 Puzzles','swing':30}
        report={'analyzed':1,'reused':0,'none':0,'pending':0,'details':[]}
        def openings(*args):
            if openings_error: raise openings_error
            return {'notes':[]}, {}, {}
        with patch.object(sync.settings_mod,'load',return_value=s), patch.object(sys,'argv',['sync.py',*argv]), \
             patch.object(sync,'Engine'), patch.object(sync.pipeline,'recipe',return_value='r'), \
             patch.object(sync.pipeline,'incremental_puzzles',return_value=([note],report)), \
             patch.object(sync,'analyze_openings',side_effect=openings), \
             patch.object(sync.endgames_mod,'build',side_effect=endgames or (lambda *a: [])), \
             patch.object(sync.patterns_mod,'build',side_effect=lambda *a: []), \
             patch.object(sync.principles_mod,'build',side_effect=principles or (lambda *a: [])), \
             patch.object(sync.install_card,'install_note_type',return_value='current'), \
             patch.object(sync.install_card,'Anki',return_value=anki):
            code=sync.main()
        if openings_error:  # its traceback keeps main()'s frame, and so the sync lock, alive in this process
            openings_error.__traceback__=None
        text=max((self.folder/'reports').glob('*.txt')).read_text()
        return code, text, a

    def test_full_sync_openings_failure_still_applies_puzzles(self):
        from derp_chess.explorer import ExplorerDown, ExplorerTokenError
        for exc in (ExplorerDown('lichess explorer unreachable (TimeoutError)'),
                    ExplorerTokenError('check lichess.token'), ValueError('broken tree')):
            with self.subTest(type(exc).__name__):
                code,text,a=self.outage_run(['--only','all'],exc)
                self.assertEqual(code,1)
                self.assertEqual([n['fields']['Key'] for n in a.notes.values()],['one#0'])
                self.assertIn(f'OPENINGS   skipped · {type(exc).__name__}: {exc}',text)
                self.assertIn('➡️ PARTIAL · Anki apply · the rest applied · openings skipped',text)
                self.assertIn('--analyze-only --only openings',text)
                self.assertNotIn('STOP',text)

    def test_puzzles_off_leaves_them_out_of_a_full_sync_only(self):
        code,text,a=self.outage_run(['--only','all','--analyze-only'],per_week=0)
        self.assertEqual((code,a.notes),(0,{}))
        self.assertIn('PUZZLES    off (new_puzzles_per_week = 0)',text)
        code,text,a=self.outage_run(['--only','puzzles','--analyze-only'],per_week=0)
        self.assertEqual(code,0)
        self.assertIn('selected 1',text)

    def test_full_sync_saves_the_openings_plan_under_its_own_name(self):
        self.outage_run(['--only','all','--analyze-only'])
        saved=json.loads((self.folder/'analysis/plans/openings.json').read_text())
        self.assertEqual((saved['payload']['scope'],saved['payload']['openings']),('openings',{'notes':[]}))

    def test_the_game_report_runs_after_the_cards_and_never_on_apply_only(self):
        order=[]
        with patch.object(sync,'game_report',side_effect=lambda s, **_: order.append('report')), \
             patch.object(sync,'apply_analysis',side_effect=lambda *a: order.append('cards') or 0):
            self.outage_run(['--only','all'])
            self.outage_run(['--only','all','--apply-only'])
            self.outage_run(['--only','openings'])
        self.assertEqual(order,['cards','report','cards','cards'])

    def test_full_sync_split_stages_carry_the_skip(self):
        from derp_chess.explorer import ExplorerDown
        code,text,a=self.outage_run(['--only','all','--analyze-only'],ExplorerDown('down'))
        self.assertEqual((code,a.notes),(1,{}))
        self.assertIn('➡️ PARTIAL · analysis saved · the rest saved',text)
        self.assertIn('Next: .venv/bin/python sync.py --apply-only --only all',text)
        code,text,a=self.outage_run(['--only','all','--apply-only'])
        self.assertEqual(code,1)
        self.assertEqual([n['fields']['Key'] for n in a.notes.values()],['one#0'])
        self.assertIn('➡️ PARTIAL · Anki apply · the rest applied · openings skipped (ExplorerDown: down)',text)

    def test_openings_failure_still_stops_ctrl_c_and_openings_scope(self):
        from derp_chess.explorer import ExplorerDown
        code,text,a=self.outage_run(['--only','all'],KeyboardInterrupt())
        self.assertEqual((code,a.notes),(1,{}))
        self.assertIn('STOP       KeyboardInterrupt',text)
        self.assertFalse((self.folder/'analysis/plans/all.json').exists())
        code,text,a=self.outage_run(['--only','openings'],ExplorerDown('down'))
        self.assertEqual((code,a.notes),(1,{}))
        self.assertIn('STOP       ExplorerDown: down',text)
        self.assertNotIn('PARTIAL',text)

    def test_tablebase_outage_skips_endgames_and_the_rest_applies(self):
        from derp_chess.endgames import TablebaseDown
        def down(*a): raise TablebaseDown('lichess tablebase unreachable (TimeoutError)')
        code,text,a=self.outage_run(['--only','all','--analyze-only'],endgames=down)
        self.assertEqual(code,0)
        self.assertIn('ENDGAMES   skipped · lichess tablebase unreachable (TimeoutError) · the rest still applies',text)
        plan=json.loads((self.folder/'analysis/plans/all.json').read_text())['payload']
        self.assertEqual((sorted(plan),[n['fields']['Key'] for n in plan['puzzles']['notes']]),
                         (['created','openings','patterns','principles','puzzles','reached','routes','scope'],['one#0']))
        code,text,a=self.outage_run(['--only','all','--analyze-only'],principles=down)
        self.assertEqual(code,0)
        self.assertIn('PRINCIPLES skipped · lichess tablebase unreachable',text)
        self.assertIn('endgames',json.loads((self.folder/'analysis/plans/all.json').read_text())['payload'])
        code,text,a=self.outage_run(['--only','principles'],principles=down)
        self.assertEqual((code,a.notes),(1,{}))
        code,text,a=self.outage_run(['--only','endgames'],endgames=down)
        self.assertEqual((code,a.notes),(1,{}))
        self.assertIn('STOP       TablebaseDown',text)

    def test_full_sync_without_failure_is_ready_not_partial(self):
        code,text,a=self.outage_run(['--only','all','--analyze-only'])
        self.assertEqual(code,0)
        self.assertIn('➡️ READY · analysis saved',text)
        self.assertNotIn('skipped',text)

if __name__=='__main__':
    unittest.main()
