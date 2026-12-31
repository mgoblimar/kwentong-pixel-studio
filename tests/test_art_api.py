"""The art endpoint with a fake GPU, and the upload script's file list. Never calls Modal."""

import base64
import importlib.util
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from kpstudio import art, art_api


def png(size: int = 512) -> bytes:
    """A red square on white, like a raw sprite."""
    img = Image.new("RGB", (size, size), (255, 255, 255))
    img.paste((228, 59, 68), (size // 4, size // 4, size * 3 // 4, size * 3 // 4))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def opened(text: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(text)))


@pytest.fixture
def refs(tmp_path):
    for name in ("sprite/hero", "sprite/ghost", "scene/room"):
        path = tmp_path / f"{name}.png"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(name.encode())     # the fake GPU never opens it, so the bytes can name the file
    (tmp_path / "palette.hex").write_text("e43b44\nffffff\n")
    return tmp_path


class FakeGpu:
    def __init__(self):
        self.calls = []

    def __call__(self, prompt, seeds, refs):
        self.calls.append((prompt, seeds, refs))
        return [png() for _ in seeds]


def test_refs_lists_names_by_kind(refs):
    client = TestClient(art_api.create_api(refs, FakeGpu()))
    assert client.get("/refs").json() == {"sprite": ["ghost", "hero"], "scene": ["room"]}


def test_generate_returns_raw_images_previews_seeds_and_prompt(refs):
    pytest.importorskip("proper_pixel_art")
    gpu = FakeGpu()
    client = TestClient(art_api.create_api(refs, gpu))
    got = client.post("/generate", json={"prompt": " a  red box. ", "refs": ["hero", "ghost"], "count": 3, "seed": 7}).json()
    prompt, seeds, sent = gpu.calls[0]
    assert sent == [b"sprite/hero", b"sprite/ghost"]        # in the order asked for
    assert seeds == got["seeds"] == [i["seed"] for i in got["images"]] == [7, 8, 9]
    assert prompt == got["prompt"] and "the two reference images" in prompt and "Draw a red box. Centered" in prompt
    image = got["images"][0]
    assert base64.b64decode(image["raw_png"]) == png()
    preview = opened(image["preview_png"])
    assert preview.size == (image["width"] * 8, image["height"] * 8) and 40 <= image["width"] <= 56
    assert preview.convert("RGBA").getpixel((preview.width // 2, preview.height // 2)) == (228, 59, 68, 255)

    scene = client.post("/generate", json={"prompt": "a room", "refs": ["room"], "mode": "scene"}).json()
    assert "game background" in scene["prompt"] and len(scene["images"]) == 2     # count defaults to 2
    assert scene["images"][0]["width"] > 200


@pytest.mark.parametrize(("change", "status"), [
    ({"count": 5}, 422), ({"count": 0}, 422), ({"prompt": "  "}, 422), ({"refs": []}, 422), ({"refs": ["hero"] * 5}, 422),
    ({"mode": "video"}, 422), ({"seed": -1}, 422), ({"model": "sdxl"}, 422), ({"refs": ["nobody"]}, 400), ({"refs": ["../palette"]}, 400),
])
def test_bad_requests_never_reach_the_gpu(refs, change, status):
    gpu = FakeGpu()
    client = TestClient(art_api.create_api(refs, gpu))
    assert client.post("/generate", json={"prompt": "a box", "refs": ["hero"], **change}).status_code == status
    assert gpu.calls == []


def test_failures_are_told_and_paid_images_are_kept(refs, monkeypatch):
    def broken(prompt, seeds, refs):
        raise RuntimeError("secret detail")

    body = {"prompt": "a box", "refs": ["hero"]}
    failed = TestClient(art_api.create_api(refs, broken)).post("/generate", json=body)
    assert failed.status_code == 502 and "RuntimeError" in failed.text and "secret detail" not in failed.text

    monkeypatch.setattr(art, "proper_pixelize", broken)
    image = TestClient(art_api.create_api(refs, FakeGpu())).post("/generate", json=body).json()["images"][0]
    assert image["preview_png"] is None and base64.b64decode(image["raw_png"]) == png()


def test_the_modal_app_needs_a_token_and_reuses_the_studio_gpu_class():
    pytest.importorskip("modal")
    from kpstudio import art_api_modal, art_modal

    state = art_api_modal.app._local_state
    assert art_api_modal.app.name == "kp-art-api" and art_modal.app.name == "kpstudio-art"
    assert state.classes["PixelArt"] is art_modal.app._local_state.classes["PixelArt"]
    source = Path(art_api_modal.__file__).read_text(encoding="utf-8")
    assert "@modal.asgi_app(requires_proxy_auth=True)" in source


def test_upload_script_prepares_references_like_a_batch(project):
    spec = importlib.util.spec_from_file_location("art_refs", Path(__file__).parents[1] / "scripts" / "art_refs.py")
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    files = script.collect(project, ["box"], ["assets/strip.png"])
    assert set(files) == {"/palette.hex", "/sprite/box.png", "/scene/strip.png"}
    assert files["/sprite/box.png"] == art.load_refs(project, ["box"])[0]
    assert files["/palette.hex"].decode().split() == art.ENDESGA32
