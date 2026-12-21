"""Tests for BC Hydro billing summary and hourly consumption sensors."""
from __future__ import annotations

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.bchydro.api import BCHydroApiClient, BCHydroApiError
from custom_components.bchydro.binary_sensor import BCHydroLatestBillPaid
from custom_components.bchydro.const import (
    ATTR_HOURLY_CONSUMPTION,
    DOMAIN,
    SENSOR_HOURLY_CONSUMPTION,
    SENSOR_LATEST_BILL_AMOUNT,
    SENSOR_LATEST_BILL_DATE,
    SENSOR_LATEST_BILL_DUE_DATE,
)
from custom_components.bchydro.sensor import (
    SENSOR_TYPES,
    BCHydroSensor,
    _parse_bill_amount,
)


SAMPLE_BILLING = {
    "lastBillingDate": "Dec 04, 2026",
    "lastBillingAmount": "93.48",
    "billDueDate": "Dec 29, 2026",
    "payment": "0.00",
    "lastPaymentDate": "",
    "balance": "93.48",
    "creditFlag": None,
    "accountType": "ST",
    "onlineBilling": "Y",
    "isPPP": "N",
    "accountNumber": None,
    "nickName": None,
    "lastBillSign": None,
}


def _sensor_desc(key: str):
    return next(desc for desc in SENSOR_TYPES if desc.key == key)


def _mock_entry(entry_id: str = "test_entry"):
    entry = MagicMock()
    entry.entry_id = entry_id
    entry.title = "BC Hydro (test)"
    entry.data = {}
    entry.options = {}
    return entry


def _mock_coordinator(data: dict):
    coordinator = MagicMock()
    coordinator.data = data
    coordinator.last_update_success = True
    return coordinator


def test_parse_bill_amount():
    """Test parsing bill amount strings with optional sign."""
    assert _parse_bill_amount("93.48") == 93.48
    assert _parse_bill_amount("$1,234.56") == 1234.56
    assert _parse_bill_amount("45.00", sign="-") == -45.0
    assert _parse_bill_amount("") is None
    assert _parse_bill_amount(None) is None
    assert _parse_bill_amount("invalid") is None


def test_hourly_consumption_sensor():
    """Test hourly consumption sensor value and 72-hour attribute cap."""
    hourly = [
        {
            "date_time": f"2026-12-{1 + i // 24:02d}T{i % 24:02d}:00:00-08:00",
            "end_time": f"2026-12-{1 + i // 24:02d}T{i % 24:02d}:59:59-08:00",
            "value": float(i),
            "cost": round(i * 0.12, 2),
            "quality": "ACTUAL",
        }
        for i in range(80)
    ]
    # Trailing INVALID reading should be ignored
    hourly.append(
        {
            "date_time": "2026-12-05T00:00:00-08:00",
            "end_time": "2026-12-05T00:59:59-08:00",
            "value": 0.0,
            "cost": 0.0,
            "quality": "INVALID",
        }
    )

    coordinator = _mock_coordinator({"consumption": {"hourly_consumption": hourly}, "profile": {}})
    sensor = BCHydroSensor(coordinator, _sensor_desc(SENSOR_HOURLY_CONSUMPTION), _mock_entry())

    assert sensor.native_value == 79.0
    attrs = sensor.extra_state_attributes
    assert attrs is not None
    assert attrs["date_time"] == hourly[79]["date_time"]
    assert attrs["cost"] == hourly[79]["cost"]
    assert len(attrs[ATTR_HOURLY_CONSUMPTION]) == 72
    assert attrs[ATTR_HOURLY_CONSUMPTION][0]["consumption"] == 8.0
    assert attrs[ATTR_HOURLY_CONSUMPTION][-1]["consumption"] == 79.0


