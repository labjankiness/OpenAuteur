from fastapi.testclient import TestClient

from api import ollama_install


def test_install_plan_per_os(monkeypatch):
    monkeypatch.setattr(ollama_install, "_brew", lambda: "/opt/homebrew/bin/brew")
    mac = ollama_install.install_plan("Darwin")
    assert [s["argv"] for s in mac["steps"]] == [["/opt/homebrew/bin/brew", "install", "ollama"],
                                                 ["/opt/homebrew/bin/brew", "services", "start", "ollama"]]
    monkeypatch.setattr(ollama_install.shutil, "which", lambda n: "C:/winget.exe" if n == "winget" else None)
    win = ollama_install.install_plan("Windows")
    assert win["steps"][0]["argv"][:4] == ["C:/winget.exe", "install", "--id", "Ollama.Ollama"]
    linux = ollama_install.install_plan("Linux")
    assert linux["steps"] is None and "ollama.com/install.sh" in linux["command"]
    monkeypatch.setattr(ollama_install, "_brew", lambda: None)
    assert ollama_install.install_plan("Darwin")["steps"] is None
    monkeypatch.setattr(ollama_install.shutil, "which", lambda n: None)
    assert ollama_install.install_plan("Windows")["steps"] is None


def test_wait_until_ready_polls_then_gives_up():
    answers = iter([False, False, True])
    assert ollama_install.wait_until_ready("http://x", timeout=10, check=lambda u: next(answers), sleep=lambda s: None)
    assert not ollama_install.wait_until_ready("http://x", timeout=4, check=lambda u: False, sleep=lambda s: None)


def test_install_needs_confirm_and_runs_steps_then_verifies(monkeypatch):
    from main import app

    client = TestClient(app)
    assert client.post("/api/setup/ollama/install", json={}).status_code == 400

    ran = []

    class FakeProc:
        def __init__(self, argv):
            ran.append(argv)
            self.stdout = iter(["==> done\n"])

        def wait(self):
            return 0

    import api.packages_install as pi
    monkeypatch.setattr(pi, "_popen", lambda argv, **k: FakeProc(argv))
    monkeypatch.setattr(ollama_install, "install_plan", lambda: {"steps": [{"label": "Install Ollama", "argv": ["brew", "install", "ollama"]},
                                                                         {"label": "Start Ollama", "argv": ["brew", "services", "start", "ollama"]}],
                                                                "command": "", "note": ""})
    monkeypatch.setattr(ollama_install, "_url", lambda: "http://127.0.0.1:11434")
    monkeypatch.setattr(ollama_install, "wait_until_ready", lambda url: True)
    monkeypatch.setattr(ollama_install, "ollama_answers", lambda url: True)
    assert client.post("/api/setup/ollama/install", json={"confirm": True}).status_code == 200
    ollama_install.job.thread.join(5)
    snap = client.get("/api/setup/ollama/install").json()
    assert snap["status"] == "done" and ran == [["brew", "install", "ollama"], ["brew", "services", "start", "ollama"]]
    assert any("Verified" in line["text"] for line in snap["lines"])
