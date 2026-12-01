"""Ocular IQ controls (Ocular POC).

The charging-mode select, and the plug-and-charge switch that switch.py adds
through ocular.async_setup_switches. Both read and write the Ocular IQ
charger's own OCPP configuration keys. Detection and setup helpers are in
ocular.py.
"""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.components.select import SelectEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.helpers.event import async_track_time_interval

from .chargepoint import SetVariableResult
from .const import DATA_UPDATED, DOMAIN
from .ocular import async_add_when_ocular, configured_cpids

_LOGGER: logging.Logger = logging.getLogger(__package__)

# How often to re-read the setting from the charger, to pick up changes made
# elsewhere (the web interface, the Ocular app, a reboot).
REFRESH_INTERVAL = timedelta(minutes=5)

# EcoMode values, labelled as the charger's own web interface labels them.
MODES = {
    "Full": "0",
    "Solar Assist": "1",
    "Solar Only": "2",
}

# The swFunc bit the web interface calls "Start Charging On Plug".
PLUG_AND_CHARGE_BIT = 4


class OcularConfigControl(Entity):
    """A control backed by one of the Ocular IQ charger's configuration keys.

    The key's value is read from the charger when the control is added, when
    the charger reconnects, and every REFRESH_INTERVAL. A change is written
    with ChangeConfiguration; the charger applies it after a reboot.
    """

    _attr_should_poll = False
    # The charger's OCPP configuration key behind this control.
    config_key: str

    def __init__(self, central_system, cpid, name, key):
        super().__init__()
        self.central_system = central_system
        self.cpid = cpid
        self._attr_name = name
        self._attr_unique_id = f"{DOMAIN}.{cpid}.ocular_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, cpid)})
        self._value: str | None = None
        self._refreshing = False
        self._unsupported = False

    @property
    def charge_point(self):
        cp_id = self.central_system.cpids.get(self.cpid, self.cpid)
        return self.central_system.charge_points.get(cp_id)

    @property
    def available(self):
        return not self._unsupported and bool(
            self.central_system.get_available(self.cpid)
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        @callback
        def _on_data_updated(*args):
            # The charger has (re)connected or sent data: read the setting
            # if it isn't known yet, and redraw availability.
            if self._value is None:
                self.hass.async_create_task(self.async_refresh())
            self.async_write_ha_state()

        self.async_on_remove(
            async_dispatcher_connect(self.hass, DATA_UPDATED, _on_data_updated)
        )
        async def _on_interval(_now):
            await self.async_refresh()

        self.async_on_remove(
            async_track_time_interval(self.hass, _on_interval, REFRESH_INTERVAL)
        )
        self.hass.async_create_task(self.async_refresh())

    async def async_read_config(self) -> str | None:
        """Read this control's key from the charger, or None if it can't be read."""
        cp = self.charge_point
        if cp is None or self._unsupported or not self.available:
            return None
        try:
            value = await cp.get_configuration(self.config_key)
        except Exception as err:  # noqa: BLE001 - a failed read only leaves the state unknown
            _LOGGER.debug("Reading %s from %s failed: %s", self.config_key, self.cpid, err)
            return None
        if value == "Unknown":
            # Stop asking, so the charger's warning isn't repeated.
            _LOGGER.warning("%s doesn't support %s", self.cpid, self.config_key)
            self._unsupported = True
            return None
        return value if isinstance(value, str) else None

    async def async_refresh(self):
        if self._refreshing:
            return
        self._refreshing = True
        try:
            value = await self.async_read_config()
            if value is not None:
                self._value = value
        finally:
            self._refreshing = False
        if self.hass is not None:
            self.async_write_ha_state()

    async def async_write_config(self, value: str):
        cp = self.charge_point
        if cp is None or not self.available:
            raise HomeAssistantError("Ocular charger is unavailable")
        result = await cp.configure(self.config_key, value)
        if result not in (
            None,
            SetVariableResult.accepted,
            SetVariableResult.reboot_required,
        ):
            raise HomeAssistantError(f"Unable to set {self.config_key}: {result}")
        # The charger stores the new value straight away and applies it after
        # a reboot; configure() raises a notification when one is needed.
        self._value = value
        self.async_write_ha_state()


class OcularModeSelect(OcularConfigControl, SelectEntity):
    """Select the Ocular charging mode (EcoMode)."""

    _attr_options = list(MODES)
    config_key = "EcoMode"

    def __init__(self, central_system, cpid):
        super().__init__(central_system, cpid, "Ocular charging mode", "mode")

    @property
    def current_option(self):
        return next(
            (name for name, value in MODES.items() if value == self._value), None
        )

    async def async_select_option(self, option):
        if option not in MODES:
            raise HomeAssistantError(f"Unknown Ocular mode: {option}")
        await self.async_write_config(MODES[option])


class OcularPlugAndChargeSwitch(OcularConfigControl, SwitchEntity):
    """Start charging when a car is plugged in (swFunc bit 4)."""

    config_key = "swFunc"

    def __init__(self, central_system, cpid):
        super().__init__(
            central_system, cpid, "Ocular plug and charge", "plug_and_charge"
        )

    @property
    def is_on(self):
        try:
            return bool(int(self._value) & PLUG_AND_CHARGE_BIT)
        except (TypeError, ValueError):
            return None

    async def _async_set_bit(self, on: bool):
        # swFunc holds other features too: change only this bit, starting
        # from the charger's current value rather than a possibly stale one.
        current = await self.async_read_config()
        if current is None:
            raise HomeAssistantError("Couldn't read swFunc from the Ocular charger")
        try:
            bits = int(current)
        except ValueError as err:
            raise HomeAssistantError(f"Unexpected swFunc value: {current}") from err
        bits = bits | PLUG_AND_CHARGE_BIT if on else bits & ~PLUG_AND_CHARGE_BIT
        await self.async_write_config(str(bits))

    async def async_turn_on(self, **kwargs):
        await self._async_set_bit(True)

    async def async_turn_off(self, **kwargs):
        await self._async_set_bit(False)


async def async_setup_entry(hass, entry, async_add_entities):
    """Add the charging-mode select to the Ocular IQ charger."""
    central_system = hass.data[DOMAIN][entry.entry_id]

    for cpid in configured_cpids(entry):
        async_add_when_ocular(
            hass,
            entry,
            cpid,
            lambda cpid=cpid: [OcularModeSelect(central_system, cpid)],
            async_add_entities,
        )
