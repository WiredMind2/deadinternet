import pytest
from fastapi.testclient import TestClient

from deadinternet.api.app import create_app
from tests.helpers import open_store


def test_put_render_cap_is_stored_and_served_by_catalog(tmp_path):
    store = open_store(tmp_path)
    with TestClient(create_app(store)) as client:
        response = client.put("/settings/render_cap", json={"value": 3})
        assert response.status_code == 200
        assert response.json() == {"key": "render_cap", "value": 3}
        catalog = client.get("/catalog").json()
    assert store.get_setting("render_cap") == 3
    assert catalog["render_cap"] == 3


def test_put_zero_is_a_valid_cap(tmp_path):
    store = open_store(tmp_path)
    with TestClient(create_app(store)) as client:
        response = client.put("/settings/render_cap", json={"value": 0})
    assert response.status_code == 200
    assert store.get_setting("render_cap") == 0


def test_put_unknown_setting_key_is_404(tmp_path):
    # The route is an allowlist, never a generic key-value writer: a typo
    # must not mint a new setting.
    store = open_store(tmp_path)
    with TestClient(create_app(store)) as client:
        response = client.put("/settings/payout_floor", json={"value": 1})
    assert response.status_code == 404
    assert store.get_setting("payout_floor") is None


def test_put_negative_value_is_422(tmp_path):
    store = open_store(tmp_path)
    with TestClient(create_app(store)) as client:
        response = client.put("/settings/render_cap", json={"value": -1})
    assert response.status_code == 422
    assert store.get_setting("render_cap") is None


@pytest.mark.parametrize("value", ["five", 1.5, None, True])
def test_put_non_integer_value_is_422(tmp_path, value):
    store = open_store(tmp_path)
    with TestClient(create_app(store)) as client:
        response = client.put("/settings/render_cap", json={"value": value})
    assert response.status_code == 422
    assert store.get_setting("render_cap") is None
