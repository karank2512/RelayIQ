"""The stdlib fake HubSpot contacts server used by the HubSpot end-to-end harness tests."""

import httpx
import pytest

from tests.fakes.hubspot_server import FakeHubSpot

TOKEN = "fake-token-for-local-server-0123456789"


@pytest.fixture()
def fake():
    with FakeHubSpot(expected_token=TOKEN) as server:
        yield server


def _client(fake: FakeHubSpot, token: str | None = TOKEN) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=fake.base_url, headers=headers, timeout=5.0)


# --- the fake server ---

class TestFakeHubSpot:
    def test_create_read_search_update_delete(self, fake):
        c = _client(fake)
        r = c.post("/crm/v3/objects/contacts", json={"properties": {
            "email": "a@example.com", "firstname": "Ada", "jobtitle": "CRO"}})
        assert r.status_code == 201
        cid = r.json()["id"]
        # Only default properties unless the read names more, like HubSpot.
        assert "jobtitle" not in c.get(f"/crm/v3/objects/contacts/{cid}").json()["properties"]
        got = c.get(f"/crm/v3/objects/contacts/{cid}", params={"properties": "jobtitle"}).json()
        assert got["properties"]["jobtitle"] == "CRO"
        found = c.post("/crm/v3/objects/contacts/search", json={
            "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ",
                                           "value": "A@example.com"}]}]}).json()
        assert found["total"] == 1 and found["results"][0]["id"] == cid
        assert c.patch(f"/crm/v3/objects/contacts/{cid}",
                       json={"properties": {"jobtitle": "CEO"}}).status_code == 200
        assert c.delete(f"/crm/v3/objects/contacts/{cid}").status_code == 204
        assert c.get(f"/crm/v3/objects/contacts/{cid}").status_code == 404
        assert fake.live_contacts() == []

    def test_auth_required_and_token_checked(self, fake):
        for token in (None, "wrong"):
            resp = _client(fake, token=token).post("/crm/v3/objects/contacts/search", json={})
            assert resp.status_code == 401

    def test_validation_and_conflict(self, fake):
        c = _client(fake)
        bad = c.post("/crm/v3/objects/contacts", json={"properties": {"email": "not an email@example.com"}})
        assert bad.status_code == 400 and "INVALID_EMAIL" in bad.text
        custom = c.post("/crm/v3/objects/contacts", json={"properties": {
            "email": "b@example.com", "relayiq_suggested_jobtitle": "x"}})
        assert custom.status_code == 400
        path = "/crm/v3/objects/contacts"
        assert c.post(path, json={"properties": {"email": "b@example.com"}}).status_code == 201
        assert c.post(path, json={"properties": {"email": "B@example.com"}}).status_code == 409

    def test_faults_on_demand_then_recovery(self, fake):
        c = _client(fake)
        fake.inject(429, count=1, method="POST")
        fake.inject(503, count=1, method="POST")
        body = {"properties": {"email": "c@example.com"}}
        r1 = c.post("/crm/v3/objects/contacts", json=body)
        assert r1.status_code == 429 and r1.headers.get("Retry-After") == "1"
        assert c.post("/crm/v3/objects/contacts", json=body).status_code == 503
        assert c.post("/crm/v3/objects/contacts", json=body).status_code == 201
        # control endpoint form, as used when driving the fake from another process
        assert httpx.post(f"{fake.base_url}/__fake_hubspot__/faults",
                          json={"status": 502, "count": 1}).status_code == 200
        assert c.get("/crm/v3/objects/contacts/1001").status_code == 502

    def test_only_contacts_are_served(self, fake):
        c = _client(fake)
        company = c.post("/crm/v3/objects/companies", json={"properties": {"domain": "x.test"}})
        assert company.status_code == 404
        assert c.post("/crm/v3/properties/contacts", json={"name": "custom"}).status_code == 404

    def test_request_log_never_holds_the_token(self, fake):
        _client(fake).post("/crm/v3/objects/contacts/search", json={})
        state = httpx.get(f"{fake.base_url}/__fake_hubspot__/state").text
        assert TOKEN not in state and fake.requests()[0]["path"] == "/crm/v3/objects/contacts/search"
