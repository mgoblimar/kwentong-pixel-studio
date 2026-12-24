"""Azure VM files: cloud-init matches its scripts, the scripts parse, and nothing opens the page publicly."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

AZURE = Path(__file__).parent.parent / "deploy" / "azure"


def load_build():
    import importlib.util
    spec = importlib.util.spec_from_file_location("azure_build", AZURE / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cloud_init_is_built_from_the_scripts():
    text = (AZURE / "cloud-init.yaml").read_text(encoding="utf-8")
    assert text == load_build().build(), "run: python deploy/azure/build.py"
    assert text.startswith("#cloud-config\n") and "KP_STUDIO_BRANCH=main" in text


def test_scripts_keep_the_page_on_the_tailnet():
    for script in ("firstboot.sh", "kp-setup.sh"):
        text = (AZURE / script).read_text(encoding="utf-8")
        assert not re.search(r"^\s*[^#\n]*tailscale funnel", text, re.M)    # funnel is public; only a comment may name it
    setup = (AZURE / "kp-setup.sh").read_text(encoding="utf-8")
    assert "ALLOWED_LOGIN=" in setup and "KP_WEB_HOST=" in setup and "tailscale serve --bg" in setup
    assert "umask 077" in setup                                              # the env file is readable by its owner only


@pytest.mark.skipif(not shutil.which("bash"), reason="needs bash")
def test_scripts_parse():
    for script in ("firstboot.sh", "kp-setup.sh"):
        assert subprocess.run(["bash", "-n", str(AZURE / script)]).returncode == 0
