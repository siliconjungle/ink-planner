"""Read-through object bodies for a private benchmark publication.

Only benchmark child processes enable this adapter. Snapshot membership and
canonical hashes still check normally; all checker processes replay proof bytes.
Private SQLite indexes and publications never write to the source store.
"""
import os
import subprocess
from pathlib import Path

if os.environ.get('INK_BENCH_BASE_STORE') and os.environ.get('INK_BENCH_PRIVATE_STORE'):
    from ink_knowledge.store import Store
    _private = Path(os.environ['INK_BENCH_PRIVATE_STORE']).resolve()
    _base = Store(os.environ['INK_BENCH_BASE_STORE'], os.environ['INK_BENCH_BASE_SNAPSHOT'])
    _read_object = Store._read_object

    def _read_through(self, ident):
        if self.root == _private and not (self.data/'objects'/(ident+'.json')).is_file():
            # Base membership is checked too. A local forged identity cannot
            # select arbitrary filesystem content or borrow a previous verdict.
            return _base.object(ident)
        return _read_object(self, ident)

    Store._read_object = _read_through
    import ink_knowledge.store as _storage
    _read = _storage.read
    def _observation_read(path):
        path=Path(path)
        if not path.exists() and path.parent==_private/'store'/'observations':
            return _read(_base.data/'observations'/path.name)
        return _read(path)
    _storage.read=_observation_read

    # The planner hashes and records the actual compiler. Only execution is
    # redirected through the meter, preserving comparable existing evidence.
    _popen=subprocess.Popen
    _real=os.environ.get('INK_BENCH_COMPILER')
    _meter=os.environ.get('INK_BENCH_METER')
    if _real and _meter:
        class _MeteredPopen(_popen):
            def __init__(self,args,*positional,**keywords):
                if isinstance(args,(list,tuple)) and args and os.fspath(args[0])==_real:
                    args=[_meter,*args[1:]]
                super().__init__(args,*positional,**keywords)
        subprocess.Popen=_MeteredPopen
