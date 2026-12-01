"""Point the Ocular IQ charger at Home Assistant or Ocular's cloud, via its web UI API.

The web UI posts JSON {"action": ..., "data": ...} to /cgi-bin/action.exe,
with HTTP Basic auth. Settings come from secrets.txt next to this file
(see secrets_template.txt), one `key:value` per line.

Usage:
    python ocular-web.py dump     save the full config to config-<timestamp>.json
    python ocular-web.py reboot   reboot the charger, changing nothing
    python ocular-web.py hass    set the server settings to the hass-* values, then reboot
    python ocular-web.py cloud    set the server settings to the cloud-* values, then reboot

hass and cloud change only the charger's server settings (domain, port,
path, identity, security profile and the derived reference URL).
hass refuses to run until secrets.txt has every cloud-* detail, so you
can always switch back.
"""

from __future__ import annotations

import base64
import contextlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Security profile names, as written in secrets.txt, to the charger's numbers.
# The web UI labels them "ws", "ws + Basic", "wss + HttpBasic", "wss + ClientCert";
# spaces and case are ignored, and a plain number is accepted too.
SECURITY_PROFILES = {
    "ws": "0",
    "ws+basic": "1",
    "ws+httpbasic": "1",
    "wss+httpbasic": "2",
    "wss+clientcert": "3",
    "wss+cert": "3",
}


def load_secrets() -> dict[str, str]:
    """Read secrets.txt: one `key:value` per line."""
    secrets = {}
    for line in (HERE / "secrets.txt").read_text(encoding="utf-8").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            secrets[key.strip()] = value.strip()
    return secrets


def require(secrets: dict[str, str], key: str) -> str:
    if not secrets.get(key):
        sys.exit(f"secrets.txt has no value for '{key}'")
    return secrets[key]


def security_profile(secrets: dict[str, str], key: str) -> str:
    security = require(secrets, key)
    profile = SECURITY_PROFILES.get(security.lower().replace(" ", ""), security)
    if profile not in SECURITY_PROFILES.values():
        sys.exit(f"Unknown {key} '{security}': use ws, ws + Basic, wss + HttpBasic, wss + ClientCert or 0-3")
    return profile


def server_settings(secrets: dict[str, str], target: str) -> dict[str, str]:
    """Return the charger's server config keys for the hass-* or cloud-* values.

    These are the fields of the web UI's Server page. The grid meter's own
    server settings (bs*, bId) are deliberately left alone.
    """
    security_key = f"{target}-security"
    if target == "cloud" and not secrets.get(security_key):
        security_key = "web-security"  # older name for cloud-security
    domain_key = f"{target}-{'ip' if target == 'hass' else 'domain'}"
    settings = {
        "sDomain": require(secrets, domain_key),
        "sPort": require(secrets, f"{target}-port"),
        "sURL": require(secrets, f"{target}-path"),
        "Id": require(secrets, f"{target}-identity"),
        "securityProfile": security_profile(secrets, security_key),
    }
    settings["refurl"] = reference_url(settings)
    return settings


def reference_url(s: dict[str, str]) -> str:
    """Build the full server URL the way the web UI's server page does.

    The page recomputes `refurl` from the other server fields whenever one
    changes, and saves it with them (GuideServer-*.js).
    """
    if s["securityProfile"] in ("2", "3"):
        url, port = "wss://", "" if s["sPort"] == "443" else f":{s['sPort']}"
    else:
        url, port = "ws://", "" if s["sPort"] == "80" else f":{s['sPort']}"
    url += s["sDomain"] + port + s["sURL"]
    if s["sURL"] != "/":
        url += "/"
    return url + s["Id"]


class Charger:
    def __init__(self, host: str, username: str, password: str):
        self.url = f"http://{host}/cgi-bin/action.exe"
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "Cache-Control": "no-cache",
        }

    def action(self, action: str, data=None, timeout: float = 30) -> dict:
        body = {"action": action}
        if data is not None:
            body["data"] = data
        req = urllib.request.Request(
            self.url, json.dumps(body).encode(), self.headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())

    def get_config(self) -> dict[str, str]:
        reply = self.action("getConfig")
        if reply.get("code") != 200 or not isinstance(reply.get("data"), dict):
            sys.exit(f"getConfig failed: {reply.get('message') or reply}")
        return reply["data"]


