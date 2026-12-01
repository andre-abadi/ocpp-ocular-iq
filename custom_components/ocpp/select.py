"""Ocular IQ controls (Ocular POC).

The charging-mode select, and the plug-and-charge switch that switch.py adds
through ocular.async_setup_switches. Both read and write the Ocular IQ
charger's own OCPP configuration keys. Detection and setup helpers are in
ocular.py.
"""

from __future__ import annotations

from datetime import timedelta
import logging
import time

from homeassistant.components.select import DOMAIN as SELECT_DOMAIN, SelectEntity
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN, SwitchEntity
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import slugify

from .chargepoint import SetVariableResult
from .const import DATA_UPDATED, DOMAIN, ICON
from .ocular import async_add_when_ocular, configured_cpids

_LOGGER: logging.Logger = logging.getLogger(__package__)

# How often to re-read the setting from the charger, to pick up changes made
# elsewhere (the web interface, the Ocular app, a reboot).
REFRESH_INTERVAL = timedelta(minutes=5)

# While the setting is unknown, the soonest to try reading it again when the
# charger sends data, so a charger that won't answer isn't asked after every
# meter reading.
RETRY_SECONDS = 60

# EcoMode values, with the names Ocular's app and manual use. (The charger's
# web interface calls 0 "Full".)
MODES = {
    "Fast": "0",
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

    _attr_has_entity_name = False
    _attr_should_poll = False
    _attr_icon = ICON
    # The charger's OCPP configuration key behind this control.
    config_key: str

    def __init__(
        self,
        central_system,
        cpid: str,
        platform: str,
        name: str,
        key: str,
        object_id: str,
    ) -> None:
        """Set up a control on the charger's device.

        key names the control in its unique_id, which must not change. The
        entity_id follows the same <cpid>_<object_id> pattern as the upstream
        entities; Home Assistant only uses it when it first registers the
        entity.
        """
        super().__init__()
        self.central_system = central_system
        self.cpid = cpid
        self._attr_name = name
        self._attr_unique_id = f"{DOMAIN}.{cpid}.ocular_{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, cpid)}, name=cpid)
        self.entity_id = f"{platform}.{slugify(f'{cpid}_{object_id}')}"
        self._value: str | None = None
        self._refreshing = False
        self._last_read = 0.0
        self._unsupported = False

    @property
    def charge_point(self):
        """Return the charger's ChargePoint, or None if it isn't connected."""
        cp_id = self.central_system.cpids.get(self.cpid, self.cpid)
        return self.central_system.charge_points.get(cp_id)

    @property
    def available(self) -> bool:
        """Return whether the charger is connected and supports the key."""
        return not self._unsupported and bool(
            self.central_system.get_available(self.cpid)
        )

    async def async_added_to_hass(self) -> None:
        """Read the setting now, then keep it up to date."""
        await super().async_added_to_hass()

        @callback
        def _on_data_updated(*args):
            # The charger has (re)connected or sent data: read the setting
            # if it isn't known yet, and redraw availability.
            if (
                self._value is None
                and time.monotonic() - self._last_read >= RETRY_SECONDS
            ):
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
        self._last_read = time.monotonic()
        try:
            value = await cp.get_configuration(self.config_key)
        except Exception as err:  # noqa: BLE001 - a failed read only leaves the state unknown
            _LOGGER.debug(
                "Reading %s from %s failed: %s", self.config_key, self.cpid, err
            )
            return None
        if value == "Unknown":
            # Stop asking, so the charger's warning isn't repeated.
            _LOGGER.warning("%s doesn't support %s", self.cpid, self.config_key)
            self._unsupported = True
            return None
        return value if isinstance(value, str) else None

    async def async_refresh(self) -> None:
        """Re-read the setting from the charger and update the state."""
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

    async def async_write_config(self, value: str) -> None:
        """Write the setting to the charger."""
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

    def __init__(self, central_system, cpid: str) -> None:
        """Set up the charging-mode select."""
        super().__init__(
            central_system,
            cpid,
            SELECT_DOMAIN,
            "Charging Mode",
            key="mode",
            object_id="charging_mode",
        )

    @property
    def current_option(self) -> str | None:
        """Return the mode the charger is set to."""
        return next(
            (name for name, value in MODES.items() if value == self._value), None
        )

    async def async_select_option(self, option: str) -> None:
        """Set the charging mode."""
        if option not in MODES:
            raise HomeAssistantError(f"Unknown Ocular mode: {option}")
        await self.async_write_config(MODES[option])


class OcularPlugAndChargeSwitch(OcularConfigControl, SwitchEntity):
    """Start charging when a car is plugged in (swFunc bit 4)."""

    config_key = "swFunc"

    def __init__(self, central_system, cpid: str) -> None:
        """Set up the plug-and-charge switch."""
        super().__init__(
            central_system,
            cpid,
            SWITCH_DOMAIN,
            "Plug and Charge",
            key="plug_and_charge",
            object_id="plug_and_charge",
        )

    @property
    def is_on(self) -> bool | None:
        """Return whether plug and charge is on."""
        try:
            return bool(int(self._value) & PLUG_AND_CHARGE_BIT)
        except (TypeError, ValueError):
            return None

    async def _async_set_bit(self, on: bool) -> None:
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

    async def async_turn_on(self, **kwargs) -> None:
        """Turn plug and charge on."""
        await self._async_set_bit(True)

    async def async_turn_off(self, **kwargs) -> None:
        """Turn plug and charge off."""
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
