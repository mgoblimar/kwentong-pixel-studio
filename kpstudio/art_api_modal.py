"""Deploys kpstudio.art_api on Modal: .venv/Scripts/modal deploy -m kpstudio.art_api_modal

Unlike the studio's own runs this app stays deployed, but nothing runs until a request comes. The web half is a CPU
container; the GPU half is the studio's own PixelArt class, unchanged (L4, stops after 60 idle seconds). Modal turns
away any request without a proxy auth token (headers Modal-Key and Modal-Secret), which the owner makes in the dashboard.
No `from __future__ import annotations`: Modal reads the parameter types at runtime.
"""

# pyright: reportMissingImports=false
from pathlib import Path

import modal

from kpstudio import art_modal
from kpstudio.art_api import MODEL

REFS = "/refs"
REFS_VOLUME = "kp-art-refs"

image = modal.Image.debian_slim(python_version="3.12").pip_install(
    "fastapi>=0.110", "numpy>=1.26", "pillow>=10", "proper-pixel-art>=2.0,<3")
app = modal.App("kp-art-api").include(art_modal.app)


# One web container, because the lock in art_api that keeps it to one GPU container is per process.
@app.function(image=image, volumes={REFS: modal.Volume.from_name(REFS_VOLUME)}, timeout=15 * 60,
              scaledown_window=60, max_containers=1)
@modal.concurrent(max_inputs=20)
@modal.asgi_app(requires_proxy_auth=True)
def web():
    from kpstudio.art_api import create_api

    def generate(prompt, seeds, refs):
        return art_modal.PixelArt(model=MODEL).generate.remote(prompt, seeds, refs=refs)

    return create_api(Path(REFS), generate)
