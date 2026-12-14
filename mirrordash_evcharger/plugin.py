import asyncio
import logging
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from mirrordash_evcharger import core

logger = logging.getLogger("mirrordash.modules.mirrordash_evcharger")

# The charger's states as Easee's integration has them -> (translation key, English). Others are shown as they are.
STATUSES = {
    "charging": ("status_charging", "Charging"),
    "awaiting_start": ("status_awaiting_start", "Waiting to start"),
    "ready_to_charge": ("status_ready_to_charge", "Ready to charge"),
    "completed": ("status_completed", "Charging done"),
    "disconnected": ("status_disconnected", "Not connected"),
    "error": ("status_error", "Error"),
    "paused": ("status_paused", "Paused"),
}
ON = {"on", "true", "connected", "plugged", "plugged_in"}
ROLES = ("plug", "status", "power", "energy", "smart", "operator")  # the entity settings, plug_entity and so on


class EvChargerModule:
    """The car's charging, from Home Assistant: a gauge of the power now, the session's curve since the car was
    plugged in, its energy, and the charger's status. Shown only while the car is plugged in (or always)."""

    def __init__(self, config):
        self.config = config
        self.name = "mirrordash_evcharger"
        self.interval = max(5, int(config["interval"]))
        self.changed = asyncio.Event()
        self.preview = config.get("preview", False)
        self.url = (config.get("url") or "").strip().rstrip("/")
        self.token = config.get("token") or ""
        self.entities = {role: (config.get(f"{role}_entity") or "").strip() for role in ROLES}
        self.max_kw = max(1.0, float(config["max_kw"]))
        self.always = config["show"] == "always"
        self.grey = config["look"] == "grey"
        self.show_curve = config["show_curve"]
        globals_ = config.get("globals", {})
        self.comma = globals_.get("language", "sv") in ("sv", "de", "fr", "es", "it", "nl", "fi", "da", "nb", "no")
        self.time_format = globals_.get("time_format", "24h")
        try:
            self.tz = ZoneInfo(globals_.get("timezone") or "UTC")
        except (KeyError, ValueError):
            self.tz = timezone.utc

    # ── Home Assistant ──
    async def get(self, path: str, params: dict | None = None):
        """One call to Home Assistant's REST API: (data, error). The token goes in the header, never the URL."""
        return await self.fetch_json(f"{self.url}{path}", headers={"Authorization": f"Bearer {self.token}"},
                                     params=params, timeout=10)

    async def read(self) -> tuple[dict | None, str | None]:
        """The charger as the card needs it, or (None, why not)."""
        if not self.url or not self.token:
            return None, "setup"
        if not (self.entities["plug"] and self.entities["power"]):
            return None, "entities"
        roles = [role for role in ROLES if self.entities[role]]
        answers = await asyncio.gather(*(self.get(f"/api/states/{self.entities[r]}") for r in roles))
        states, errors = {}, set()
        for role, (data, error) in zip(roles, answers):
            if isinstance(data, dict):
                states[role] = data
            if error:
                errors.add(error)
        if "plug" not in states or "power" not in states:
            return None, "rejected" if "rejected" in errors else "offline"

        plug = states["plug"]
        plugged = str(plug.get("state", "")).lower() in ON
        now = time.time()
        start = max(core.parse_time(plug.get("last_changed")) or now, now - core.MAX_HISTORY_S)
        points = []
        if plugged and self.show_curve:
            since = datetime.fromtimestamp(start, timezone.utc).isoformat()
            history, _ = await self.get(f"/api/history/period/{since}",
                                        {"filter_entity_id": self.entities["power"], "minimal_response": "",
                                         "no_attributes": ""})
            points = core.series(history, start)

        def value(role):
            return core.number(states.get(role, {}).get("state"))

        def text(role):
            state = states.get(role, {}).get("state")
            return None if state in (None, "unknown", "unavailable") else str(state)

        smart = text("smart")
        return {
            "plugged": plugged,
            "power": value("power"),
            "energy": value("energy"),
            "status": text("status"),
            "operator": text("operator"),
            "smart": None if smart is None else smart.lower() in ON,
            "start": start,
            "now": now,
            "points": points,
        }, None

    # ── The card ──
    async def render(self) -> str:
        if self.preview and not self.token:
            data, problem = PREVIEW(), None
        else:
            data, problem = await self.read()
        if problem:
            return self.message(problem)
        if not data["plugged"] and not self.always:
            return ""  # the card takes no space until the car is plugged in
        power = data["power"] or 0.0
        frac, arc = core.gauge_arc(power if data["plugged"] else 0.0, self.max_kw)
        line, area = core.chart_paths(data["points"], data["start"], data["now"], self.max_kw)
        status = data["status"]
        if status in STATUSES:
            status = self.translate(*STATUSES[status])
        elif not data["plugged"]:
            status = self.translate("status_disconnected", "Not connected")
        smart = None
        if data["smart"] is not None:
            smart = self.translate("smart_on", "Smart charging on") if data["smart"] else \
                self.translate("smart_off", "Smart charging off")
        return self.render_template(
            "widget.html", grey=self.grey, plugged=data["plugged"], power=self.dec(power), arc=arc,
            high=frac > 0.85, max_kw=self.dec(self.max_kw, 0 if self.max_kw.is_integer() else 1),
            status=status, energy=None if data["energy"] is None else self.dec(data["energy"]),
            operator=data["operator"], smart=smart, smart_on=bool(data["smart"]),
            curve=bool(line) and data["plugged"], line=line, area=area,
            half=self.dec(self.max_kw / 2, 0 if (self.max_kw / 2).is_integer() else 1),
            since=self.clock(data["start"]), until=self.clock(data["now"]))

    def message(self, problem: str) -> str:
        texts = {
            "setup": ("missing_setup", "Add Home Assistant's address and an access token in the module's settings."),
            "entities": ("missing_entities", "Choose the charger's plug and power entities in the module's settings."),
            "rejected": ("rejected", "Home Assistant didn't accept the access token."),
            "offline": ("offline", "Can't reach Home Assistant."),
        }
        if problem == "offline" and not self.always:
            return ""  # a charger that isn't shown when idle isn't worth an error line either; the log has it
        key, default = texts[problem]
        return self.render_template("widget.html", message=self.translate(key, default))

    def dec(self, value: float, digits: int = 1) -> str:
        return core.decimal(value, digits, self.comma)

    def clock(self, moment: float) -> str:
        local = datetime.fromtimestamp(moment, self.tz)
        return local.strftime("%I:%M %p").lstrip("0") if self.time_format == "12h" else local.strftime("%H:%M")


def PREVIEW() -> dict:
    """The admin page's preview without a token: a session that started 2 h 40 min ago, charging at 7.4 kW."""
    now = time.time()
    start = now - 160 * 60
    steps = [(0, 0.0), (5, 3.6), (25, 7.2), (70, 10.8), (95, 7.4), (130, 0.0), (140, 7.4)]
    return {"plugged": True, "power": 7.4, "energy": 18.6, "status": "charging", "operator": "Tibber",
            "smart": True, "start": start, "now": now, "points": [(start + m * 60, v) for m, v in steps]}
