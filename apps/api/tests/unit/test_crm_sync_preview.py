"""CRM previews (dry runs) against the simulator CRM: a preview is recorded, writes nothing,
and never stands in for the real sync that follows it."""

import pytest
from sqlalchemy import select

from relayiq.enums import SyncStatus
from relayiq.models import (
    CanonicalFieldValue,
    Contact,
    CrmConnection,
    CrmSimRecord,
    CrmSyncAttempt,
    ExternalIdentifier,
)
from relayiq.services.crm_sync import sync_entity


@pytest.fixture()
def contact(session, tenant) -> Contact:
    c = Contact(tenant_id=tenant.id, work_email="greer@example.test")
    session.add(c)
    session.flush()
    session.add(CanonicalFieldValue(
        tenant_id=tenant.id, entity_type="contact", entity_id=c.id, field_name="seniority",
        value="ic", normalized_value="ic", confidence=0.9, staleness_state="fresh",
    ))
    session.commit()
    return c


def _connect(session, tenant, mode: str = "simulator") -> None:
    session.add(CrmConnection(tenant_id=tenant.id, system="simulator", mode=mode, display_name="CRM"))
    session.commit()


def _sync(session, tenant, contact, **kwargs) -> CrmSyncAttempt:
    attempt = sync_entity(session, tenant.id, "contact", contact, **kwargs)
    session.commit()
    assert attempt is not None
    return attempt


def _rows(session, model) -> list:
    return list(session.execute(select(model)).scalars())


def test_preview_then_real_sync_writes_once(session, tenant, contact):
    _connect(session, tenant)

    preview = _sync(session, tenant, contact, dry_run=True)
    assert (preview.status, preview.dry_run) == (SyncStatus.SKIPPED.value, True)
    assert preview.gate_summary["would_write"] == {"seniority": "ic", "email": "greer@example.test"}
    assert _rows(session, CrmSimRecord) == []
    assert _rows(session, ExternalIdentifier) == []

    # Previewing again evaluates the gates again, on the same row.
    again = _sync(session, tenant, contact, dry_run=True)
    assert again.id == preview.id
    assert again.gate_summary["attempt_number"] == 2
    assert _rows(session, CrmSimRecord) == []

    real = _sync(session, tenant, contact)
    assert real.id != preview.id
    assert (real.status, real.dry_run) == (SyncStatus.SUCCESS.value, False)
    assert len(_rows(session, CrmSimRecord)) == 1

    repeated = _sync(session, tenant, contact)
    assert repeated.id == real.id
    assert repeated.gate_summary["attempt_number"] == 1
    assert len(_rows(session, CrmSimRecord)) == 1

    # With the value in the CRM, a preview has nothing left to write and the real attempt stays.
    after = _sync(session, tenant, contact, dry_run=True)
    assert after.id == preview.id
    assert (after.status, after.dry_run) == (SyncStatus.SKIPPED.value, True)
    assert "would_write" not in after.gate_summary
    assert (real.status, real.dry_run) == (SyncStatus.SUCCESS.value, False)
    assert len(_rows(session, CrmSimRecord)) == 1
    assert len(_rows(session, CrmSyncAttempt)) == 2


def test_preview_row_without_the_suffix_does_not_block_the_real_sync(session, tenant, contact):
    """Previews recorded before they had their own key sit under the key of the real sync."""
    _connect(session, tenant)
    legacy = _sync(session, tenant, contact, dry_run=True)
    legacy.idempotency_key = legacy.idempotency_key.removesuffix(":preview")
    session.commit()

    real = _sync(session, tenant, contact)
    assert real.id == legacy.id  # the key is unique, so the same row becomes the real attempt
    assert (real.status, real.dry_run) == (SyncStatus.SUCCESS.value, False)
    assert "would_write" not in real.gate_summary
    assert len(_rows(session, CrmSimRecord)) == 1
    assert len(_rows(session, CrmSyncAttempt)) == 1

    assert _sync(session, tenant, contact).id == real.id
    assert len(_rows(session, CrmSimRecord)) == 1


def test_dry_run_connection_previews_under_the_preview_key(session, tenant, contact):
    _connect(session, tenant, mode="dry_run")
    preview = _sync(session, tenant, contact)
    assert (preview.status, preview.dry_run) == (SyncStatus.SKIPPED.value, True)
    assert preview.idempotency_key.endswith(":preview")
    assert _rows(session, CrmSimRecord) == []

    connection = _rows(session, CrmConnection)[0]
    connection.mode = "simulator"
    session.commit()
    real = _sync(session, tenant, contact)
    assert (real.status, real.dry_run) == (SyncStatus.SUCCESS.value, False)
    assert len(_rows(session, CrmSimRecord)) == 1
