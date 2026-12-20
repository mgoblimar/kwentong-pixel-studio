from kpstudio import __version__
from kpstudio.cli import main


def test_main_without_args_returns_zero():
    assert main([]) == 0


def test_version_is_set():
    assert __version__
