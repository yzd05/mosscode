from settings.access import Config


def test_three_levels():
    assert Config({"Db": {" Pool ": {"Max-Size": 9}}}).get("db.pool.max_size") == 9


def test_defaults_survive_partial_override():
    config = Config({"http": {"MAX-RETRIES": 1}})
    assert config.get("http.timeout") == 10
    assert config.get("http.max_retries") == 1


def test_list_values_untouched():
    assert Config({"Hosts": {"Names": ["A-1", "B-2"]}}).get("hosts.names") == ["A-1", "B-2"]
