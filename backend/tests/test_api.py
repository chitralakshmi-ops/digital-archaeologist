from app import create_app


def make_client():
    app = create_app()
    app.config.update(TESTING=True)
    return app.test_client()


def test_health_endpoint():
    client = make_client()
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "ok"
    assert body["service"] == "digital-archaeologist-api"


def test_validate_endpoint_accepts_repo_url():
    client = make_client()
    res = client.post(
        "/api/investigations/validate",
        json={"url": "https://github.com/psf/requests"},
    )
    assert res.status_code == 200
    body = res.get_json()
    assert body["valid"] is True
    assert body["owner"] == "psf"
    assert body["repo"] == "requests"
    assert body["normalized_url"] == "https://github.com/psf/requests"


def test_validate_endpoint_rejects_bad_url():
    client = make_client()
    res = client.post("/api/investigations/validate", json={"url": "not-a-url"})
    assert res.status_code == 400
    body = res.get_json()
    assert body["error"]["code"] == "invalid_repo_url"


def test_validate_endpoint_rejects_non_json():
    client = make_client()
    res = client.post("/api/investigations/validate", data="oops")
    assert res.status_code == 400
    body = res.get_json()
    assert body["error"]["code"] == "invalid_json"
