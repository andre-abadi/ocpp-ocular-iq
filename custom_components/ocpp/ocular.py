"""Ocular IQ support (Ocular POC).

Everything the fork adds for the Ocular IQ charger lives here and in
select.py, so the upstream modules only carry one-line hooks:

- switch.py calls async_setup_switches() from its platform setup,
- const.py adds the select platform to PLATFORMS.

The controls read and write the charger's own OCPP configuration keys, so
they need nothing but the charger. Nothing here acts on a charge point
unless its device registry entry identifies it as the Ocular IQ charger.
"""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr

from .const import CONF_CPID, CONF_CPIDS, DOMAIN

# The Ocular IQ charger, as its BootNotification identifies it
# (chargePointVendor / chargePointModel, kept on the device registry entry).
OCULAR_VENDOR = "Ocular"
OCULAR_MODEL = "IOCAH30-7SE-RW"


def is_ocular_charger(device) -> bool:
    """Return whether a device registry entry is the Ocular IQ charger."""
    return (
        device is not None
        and (device.manufacturer or "").strip() == OCULAR_VENDOR
        and (device.model or "").strip() == OCULAR_MODEL
    )


def configured_cpids(entry) -> list[str]:
    """Return the cpid of every charge point in a config entry."""
    return [list(charger.values())[0][CONF_CPID] for charger in entry.data[CONF_CPIDS]]


@callback
def async_add_when_ocular(hass, entry, cpid, make_entities, async_add_entities):
    """Add entities for a charge point once it is known to be the Ocular IQ charger.

    Any other charge point gets nothing. The vendor and model come from the
    device registry, which keeps them from the last BootNotification, so a
    known charger gets its entities at startup. One that has not booted yet
    gets them as soon as its BootNotification fills those fields in.
    """

    def _is_match():
        device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, cpid)})
        return is_ocular_charger(device)

    if _is_match():
        async_add_entities(make_entities())
        return

    unsub = None

    @callback
    def _on_device_update(event):
        nonlocal unsub
        if unsub is None or not _is_match():
            return
        unsub()
        unsub = None
        async_add_entities(make_entities())

    unsub = hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, _on_device_update)

    @callback
    def _on_unload():
        if unsub is not None:
            unsub()

    entry.async_on_unload(_on_unload)


@callback
def async_setup_switches(hass, entry, central_system, async_add_entities) -> None:
    """Add the plug-and-charge switch to the Ocular IQ charger."""
    from .select import OcularPlugAndChargeSwitch

    for cpid in configured_cpids(entry):
        async_add_when_ocular(
            hass,
            entry,
            cpid,
            lambda cpid=cpid: [OcularPlugAndChargeSwitch(central_system, cpid)],
            async_add_entities,
        )
