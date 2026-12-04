"""CRM sync behaviour against the fake HubSpot server: transient failures re-drive the
same attempt row, open review tasks hold a field back, and adapter reads request the
gated properties so equal CRM values are not rewritten."""

import httpx
import pytest

from relayiq.enums import GateOutcome, SyncStatus
from relayiq.models import (
    CanonicalFieldValue,
    Contact,
    CrmConnection,
    CrmSyncAttempt,
    ExternalIdentifier,
    ReviewTask,
)
from relayiq.services.crm import HubSpotCrmAdapter
from relayiq.services.crm_sync import sync_entity
from tests.fakes.hubspot_server import FakeHubSpot

TOKEN = "fake-token-for-local-server-0123456789"


@pytest.fixture()
def fake():
    with FakeHubSpot(expected_token=TOKEN) as server:
        yield server


def _client(fake: FakeHubSpot, token: str | None = TOKEN) -> httpx.Client:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=fake.base_url, headers=headers, timeout=5.0)


# --- sync path against the fake ---

def _hubspot_contact(session, tenant, email: str, values: dict[str, tuple[str, float]],
                     stale: str = "fresh") -> Contact:
    session.add(CrmConnection(tenant_id=tenant.id, system="hubspot", mode="live", display_name="HubSpot"))
    contact = Contact(tenant_id=tenant.id, work_email=email)
    session.add(contact)
    session.flush()
    for field_name, (value, conf) in values.items():
        session.add(CanonicalFieldValue(
            tenant_id=tenant.id, entity_type="contact", entity_id=contact.id, field_name=field_name,
            value=value, normalized_value=value, confidence=conf, staleness_state=stale,
        ))
    session.commit()
    return contact


def _adapter(fake: FakeHubSpot) -> HubSpotCrmAdapter:
    return HubSpotCrmAdapter(access_token=TOKEN, base_url=fake.base_url, client=_client(fake))


class TestSyncAgainstFake:
    @pytest.mark.parametrize("status", [429, 502, 503])
    def test_transient_failure_is_retried_on_the_same_attempt_row(self, session, tenant, fake, status):
        contact = _hubspot_contact(session, tenant, "q@example.com", {"job_title": ("VP", 0.9)})
        adapter = _adapter(fake)
        real_write = adapter.write
        armed = {"n": 1}

        def write_after_arming_fault(*args, **kwargs):
            # arm the server-side fault right before the create, so the search is unaffected
            if armed["n"]:
                armed["n"] -= 1
                fake.inject(status, count=1, method="POST")
            return real_write(*args, **kwargs)

        adapter.write = write_after_arming_fault  # type: ignore[method-assign]
        first = sync_entity(session, tenant.id, "contact", contact, adapter=adapter)
        session.commit()
        assert first is not None and first.status == SyncStatus.RETRYING.value
        second = sync_entity(session, tenant.id, "contact", contact, adapter=adapter)
        session.commit()
        assert second is not None and second.id == first.id
        assert second.status == SyncStatus.SUCCESS.value and second.error is None
        assert second.gate_summary["attempt_number"] == 2
        assert len(session.query(CrmSyncAttempt).all()) == 1
        assert len(fake.live_contacts()) == 1
        creates = [r["status"] for r in fake.requests() if r["path"] == "/crm/v3/objects/contacts"]
        assert creates == [status, 201]

    def test_permanent_failure_is_not_redriven(self, session, tenant, fake):
        contact = _hubspot_contact(session, tenant, "bad address@example.com", {"job_title": ("VP", 0.9)})
        adapter = _adapter(fake)
        first = sync_entity(session, tenant.id, "contact", contact, adapter=adapter)
        session.commit()
        assert first is not None and first.status == SyncStatus.FAILED.value
        again = sync_entity(session, tenant.id, "contact", contact, adapter=adapter)
        assert again is not None and again.id == first.id
        creates = [r for r in fake.requests() if r["path"] == "/crm/v3/objects/contacts"]
        assert [r["status"] for r in creates] == [400]

    def test_open_review_task_holds_the_field_back(self, session, tenant, fake):
        contact = _hubspot_contact(session, tenant, "k@example.com",
                                   {"job_title": ("VP Sales", 0.82), "first_name": ("Kai", 0.9)})
        session.add(ReviewTask(tenant_id=tenant.id, entity_type="contact", entity_id=contact.id,
                               field_name="job_title", reason="providers disagree", status="pending"))
        session.commit()
        attempt = sync_entity(session, tenant.id, "contact", contact, adapter=_adapter(fake))
        assert attempt is not None and attempt.status == SyncStatus.SUCCESS.value
        assert attempt.field_changes["job_title"]["gate"] == GateOutcome.REQUIRE_APPROVAL.value
        [stored] = fake.live_contacts()
        assert stored["properties"].get("firstname") == "Kai"
        assert "jobtitle" not in stored["properties"]

    def test_read_requests_gated_properties_so_equal_values_are_not_rewritten(self, session, tenant, fake):
        _client(fake).post("/crm/v3/objects/contacts", json={"properties": {
            "email": "e@example.com", "jobtitle": "CRO"}})
        contact = _hubspot_contact(session, tenant, "e@example.com", {"job_title": ("CRO", 0.95)})
        attempt = sync_entity(session, tenant.id, "contact", contact, adapter=_adapter(fake))
        assert attempt is not None and attempt.status == SyncStatus.SKIPPED.value
        assert attempt.field_changes["job_title"]["gate"] == GateOutcome.NO_WRITE.value
        assert attempt.field_changes["job_title"]["before"] == "CRO"
        # the mapping found by search is remembered for later reads by id
        ext = session.query(ExternalIdentifier).filter_by(entity_id=contact.id).one()
        assert ext.external_id == attempt.external_id == fake.live_contacts()[0]["id"]
        writes = [r for r in fake.requests() if r["method"] in ("PATCH",) or
                  (r["method"] == "POST" and not r["path"].endswith("search"))]
        assert len(writes) == 1  # only the setup create above
