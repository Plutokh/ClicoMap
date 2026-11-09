"""Set a consistent HiGHS thread policy for native Windows solves."""
from contextlib import nullcontext
import sys
from threading import RLock
import warnings


NATIVE_MILP_LOCK = RLock()
_WINDOWS = sys.platform == 'win32'


def run_milp(solver, *args, options, serialize=False, **kwargs):
    lock = NATIVE_MILP_LOCK if _WINDOWS or serialize else nullcontext()
    with lock:
        if not _WINDOWS:
            return solver(*args, options=options, **kwargs)
        # SciPy forwards this documented HiGHS option but warns because it
        # is outside SciPy's own list. Keep all other solver warnings visible.
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', message=r"Unrecognized options detected: \{'threads'\}\.",
                                    category=RuntimeWarning)
            return solver(*args, options=dict(options, threads=1), **kwargs)