def dump(charger: Charger) -> None:
    config = charger.get_config()
    path = HERE / f"config-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"Saved {len(config)} settings to {path.name}")


def as_strings(value):
    """Turn every leaf value into a string, as the web UI does before saving."""
    if isinstance(value, dict):
        return {k: as_strings(v) for k, v in value.items()}
    if isinstance(value, list):
        return [as_strings(v) for v in value]
    return "null" if value is None else str(value)


def apply(charger: Charger, settings: dict[str, str]) -> None:
    config = charger.get_config()
    changes = {k: v for k, v in settings.items() if config.get(k) != v}
    for key, value in settings.items():
        mark = "->" if key in changes else "  "
        print(f"  {key:16} {config.get(key)!r:40} {mark} {value!r}")
    if not changes:
        print("Already set; nothing to do.")
        return

    # Send back the whole config, as the web UI does, with only these keys
    # changed and every value as a string.
    config.update(changes)
    reply = charger.action("setConfig", as_strings(config))
    if reply.get("code") != 200:
        sys.exit(f"setConfig failed: {reply.get('message') or reply}")
    print("Saved.")
    reboot(charger, check=False)  # the save just showed the charger is reachable


def reboot(charger: Charger, check: bool = True) -> None:
    """Reboot the charger, as the web UI's Reboot button does.

    With check, first read the config, so an unreachable charger or a
    rejected login is reported rather than taken for the reboot's dropped
    connection.
    """
    if check:
        charger.get_config()
    print("Rebooting...")
    # The charger goes down mid-request, so no reply, an empty one or a
    # dropped connection is expected.
    with contextlib.suppress(OSError, ValueError):
        charger.action("Diagnostics", {"cmd": "rebootAll"}, timeout=10)
    print("Reboot sent; the charger takes about a minute to come back.")


def check_cloud_details(secrets: dict[str, str]) -> None:
    """Stop unless secrets.txt holds everything needed to switch back to the cloud.

    Moving to Home Assistant overwrites the cloud settings on the charger, so
    they must be recorded first.
    """
    needed = ["cloud-domain", "cloud-port", "cloud-path", "cloud-identity"]
    missing = [key for key in needed if not secrets.get(key)]
    if not (secrets.get("cloud-security") or secrets.get("web-security")):
        missing.append("cloud-security (or web-security)")
    if missing:
        sys.exit(
            "Not switching to Home Assistant: secrets.txt is missing the cloud "
            "details needed to switch back:\n  " + "\n  ".join(missing)
            + "\nRun `python ocular-web.py dump` to see the current values."
        )
    server_settings(secrets, "cloud")  # also checks the values are usable


def main() -> None:
    command = sys.argv[1] if len(sys.argv) == 2 else None
    if command not in ("dump", "reboot", "hass", "cloud"):
        sys.exit(__doc__)
    secrets = load_secrets()
    settings = server_settings(secrets, command) if command in ("hass", "cloud") else None
    if command == "hass":
        check_cloud_details(secrets)
    charger = Charger(
        require(secrets, "ui-ip"),
        require(secrets, "ui-username"),
        require(secrets, "ui-password"),
    )
    try:
        if command == "dump":
            dump(charger)
        elif command == "reboot":
            reboot(charger)
        else:
            apply(charger, settings)
    except urllib.error.HTTPError as err:
        if err.code == 401:
            sys.exit("The charger rejected the login: check ui-username and ui-password")
        sys.exit(f"The charger answered HTTP {err.code}: {err.reason}")
    except urllib.error.URLError as err:
        sys.exit(f"Couldn't reach the charger at {secrets['ui-ip']}: {err.reason}")


if __name__ == "__main__":
    main()
