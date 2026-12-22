from settings.access import Config


def test_nested_override_wins():
    assert Config({"HTTP": {"Max-Retries": 5}}).get("http.max_retries") == 5


def test_nested_key_is_reachable():
    assert Config({"log": {"File-Path": "/var/log/app.log"}}).get("log.file_path") == "/var/log/app.log"
