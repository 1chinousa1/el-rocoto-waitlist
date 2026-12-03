"""Server side of the host dashboard. Its behavior is covered by the API tests;
these check the page shell, its assets, and the location toggle wiring."""

import pytest


def test_host_page_renders(client):
    resp = client.get("/host")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    html = resp.text
    for marker in (
        'id="add-form"',
        'id="queue"',
        'id="offline-banner"',
        'id="confirm-dialog"',
        'src="/static/host.js"',
        'href="/static/host.css"',
        'data-refresh-seconds="10"',
    ):
        assert marker in html, marker


def test_host_page_has_both_location_toggles(client):
    html = client.get("/host").text
    assert 'data-location="cerritos"' in html and ">\n          Cerritos" in html
    assert 'data-location="gardena"' in html and ">\n          Gardena" in html


def test_host_page_without_location_lets_tablet_choose(client):
    assert 'data-initial-location=""' in client.get("/host").text


@pytest.mark.parametrize("loc", ["cerritos", "gardena"])
def test_host_page_preselects_location(client, loc):
    assert f'data-initial-location="{loc}"' in client.get(f"/host?location={loc}").text


def test_host_page_rejects_unknown_location(client):
    assert client.get("/host?location=lima").status_code == 422


@pytest.mark.parametrize(
    "path,ctype", [("/static/host.js", "javascript"), ("/static/host.css", "text/css")]
)
def test_static_assets_served(client, path, ctype):
    resp = client.get(path)
    assert resp.status_code == 200
    assert ctype in resp.headers["content-type"]


def test_host_js_builds_rows_without_innerhtml(client):
    # Guest names are user input; the dashboard must only ever set textContent.
    js = client.get("/static/host.js").text
    assert "innerHTML" not in js
    assert "/api/waitlist" in js


def test_host_page_has_offline_call_list_hooks(client):
    html = client.get("/host").text
    assert 'id="offline-text"' in html
    assert html.count('<a class="phone"></a>') == 2  # waitlist and reservation rows


def test_service_worker_served_from_root(client):
    resp = client.get("/host-sw.js")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/javascript")
    assert resp.headers["cache-control"] == "no-cache"
    assert '"/host"' in resp.text and "caches.open" in resp.text


def test_host_js_saves_snapshot_and_registers_worker(client):
    js = client.get("/static/host.js").text
    assert "elrocoto.host.snapshot" in js
    assert 'register("/host-sw.js"' in js


def test_host_page_has_reservation_form_with_two_choices(client):
    html = client.get("/host").text
    assert 'id="res-form"' in html
    assert 'data-send-text="true"' in html and "Add &amp; text guest" in html
    assert 'data-send-text="false"' in html and "Add, no text" in html
