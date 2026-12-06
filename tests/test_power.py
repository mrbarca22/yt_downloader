import power


def test_windows_and_wsl_use_windows_commands():
    for kwargs in ({"platform": "win32"}, {"platform": "linux", "wsl": True}):
        assert power.command_for(power.SHUTDOWN, **kwargs) == ["shutdown.exe", "/s", "/t", "0"]
        assert power.command_for(power.HIBERNATE, **kwargs) == ["shutdown.exe", "/h"]
        assert power.command_for(power.SLEEP, **kwargs)[0] == "rundll32.exe"


def test_plain_linux_uses_systemctl():
    assert power.command_for(power.SHUTDOWN, platform="linux", wsl=False) == ["systemctl", "poweroff"]
    assert power.command_for(power.SLEEP, platform="linux", wsl=False) == ["systemctl", "suspend"]


def test_macos_has_no_hibernate():
    assert power.command_for(power.HIBERNATE, platform="darwin") is None
    assert power.available_actions(platform="darwin") == [power.NONE, power.SLEEP, power.SHUTDOWN]
    assert power.available_actions(platform="win32") == [power.NONE, power.SLEEP, power.HIBERNATE, power.SHUTDOWN]


def test_run_reports_failures(monkeypatch):
    class Proc:
        returncode, stdout, stderr = 1, "", "denied"

    monkeypatch.setattr(power, "command_for", lambda action, *a, **k: ["x"])
    monkeypatch.setattr(power.subprocess, "run", lambda *a, **k: Proc())
    assert power.run(power.SHUTDOWN) == (False, "denied")

    def boom(*a, **k):
        raise FileNotFoundError("no such tool")

    monkeypatch.setattr(power.subprocess, "run", boom)
    ok, msg = power.run(power.SLEEP)
    assert not ok and "no such tool" in msg
    monkeypatch.setattr(power, "command_for", lambda *a, **k: None)
    assert power.run(power.HIBERNATE)[0] is False
