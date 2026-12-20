"""Peak Saver event binary sensor for BC Hydro."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    BINARY_SENSOR_LATEST_BILL_PAID,
    BINARY_SENSOR_PEAK_SAVER_EVENT_ACTIVE,
    PARALLEL_UPDATES,  # noqa: F401
)
from .coordinator import BCHydroDataUpdateCoordinator
from .entity import BCHydroPeakSaverEventEntity, device_info
from .peak_saver import event_active
from .sensor import _billing_attributes, _parse_bill_amount


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Peak Saver event binary sensor."""
    coordinator: BCHydroDataUpdateCoordinator = entry.runtime_data
    async_add_entities(
        [
            BCHydroPeakSaverEventActive(coordinator, entry),
            BCHydroLatestBillPaid(coordinator, entry),
        ]
    )


class BCHydroPeakSaverEventActive(BCHydroPeakSaverEventEntity, BinarySensorEntity):
    """On while a Peak Saver event is on, from its announced start to its end.

    Unknown for a login that is not enrolled in Peak Saver.
    """

    _attr_icon = "mdi:transmission-tower-off"

    def __init__(self, coordinator: BCHydroDataUpdateCoordinator, entry: ConfigEntry) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry, BINARY_SENSOR_PEAK_SAVER_EVENT_ACTIVE)

    @property
    def is_on(self) -> bool | None:
        """Whether an event is on at this moment."""
        if self.scheduled is None:
            return None
        event = self.event
        return event is not None and event_active(event, dt_util.now())


class BCHydroLatestBillPaid(
    CoordinatorEntity[BCHydroDataUpdateCoordinator], BinarySensorEntity
):
    """Whether the latest BC Hydro bill has been paid (balance <= 0 or in credit)."""

    _attr_has_entity_name = True
    _attr_translation_key = BINARY_SENSOR_LATEST_BILL_PAID
    _attr_icon = "mdi:check-circle-outline"

    def __init__(self, coordinator: BCHydroDataUpdateCoordinator, entry: ConfigEntry) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{BINARY_SENSOR_LATEST_BILL_PAID}"
        self._attr_device_info = device_info(entry)

    @property
    def is_on(self) -> bool | None:
        """Return True when the account balance is zero or in credit."""
        if self.coordinator.data is None:
            return None
        billing = self.coordinator.data.get("billing") or {}
        if not billing:
            return None
        if billing.get("creditFlag") == "Y":
            return True
        balance = _parse_bill_amount(billing.get("balance"))
        if balance is None:
            return None
        return balance <= 0

    @property
    def extra_state_attributes(self) -> dict[str, object] | None:
        """Return non-identifying billing summary attributes."""
        if self.coordinator.data is None:
            return None
        return _billing_attributes(self.coordinator.data)
