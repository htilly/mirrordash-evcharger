# EV Charger for MirrorDash

The car's charging on the mirror while it is plugged in: a gauge of the power now, the charger's status and
the session's energy, and a curve of the power since the car was plugged in. When the car isn't plugged in,
the card takes no space (or shows the idle charger, if you like).

![The charging card in the mirror's grey](screenshot.png)

The data comes from **Home Assistant**, so it works with any charger it knows: Easee, Zaptec, Wallbox,
go-e and others. The status texts are Easee's; another charger's status is shown as Home Assistant has it.

## Setting it up

1. In Home Assistant, make a long-lived access token: your profile → *Security* → *Long-lived access tokens*.
2. Add **EV Charger** on the mirror and fill in Home Assistant's address and the token. They are shared
   settings: a second card (a second charger) uses them too.
3. Fill in the charger's entities. Only **Plugged In** and **Power** are needed:

| Setting | An Easee charger's entity, for example |
|---|---|
| Plugged In | `binary_sensor.<charger>_plug` |
| Power (kW) | `sensor.<charger>_power` |
| Session Energy (kWh) | `sensor.<charger>_session_energy` |
| Status | `sensor.<charger>_status` |
| Smart Charging | `switch.<charger>_smart_charging` |
| Operator | any sensor whose state is a name, such as your electricity company |

4. Set **Charger's Maximum** to what the charger gives: 11 kW for three-phase 16 A, 22 kW for 32 A.

The token is sent in a header to Home Assistant only, never in an address or the log.

## Settings

| Setting | Default | |
|---|---|---|
| Home Assistant URL, Access Token | | Shared by every card of this module |
| Plugged In, Power | | Needed |
| Session Energy, Status, Smart Charging, Operator | | Each optional |
| Charger's Maximum | 11 kW | The gauge's full scale and the curve's top |
| Show | Only while the car is plugged in | Or always |
| Look | Mirror grey | Or Colour: green, orange near the maximum |
| Show the Curve | On | The power since the car was plugged in, a day at most |
| Update Interval | 15 s | |

## From MagicMirror

A port of a MagicMirror module, MMM-EVCharger, that drew the same gauge and curve on a canvas. Its
`entities` became one setting each, `maxKw` is *Charger's Maximum*, `host`/`port`/`token` are Home Assistant's
address and token, and `width` follows the card's width. Its green and orange are the *Colour* look; the
default is the mirror's grey.

## License

MIT
