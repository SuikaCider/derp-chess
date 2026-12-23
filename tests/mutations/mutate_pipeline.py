"""Plant defects on temporary copies to prove checkpoint/replay/ordering guards."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MUTANTS = [
    ('repeat reviewed games', 'derp_chess/pipeline.py', 'if saved is None:', 'if True:'),
    ('forget checkpoints', 'derp_chess/pipeline.py', 'write_result(path, fingerprint, saved)', 'pass'),
    ('ignore changed game', 'derp_chess/pipeline.py', "if value['payload'].get('source') == source:", 'if True:'),
    ('ignore changed rules', 'derp_chess/pipeline.py', "if value['recipe'] != fingerprint:", 'if False:'),
    ('drop old candidates', 'derp_chess/pipeline.py', "notes.extend(saved['notes'])", 'pass'),
    ('trust altered plan', 'derp_chess/pipeline.py', "value['checksum'] != digest(value['payload'])", 'False'),
    ('ignore plan settings', 'derp_chess/pipeline.py', "if fingerprint is not None and value['recipe'] != fingerprint:", 'if False:'),
    ('review unfinished games', 'derp_chess/pipeline.py', "if game.get('status') in ('created', 'started'):", 'if False:'),
    ('keep duplicate positions', 'sync.py', 'if len(set(want)) != len(want):', 'if False:'),
    ('opening cards added unlocked', 'sync.py', 'dry_run, r, open_keys=open_cards)', 'dry_run, r)'),
    ('name cards added unlocked', 'sync.py', "label='TERMS', open_keys=term_open)", "label='TERMS')"),
    ('a text module left out of the recipe', 'derp_chess/pipeline.py', "'purpose', 'puzzles')", "'purpose')"),
]

def run(mutant=None):
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for name in ('derp_chess','card','tests'):
            shutil.copytree(ROOT/name,root/name,ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copy(ROOT/'sync.py',root/'sync.py')
        if mutant:
            label,name,old,new=mutant
            p=root/name;s=p.read_text();assert s.count(old)==1,(label,old)
            p.write_text(s.replace(old,new))
        return subprocess.run([sys.executable,str(root/'tests/test_pipeline.py')],capture_output=True,text=True)

if __name__=='__main__':
    control=run();assert control.returncode==0,control.stderr
    failed=[]
    for mutant in MUTANTS:
        result=run(mutant)
        caught=result.returncode==1 and 'FAIL:' in result.stderr
        print(f'{"PASS" if caught else "FAIL"} {mutant[0]}')
        if not caught:
            failed.append(mutant[0]);print(result.stderr)
    print(f'➡️ {len(MUTANTS)-len(failed)}/{len(MUTANTS)} planted defects caught; control passed')
    sys.exit(bool(failed))
