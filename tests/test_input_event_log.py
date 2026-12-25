import json

import src.core.input_event_log as iel


def _reset(monkeypatch, path):
    monkeypatch.setattr(iel, "_path", None)
    monkeypatch.setattr(iel, "_disabled", False)
    monkeypatch.setenv("ATS_INPUT_LOG", str(path))
    monkeypatch.delenv("ATS_INPUT_LOG_TEXT", raising=False)


def test_logs_input_commands_as_jsonl(tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    _reset(monkeypatch, log)
    iel.log_input_command("SER1", "input tap 10 20", 1080, 2280)
    iel.log_input_command("SER1", "input swipe 1 2 3 4 300", 1080, 2280)
    iel.log_input_command("SER1", "wm size", 1080, 2280)  # not an input command
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines()]
    assert [r["cmd"] for r in rows] == ["input tap 10 20", "input swipe 1 2 3 4 300"]
    assert rows[0]["serial"] == "SER1" and rows[0]["w"] == 1080 and rows[0]["h"] == 2280
    assert rows[0]["t"] > 0


def test_text_is_redacted_by_default(tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    _reset(monkeypatch, log)
    iel.log_input_command("SER1", "input text 'secret'")
    assert json.loads(log.read_text(encoding="utf-8"))["cmd"] == "input text <redacted>"


def test_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setattr(iel, "_path", None)
    monkeypatch.setattr(iel, "_disabled", False)
    monkeypatch.setenv("ATS_INPUT_LOG", "off")
    iel.log_input_command("SER1", "input tap 1 1")
    assert iel._resolve() is None


def test_worker_logs_on_send(tmp_path, monkeypatch):
    import src.core.input_dispatcher as disp
    calls = []
    monkeypatch.setattr(disp, "log_input_command", lambda *a: calls.append(a))

    class FakeStdin:
        def write(self, s):
            pass

        def flush(self):
            pass

    class FakeProc:
        stdin = FakeStdin()

        def poll(self):
            return None

    w = disp.DeviceShellWorker("adb", "SER1", 1080, 2280, mock_mode=True)
    w.mock_mode = False
    w.proc = FakeProc()
    w.send_command("input tap 5 6")
    w.queue.join()
    w.running = False
    assert calls == [("SER1", "input tap 5 6", 1080, 2280)]


def test_off_unless_asked_for(tmp_path, monkeypatch):
    monkeypatch.delenv("ATS_INPUT_LOG", raising=False)
    monkeypatch.setattr(iel, "default_log_path", lambda: tmp_path / "input_events.jsonl")
    for exists in (False, True):
        monkeypatch.setattr(iel, "_path", None)
        monkeypatch.setattr(iel, "_disabled", False)
        if exists:
            (tmp_path / "input_events.jsonl").touch()
        assert (iel._resolve() is not None) == exists
