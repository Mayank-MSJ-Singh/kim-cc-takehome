"""Automatic append-only JSON run logger (`eval/runs.json`).

Records EVERY run — success OR error — with:
  - sequential `run_number`, `run_id`, timestamps, duration_s
  - `script`, `command`, `status` ("ok" | "error"), `summary`
  - `config` (params/env), `stdout`, `stderr`
  - `error` ({type, message, traceback} on failure, else None)
  - `raw_data` (full structured output dict/list)

Writes atomically (tmp file + os.replace) so a crash never corrupts prior runs.
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOG_PATH = ROOT / "eval" / "runs.json"


class _Tee(io.TextIOBase):
    def __init__(self, real_stream: Any, buf: io.StringIO) -> None:
        self._real = real_stream
        self._buf = buf

    def write(self, s: str) -> int:
        self._buf.write(s)
        return self._real.write(s)

    def flush(self) -> None:
        self._real.flush()


def _load_runs(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    raise ValueError(f"Expected JSON array in {path}, got {type(data).__name__}")


def append_run(record: dict[str, Any], path: Path = DEFAULT_LOG_PATH) -> dict[str, Any]:
    """Atomically append one run record to `eval/runs.json`, assigning `run_number`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = _load_runs(path)
    next_num = (max((int(r.get("run_number", 0)) for r in runs), default=0)) + 1
    entry = {"run_number": next_num, **record}
    runs.append(entry)

    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(runs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return entry


class RunHandle:
    """Mutable handle passed into `with record_run(...) as run:` to attach summary/raw_data."""

    def __init__(self, config: dict[str, Any] | None = None, summary: str = "") -> None:
        self.config: dict[str, Any] = dict(config or {})
        self.summary: str = summary
        self.raw_data: Any = None


@contextmanager
def record_run(
    script: str,
    config: dict[str, Any] | None = None,
    summary: str = "",
    path: Path = DEFAULT_LOG_PATH,
    capture_stdio: bool = True,
) -> Iterator[RunHandle]:
    """Context manager that ALWAYS records the run (ok or error) into `eval/runs.json`."""
    handle = RunHandle(config=config, summary=summary)
    t_start = time.perf_counter()
    ts_start = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_id = f"{Path(script).stem}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    status = "ok"
    err_info: dict[str, str] | None = None

    if capture_stdio:
        sys.stdout = _Tee(old_out, out_buf)  # type: ignore[assignment]
        sys.stderr = _Tee(old_err, err_buf)  # type: ignore[assignment]

    try:
        yield handle
    except BaseException as exc:
        status = "error"
        err_info = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(),
        }
        raise
    finally:
        if capture_stdio:
            sys.stdout = old_out
            sys.stderr = old_err
        ts_end = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        duration_s = round(time.perf_counter() - t_start, 3)
        append_run(
            {
                "run_id": run_id,
                "script": script,
                "command": " ".join(sys.argv),
                "timestamp_start_utc": ts_start,
                "timestamp_end_utc": ts_end,
                "duration_s": duration_s,
                "status": status,
                "summary": handle.summary,
                "config": handle.config,
                "error": err_info,
                "stdout": out_buf.getvalue() if capture_stdio else "",
                "stderr": err_buf.getvalue() if capture_stdio else "",
                "raw_data": handle.raw_data,
            },
            path=path,
        )