def test_billing_sensors():
    """Test latest bill date, due date, and amount sensors."""
    coordinator = _mock_coordinator({"billing": SAMPLE_BILLING, "profile": {}})
    entry = _mock_entry()

    bill_date = BCHydroSensor(coordinator, _sensor_desc(SENSOR_LATEST_BILL_DATE), entry)
    due_date = BCHydroSensor(coordinator, _sensor_desc(SENSOR_LATEST_BILL_DUE_DATE), entry)
    bill_amount = BCHydroSensor(coordinator, _sensor_desc(SENSOR_LATEST_BILL_AMOUNT), entry)

    assert isinstance(bill_date.native_value, datetime)
    assert (bill_date.native_value.year, bill_date.native_value.month, bill_date.native_value.day) == (2026, 12, 4)

    assert isinstance(due_date.native_value, datetime)
    assert (due_date.native_value.year, due_date.native_value.month, due_date.native_value.day) == (2026, 12, 29)

    assert bill_amount.native_value == 93.48
    assert bill_amount.extra_state_attributes["balance"] == 93.48
    assert bill_amount.extra_state_attributes["online_billing"] == "Y"


def test_latest_bill_paid_binary_sensor():
    """Test latest bill paid binary sensor for unpaid, paid, credit, and missing."""
    entry = _mock_entry()

    unpaid = BCHydroLatestBillPaid(_mock_coordinator({"billing": SAMPLE_BILLING}), entry)
    assert unpaid.is_on is False
    assert unpaid.unique_id == f"test_entry_{unpaid._attr_translation_key}"

    paid = BCHydroLatestBillPaid(
        _mock_coordinator({"billing": {**SAMPLE_BILLING, "balance": "0.00", "payment": "93.48"}}),
        entry,
    )
    assert paid.is_on is True

    credit = BCHydroLatestBillPaid(
        _mock_coordinator({"billing": {**SAMPLE_BILLING, "balance": "10.00", "creditFlag": "Y"}}),
        entry,
    )
    assert credit.is_on is True

    missing = BCHydroLatestBillPaid(_mock_coordinator({"billing": {}}), entry)
    assert missing.is_on is None


@pytest.mark.asyncio
async def test_api_get_billing_summary_success():
    """Test get_billing_summary posts with CSRF headers and parses JSON."""
    response = AsyncMock()
    response.status = 200
    response.headers = {"Content-Type": "application/json"}
    response.url = "https://app.bchydro.com/BCHCustomerPortal/web/ajaxBillingSummary.html"
    response.text = AsyncMock(return_value='{"lastBillingAmount": "93.48", "balance": "93.48"}')
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=False)

    session = MagicMock()
    session.post = MagicMock(return_value=response)

    client = BCHydroApiClient("user", "pass", session=session)
    client._authenticated = True
    client._csrf_token = "csrf-123"

    result = await client.get_billing_summary("000012345678")
    assert result == {"lastBillingAmount": "93.48", "balance": "93.48"}

    call_kwargs = session.post.call_args.kwargs
    assert call_kwargs["headers"]["X-CSRF-Token"] == "csrf-123"
    assert call_kwargs["headers"]["bchydroparam"] == "csrf-123"
    assert call_kwargs["headers"]["Origin"] == "https://app.bchydro.com"
    assert call_kwargs["data"] == {
        "accountNumber": "000012345678",
        "bchydroparam": "csrf-123",
    }


@pytest.mark.asyncio
async def test_api_get_billing_summary_invalid_json():
    """Test get_billing_summary raises BCHydroApiError on non-JSON response."""
    response = AsyncMock()
    response.status = 200
    response.headers = {"Content-Type": "application/json"}
    response.url = "https://app.bchydro.com/BCHCustomerPortal/web/ajaxBillingSummary.html"
    response.text = AsyncMock(return_value="not-json")
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=False)

    session = MagicMock()
    session.post = MagicMock(return_value=response)

    client = BCHydroApiClient("user", "pass", session=session)
    client._authenticated = True

    with pytest.raises(BCHydroApiError):
        await client.get_billing_summary("000012345678")
