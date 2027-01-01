"""Create snapshots of local Qdrant collections or upload/restore them to Railway Qdrant.

Usage:
  # Export all 4 collections locally into prod/backend/snapshots/
  python prod/backend/scripts/snapshot_qdrant.py export --url http://localhost:6333

  # Restore snapshots to Railway Qdrant (set RAILWAY_QDRANT_URL and optional QDRANT_API_KEY)
  python prod/backend/scripts/snapshot_qdrant.py restore --url https://your-qdrant.up.railway.app
"""

from __future__ import annotations

import argparse
import os
import urllib.request
from pathlib import Path

COLLECTIONS = ["k8s_v1_35", "k8s_v1_36", "k8s_v1_37", "k8s_v1_38"]
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "snapshots"


def _headers() -> dict[str, str]:
    key = os.environ.get("QDRANT_API_KEY", "").strip()
    return {"api-key": key} if key else {}


def export_snapshots(url: str, out_dir: Path) -> None:
    import json

    out_dir.mkdir(parents=True, exist_ok=True)
    base = url.rstrip("/")
    for col in COLLECTIONS:
        req = urllib.request.Request(f"{base}/collections/{col}/snapshots", method="POST", headers=_headers())
        with urllib.request.urlopen(req, timeout=120) as resp:
            name = json.loads(resp.read().decode())["result"]["name"]
        dl_req = urllib.request.Request(f"{base}/collections/{col}/snapshots/{name}", headers=_headers())
        dest = out_dir / f"{col}.snapshot"
        with urllib.request.urlopen(dl_req, timeout=300) as resp, dest.open("wb") as f:
            while chunk := resp.read(1024 * 1024):
                f.write(chunk)
        print(f"Exported {col} -> {dest} ({dest.stat().st_size / (1024 * 1024):.1f} MB)")


def restore_snapshots(url: str, in_dir: Path) -> None:
    import subprocess

    base = url.rstrip("/")
    key = os.environ.get("QDRANT_API_KEY", "").strip()
    for col in COLLECTIONS:
        snap = in_dir / f"{col}.snapshot"
        if not snap.is_file():
            raise FileNotFoundError(f"Missing snapshot: {snap}")
        cmd = [
            "curl", "-sf", "-X", "POST",
            f"{base}/collections/{col}/snapshots/upload?priority=snapshot",
            "-F", f"snapshot=@{snap}",
        ]
        if key:
            cmd.extend(["-H", f"api-key: {key}"])
        subprocess.run(cmd, check=True)
        print(f"Restored {col} <- {snap}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["export", "restore"])
    p.add_argument("--url", required=True)
    p.add_argument("--dir", default=str(DEFAULT_DIR))
    args = p.parse_args()
    if args.action == "export":
        export_snapshots(args.url, Path(args.dir))
    else:
        restore_snapshots(args.url, Path(args.dir))


if __name__ == "__main__":
    main()
