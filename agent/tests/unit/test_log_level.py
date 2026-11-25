from config import Config, normalize_log_level


def test_log_level_in_any_case():
    assert Config(log_level="debug").log_level == "DEBUG"
    assert normalize_log_level(" Info ") == "INFO"
    assert normalize_log_level("warn") == "WARNING"
    assert normalize_log_level("loud") == "INFO"
    assert normalize_log_level(None) == "INFO"
