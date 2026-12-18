from config import Config, removed_settings_in_use


def test_pickle_flag_is_gone_and_warned_about_when_set():
    assert not hasattr(Config(), "enable_pickle_serialization")

    warnings = removed_settings_in_use({"ENABLE_PICKLE_SERIALIZATION": "true"})

    assert len(warnings) == 1
    assert "ENABLE_PICKLE_SERIALIZATION" in warnings[0]
    assert removed_settings_in_use({}) == []
