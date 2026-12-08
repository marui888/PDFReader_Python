"""Opt-in-by-call diagnostic scopes for Save Incremental; no workflow changes."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter
from uuid import uuid4


_trace = ContextVar("incremental_save_performance", default=None)


@contextmanager
def save_stage(name, **details):
    trace = _trace.get()
    if trace is None:
        yield
        return
    started = perf_counter()
    trace["sequence"] += 1
    sequence, depth = trace["sequence"], trace["depth"]
    trace["depth"] += 1
    status = "ok"
    try:
        yield
    except BaseException:
        status = "error"
        raise
    finally:
        elapsed = (perf_counter() - started) * 1000
        trace["depth"] -= 1
        fields = " ".join(f"{key}={value!r}" for key, value in details.items())
        try:
            trace["lines"].append(
                f"Save perf [{trace['id']}] seq={sequence} depth={depth} stage={name} "
                f"elapsed_ms={elapsed:.1f} status={status} {fields}".rstrip()
            )
        except Exception:
            # Diagnostics must never prevent saving or mask an original error.
            pass


def timed_save_method(name):
    def decorate(method):
        @wraps(method)
        def wrapped(*args, **kwargs):
            with save_stage(name):
                return method(*args, **kwargs)
        return wrapped
    return decorate


def trace_incremental_save(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        trace = dict(id=uuid4().hex[:8], sequence=0, depth=0, lines=[])
        token = _trace.set(trace)
        try:
            with save_stage("total", file=str(self.window.pdf_path)):
                result = method(self, *args, **kwargs)
                with save_stage("result", success=result):
                    pass
                return result
        finally:
            _trace.reset(token)
            try:
                self.window.log_debug(
                    "Save timing report (nested stages; do not sum parent and child durations; "
                    "total includes user dialogs, excludes this final report flush):\n"
                    + "\n".join(trace["lines"])
                )
            except Exception:
                pass
    return wrapped
