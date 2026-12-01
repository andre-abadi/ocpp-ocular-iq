# OCPP – Ocular IQ fork

> **This is a fork, not the official integration.** It is based on the Home Assistant
> [OCPP integration](https://github.com/lbbrhzn/ocpp) by lbbrhzn, and is used to develop
> deeper support for the Ocular IQ solar-enabled EV charger. For the supported integration,
> its documentation and its releases, use the
> [upstream repository](https://github.com/lbbrhzn/ocpp).

## What this fork adds

The upstream integration already handles the Ocular IQ as a standard OCPP 1.6 charger.
This fork is a proof of concept that adds two controls for the charger's own features.
Neither of these is a standard OCPP feature. The controls appear on the charger's device:

- **Charging Mode** (a select) sets the `EcoMode` configuration key:

  | Option | `EcoMode` |
  | --- | --- |
  | Fast | `0` |
  | Solar Assist | `1` |
  | Solar Only | `2` |

  The names are the ones Ocular's app and manual use. The charger's web interface
  calls `0` *Full*.
- **Plug and Charge** (a switch) starts charging as soon as a car is plugged in.
  It is bit `4` of the `swFunc` configuration key, which the web interface calls
  *Start Charging On Plug*. The switch changes only that bit and leaves the other
  features `swFunc` holds alone.

Both are settings on the charger itself, so they need nothing but the charger. The
charger's separate grid meter doesn't need to be connected to Home Assistant.

## Setup

Point the charger at Home Assistant in its web interface, as for the upstream
integration. Under **Basic / Server**, set:

- the domain to your Home Assistant IP,
- port `9000`,
- path `central`,
- an identity such as `Ocular-IQ-Charger`,
- security profile `ws`.

**Record the original values first**, so you can switch back to Ocular's cloud.

The charger then appears in the OCPP integration. Once it has booted and reported its
model, the two controls appear on its device.

## How the controls behave

- **They read the charger's settings.** Each control reads its key from the charger when
  the charger connects, and again every 5 minutes, so it picks up changes made in the web
  interface or the Ocular app.
- **They write the charger's settings.** Choosing a mode or flipping the switch sends
  `ChangeConfiguration`, the same as the `ocpp.configure` action.
- **A change takes effect after a reboot.** The charger answers `reboot_required`, and
  Home Assistant shows a notification saying so. The control shows the new value straight
  away, but the charger keeps its old behaviour until you reboot it with its **Reset**
  button.
- **They are unavailable while the charger is disconnected.**

`enableSolar` isn't exposed. The web interface labels it *Solar*: it records whether
solar is installed, rather than being a mode, and with it off, only *Fast* (the web
interface's *Full*) is offered. With
solar installed, leave it at `1` and choose the mode with the select.

## Status and limitations

This is a proof of concept, not a finished feature:

- The fork only acts on the Ocular IQ charger, recognised by the model it reports when it
  boots: vendor `Ocular`, model `IOCAH30-7SE-RW`. Any other charger behaves exactly as with
  the upstream integration, and charge point ids don't matter.
- It works with OCPP 1.6 only.
- The mapping of `1` and `2` follows the charger's web interface. Check it against the charger's
  behaviour: in *Solar Only* with no solar surplus, it shouldn't charge at all.

## Where the code is

The fork's code is kept apart from upstream's so that upstream changes merge cleanly. In
`custom_components/ocpp/`:

- `ocular.py` holds the device detection and the setup of the plug-and-charge switch.
- `select.py` holds both controls, and the select platform that adds the charging-mode
  select.
- Upstream files carry only one-line hooks, each marked `# Ocular POC`:
  - one in `const.py` adds the select platform;
  - `switch.py` imports `ocular` and makes one call into it.

`webui-dev/` has a separate command-line tool, `ocular-web.py`. It switches the charger
between Ocular's cloud and Home Assistant through the charger's web interface. See its
[README](webui-dev/README.md).
