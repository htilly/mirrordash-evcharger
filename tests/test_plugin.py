import json
from datetime import datetime, timezone
from pathlib import Path

import jinja2
import pytest

from mirrordash_evcharger import core, plugin
from mirrordash_evcharger.plugin import EvChargerModule

PACKAGE = Path(plugin.__file__).parent
SCHEMA = json.loads((PACKAGE / "config_schema.json").read_text())
DEFAULTS = {key: "" if prop.get("format") == "lan-url" else prop["default"]
            for key, prop in SCHEMA["properties"].items() if "default" in prop}
SV = json.loads((PACKAGE / "translations" / "sv.json").read_text())
NOW = datetime(2026, 12, 14, 19, 0, tzinfo=timezone.utc).timestamp()
ENTITIES = {"plug_entity": "binary_sensor.charger_plug", "power_entity": "sensor.charger_power",
            "energy_entity": "sensor.charger_energy", "status_entity": "sensor.charger_status",
            "smart_entity": "switch.charger_smart", "operator_entity": "sensor.charger_operator"}


def iso(minutes_before_now):
    return datetime.fromtimestamp(NOW - minutes_before_now * 60, timezone.utc).isoformat()


class Answer(tuple):
    fetched_at = None


class HomeAssistant:
    """Answers like Home Assistant's REST API; records each call."""

    def __init__(self, plugged=True, power="7.4", token="good"):
        self.token = token
        self.calls = []
        self.states = {
            "binary_sensor.charger_plug": {"state": "on" if plugged else "off", "last_changed": iso(120)},
            "sensor.charger_power": {"state": power},
            "sensor.charger_energy": {"state": "12.31"},
            "sensor.charger_status": {"state": "charging" if plugged else "disconnected"},
            "switch.charger_smart": {"state": "on"},
            "sensor.charger_operator": {"state": "Tibber"},
        }
        self.history = [[{"state": "0", "last_changed": iso(200)}, {"state": "3.6", "last_changed": iso(110)},
                         {"state": "unavailable", "last_changed": iso(100)}, {"state": "11.0", "last_changed": iso(60)},
                         {"state": "7.4", "last_changed": iso(20)}]]

    async def fetch_json(self, url, headers=None, params=None, timeout=None, **_):
        self.calls.append((url, headers, params))
        if headers.get("Authorization") != f"Bearer {self.token}":
            return Answer((None, "rejected"))
        path = url.split(":8123", 1)[1]
        if path.startswith("/api/states/"):
            state = self.states.get(path.removeprefix("/api/states/"))
            return Answer((state, None) if state else (None, "http 404"))
        if path.startswith("/api/history/period/"):
            return Answer((self.history, None))
        return Answer((None, "http 404"))


def make(ha=None, **settings):
    ha = ha or HomeAssistant()
    module = EvChargerModule({**DEFAULTS, "url": "http://ha.example.com:8123", "token": "good", **ENTITIES,
                              "globals": {"language": "sv", "timezone": "Europe/Stockholm", "time_format": "24h"},
                              **settings})
    module.fetch_json = ha.fetch_json
    module.translate = lambda key, default=None: SV.get(key, default)
    module.render_template = lambda name, **context: context
    module.ha = ha
    return module


@pytest.fixture(autouse=True)
def frozen(monkeypatch):
    monkeypatch.setattr(plugin.time, "time", lambda: NOW)


@pytest.mark.asyncio
async def test_a_plugged_in_car_shows_the_gauge_the_numbers_and_the_curve():
    card = await make().render()
    assert card["plugged"] and card["power"] == "7,4" and card["energy"] == "12,3"
    assert card["status"] == "Laddar" and card["operator"] == "Tibber" and card["smart"] == "Smart laddning på"
    assert card["arc"].startswith("M 20 100 A 80 80") and not card["high"]
    assert card["curve"] and card["line"].startswith("M 0.0") and card["area"].endswith("Z")
    assert card["since"] == "18:00" and card["until"] == "20:00"  # Stockholm's clock, plugged in 2 h ago
    assert card["max_kw"] == "11" and card["half"] == "5,5"


@pytest.mark.asyncio
async def test_unplugged_it_takes_no_space_and_fetches_no_history():
    module = make(HomeAssistant(plugged=False))
    assert await module.render() == ""
    assert not any("/history/" in url for url, _, _ in module.ha.calls)


@pytest.mark.asyncio
async def test_always_shows_the_idle_charger():
    card = await make(HomeAssistant(plugged=False, power="0"), show="always").render()
    assert not card["plugged"] and card["arc"] == "" and not card["curve"] and card["status"] == "Ej ansluten"


