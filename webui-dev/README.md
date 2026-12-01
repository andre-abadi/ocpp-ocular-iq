# ocular-web.py

Switches the Ocular IQ charger between Ocular's cloud and Home Assistant from the
command line. It can also save a full backup of the charger's settings, or reboot it.

It does this the same way the charger's web interface does: it logs in, reads the
settings, changes the server fields, saves and reboots. The script just doesn't need
a browser.

## What it changes

Only the five fields on the web interface's **Basic / Server** page:

| Web interface field | Setting |
| --- | --- |
| Domain | `sDomain` |
| Port | `sPort` |
| Path | `sURL` |
| Identity / Serial No | `Id` |
| Security profile | `securityProfile` |

The page also shows a **Reference URL** built from those fields, and the script
updates it to match. Nothing else is changed, including the grid meter's settings,
WiFi and the solar options. Every other setting is sent back exactly as the charger
returned it.

## Setup

You need Python 3.9 or later. Nothing needs installing.

1. Copy `secrets_template.txt` to `secrets.txt`, in this folder.
2. Fill in each line as `key:value`:

   | Key | What to put |
   | --- | --- |
   | `ui-ip` | The charger's IP address on your network |
   | `ui-username`, `ui-password` | The web interface login (`install` and the installer password) |
   | `cloud-domain`, `cloud-port`, `cloud-path` | Ocular's server, as the Server page showed it before you changed anything |
   | `cloud-identity` | The charger's original **Identity / Serial No** for the cloud |
   | `web-security` | The cloud security profile, e.g. `wss + HttpBasic` |
   | `hass-ip`, `hass-port`, `hass-path` | Home Assistant's IP, `9000` and `/central` |
   | `hass-identity` | The identity to use with Home Assistant, e.g. `Ocular-IQ-Charger` |
   | `hass-security` | `ws` |

   For security, use the web interface's names (`ws`, `ws + Basic`, `wss + HttpBasic`,
   `wss + ClientCert`) or their numbers `0`–`3`.

`secrets.txt` is ignored by git. Keep it private: it holds your login and the cloud
identity.

## Usage

Run these from this folder.

### Back up the settings

```bash
python ocular-web.py dump
```

This saves every setting to `config-<date>-<time>.json` and changes nothing. Do it
before you switch anything, and use it to check your `cloud-*` values against what is
actually on the charger. The file contains your WiFi password and the cloud key. git
ignores it.

### Reboot the charger

```bash
python ocular-web.py reboot
```

Reboots the charger, the same as the web interface's **Reboot** button, without changing
anything. Use it to apply a setting the charger says needs a reboot. It only needs the
`ui-*` lines in `secrets.txt`. The charger comes back in about a minute.

### Switch to Home Assistant

```bash
python ocular-web.py hass
```

### Switch back to Ocular's cloud

```bash
python ocular-web.py cloud
```

Each switch:

1. Prints each field's current value and its new value.
2. Saves the change.
3. Reboots the charger.

The charger comes back in about a minute. If the fields already match, it says so and
doesn't reboot.

**`hass` won't run until every `cloud-*` line is filled in.** Switching to Home
Assistant overwrites the cloud settings, so they must be recorded first, or you won't
be able to switch back.

## Viewing the web interface without a login popup

Some browsers, including the browser pane in the Claude desktop app, can't show the
web interface's login popup. `proxy.py` gets around that:

```bash
python proxy.py
```

Then browse to `http://localhost:8080`. It adds the login from `secrets.txt` to each
request. It only accepts connections from this computer. Stop it with Ctrl+C when
you're done.

## How it talks to the charger

The web interface is a JavaScript app that sends JSON to `/cgi-bin/action.exe`, using
HTTP Basic auth. The script sends the same three requests:

- `getConfig` reads all settings.
- `setConfig` saves them. It sends back every setting as text, as the web interface
  does.
- `Diagnostics` with `{"cmd": "rebootAll"}` reboots the charger.

These come from the web interface's JavaScript, firmware build 2026-03-09. A firmware
update could change them.
