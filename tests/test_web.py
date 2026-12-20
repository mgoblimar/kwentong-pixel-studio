"""Web page smoke test: list, short page, an action, media limits, local-only guard."""

from fastapi.testclient import TestClient

from kpstudio.web.app import create_app

from test_phase3 import NOTE, add_note

LOCAL = "http://127.0.0.1:8765"


def test_web_pages_actions_and_guards(project, make_short):
    make_short()
    add_note(project.root, NOTE.replace("Demo", "demo").replace("02 Lost", "01 Test"), "01 Test.md")
    client = TestClient(create_app(project.root), base_url=LOCAL)

    page = client.get("/")
    assert page.status_code == 200 and "/short/demo/01-test" in page.text

    page = client.get("/short/demo/01-test")
    assert page.status_code == 200 and "He struts through a mall." in page.text and 'data-action="make"' in page.text

    result = client.post("/action/demo/01-test/validate").json()
    assert result["ok"] and "01-test: valid" in result["text"]
    assert not client.post("/action/demo/01-test/status", data={"status": "nope"}).json()["ok"]

    assert client.get("/media/demo/01-test/contact").status_code == 404          # not rendered yet
    assert client.get("/media/demo/01-test/..%2F..%2Fkpstudio.toml").status_code == 404
    assert client.get("/short/demo/99-missing").status_code == 404

    assert client.post("/action/demo/01-test/validate", headers={"Origin": "https://evil.example"}).status_code == 403
    assert TestClient(create_app(project.root), base_url="http://evil.example").get("/").status_code == 403