@pytest.mark.asyncio
async def test_the_token_goes_in_a_header_and_never_in_the_address():
    module = make()
    await module.render()
    assert all("good" not in url and "good" not in json.dumps(params) for url, _, params in module.ha.calls)
    assert all(headers == {"Authorization": "Bearer good"} for _, headers, _ in module.ha.calls)
    history = [params for url, _, params in module.ha.calls if "/history/" in url][0]
    assert history["filter_entity_id"] == "sensor.charger_power"


@pytest.mark.asyncio
async def test_a_wrong_token_says_so():
    card = await make(HomeAssistant(token="other")).render()
    assert card["message"] == SV["rejected"]


@pytest.mark.asyncio
async def test_without_setup_it_asks_for_it():
    assert (await make(token="").render())["message"] == SV["missing_setup"]
    assert (await make(power_entity="").render())["message"] == SV["missing_entities"]


@pytest.mark.asyncio
async def test_offline_is_quiet_unless_it_always_shows():
    ha = HomeAssistant()
    ha.states.clear()
    assert await make(ha).render() == ""
    assert (await make(ha, show="always").render())["message"] == SV["offline"]


@pytest.mark.asyncio
async def test_only_the_entities_set_are_fetched_and_shown():
    module = make(energy_entity="", status_entity="", smart_entity="", operator_entity="")
    card = await module.render()
    assert card["energy"] is None and card["status"] is None and card["smart"] is None and card["operator"] is None
    states = [url for url, _, _ in module.ha.calls if "/states/" in url]
    assert len(states) == 2


@pytest.mark.asyncio
async def test_near_the_maximum_the_gauge_turns_orange_in_colour():
    card = await make(HomeAssistant(power="10.5")).render()
    assert card["high"]


@pytest.mark.asyncio
async def test_without_the_curve_no_history_is_fetched():
    module = make(show_curve=False)
    assert not (await module.render())["curve"]
    assert not any("/history/" in url for url, _, _ in module.ha.calls)


@pytest.mark.asyncio
async def test_english_writes_a_point_and_12h_clocks():
    module = make(globals={"language": "en", "timezone": "Europe/Stockholm", "time_format": "12h"})
    card = await module.render()
    assert card["power"] == "7.4" and card["since"] == "6:00 PM"


@pytest.mark.asyncio
async def test_the_preview_without_a_token_shows_sample_data():
    card = await make(token="", preview=True).render()
    assert card["plugged"] and card["power"] == "7,4" and card["curve"]


def test_the_series_skips_unavailable_and_starts_at_the_plug():
    start = NOW - 120 * 60
    points = core.series(HomeAssistant().history, start)
    assert points[0] == (start, 0.0)  # the state that held when it was plugged in counts from then
    assert [v for _, v in points] == [0.0, 3.6, 11.0, 7.4]


def test_the_series_is_thinned_to_at_most_240_points():
    rows = [{"state": str(i % 11), "last_changed": iso(1000 - i * 0.5)} for i in range(1000)]
    assert len(core.series([rows], NOW - 2000 * 60)) <= core.MAX_POINTS


def test_the_gauge_arc_ends_on_the_circle():
    frac, path = core.gauge_arc(5.5, 11)
    assert frac == 0.5 and path.endswith("100.00 20.00")  # half: the top of the circle
    assert core.gauge_arc(0, 11) == (0.0, "")
    assert core.gauge_arc(99, 11)[0] == 1.0


def test_the_curve_is_a_step_line_inside_its_box():
    line, area = core.chart_paths([(0, 0.0), (60, 11.0)], 0, 120, 11)
    assert line == "M 0.0 100.0 L 150.0 100.0 L 150.0 0.0 L 300.0 0.0 L 300.0 0.0"
    assert area.endswith("L 300.0 100 L 0.0 100 Z")
    assert core.chart_paths([], 0, 120, 11) == ("", "")


def test_numbers_that_are_not_numbers():
    assert core.number("unavailable") is None and core.number("nan") is None and core.number("3.5") == 3.5


def render(**context):
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(PACKAGE / "templates"), autoescape=True)
    return env.get_template("widget.html").render(translations=SV, show_header=False, heading="", **context)


@pytest.mark.asyncio
async def test_the_template_draws_the_card():
    module = make()
    module.render_template = lambda name, **context: render(**context)
    html = await module.render()
    assert 'class="ev__arc"' in html and "7,4" in html and "Laddar · 12,3 kWh" in html
    assert "Tibber · " in html and "ev__smart--on" in html and 'class="ev__line"' in html and "ev--grey" in html
    message = render(message="Når inte Home Assistant.")
    assert "module-message" in message and 'class="ev__gauge"' not in message


def test_the_operator_is_escaped():
    assert "<b>" not in render(power="1", arc="", operator="<b>x</b>", status=None, energy=None, smart=None,
                               curve=False, plugged=True, grey=True, max_kw="11")


def test_every_translation_has_the_same_keys():
    keys = [set(json.loads(p.read_text())) for p in (PACKAGE / "translations").glob("*.json")]
    assert all(k == keys[0] for k in keys)
