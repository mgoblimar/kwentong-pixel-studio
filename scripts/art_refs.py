"""Put style references for the art endpoint (kpstudio.art_api) into its Modal Volume.

.venv/Scripts/python scripts/art_refs.py --project ../kwentong-pixel --sprite tikbalang_idle_0 --scene assets/backgrounds/sala_room.png [--upload]

Takes sprite names or image paths in the content project, and prepares them as art-batch does (enlarged on white).
Without --upload it only lists what would go. It never replaces a file: remove the old one first with `modal volume rm`.
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

from kpstudio import art
from kpstudio.art_api import PALETTE_FILE
from kpstudio.config import find_project, load_project


def collect(project, sprite: list[str], scene: list[str]) -> dict[str, bytes]:
    """Path in the volume -> file content; the [art] palette always goes along."""
    files = {f"/{PALETTE_FILE}": "\n".join(bytes(c).hex() for c in art.load_palette(project)).encode()}
    for mode, refs in (("sprite", sprite), ("scene", scene)):
        for ref, png in zip(refs, art.load_refs(project, refs), strict=True):
            files[f"/{mode}/{Path(ref).stem if '/' in ref else ref}.png"] = png
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload style references for the art endpoint")
    parser.add_argument("--project", type=Path, help="the content project, when not run from inside it")
    parser.add_argument("--sprite", nargs="*", default=[])
    parser.add_argument("--scene", nargs="*", default=[])
    parser.add_argument("--no-palette", action="store_true", help="when the palette is already there")
    parser.add_argument("--upload", action="store_true")
    args = parser.parse_args()
    files = collect(load_project(args.project) if args.project else find_project(), args.sprite, args.scene)
    if args.no_palette:
        del files[f"/{PALETTE_FILE}"]
    for name, data in files.items():
        print(f"{name}  {len(data)} bytes")
    if not args.upload:
        print("nothing uploaded; add --upload")
        return 0

    import modal

    from kpstudio.art_api_modal import REFS_VOLUME

    with modal.Volume.from_name(REFS_VOLUME, create_if_missing=True).batch_upload() as batch:
        for name, data in files.items():
            batch.put_file(io.BytesIO(data), name)
    print(f"uploaded {len(files)} file(s) to {REFS_VOLUME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
