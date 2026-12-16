from api.auth_routes import _build_oauth_callback_html


def test_callback_script_escapes_provider_values():
    attack = '</script><script>alert("injected")</script>'
    html = _build_oauth_callback_html(
        {"error": attack}, "/ui/login", ["https://example.test"], attack
    )
    # The JSON data block and the fixed script; the attack closes neither.
    assert html.count("</script>") == 2
    assert attack not in html
    assert "\\u003c/script\\u003e" in html


def test_callback_does_not_render_tokens_without_a_receiver():
    html = _build_oauth_callback_html({"tokens": {"access_token": "secret"}}, "", [])
    assert "pre.textContent = JSON.stringify(payload" not in html
    assert "You may close this window" in html
