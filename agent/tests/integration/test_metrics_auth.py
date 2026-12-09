"""/metrics can require a bearer token (METRICS_AUTH_TOKEN)."""


def test_metrics_unchanged_without_a_token(make_client):
    assert make_client().get("/metrics").status_code == 200


def test_metrics_token_is_required_when_set(make_client):
    client = make_client(metrics_auth_token="scrape-me")

    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/metrics", headers={"Authorization": "Bearer scrape-me"}).status_code == 200
