# Salus RT310i for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/sezikua/ha-salus-rt310i/actions/workflows/validate.yml/badge.svg)](https://github.com/sezikua/ha-salus-rt310i/actions/workflows/validate.yml)

Custom integration for the **Salus RT310i** Wi-Fi thermostat. It talks to the same
Salus cloud (Arrayent) as the official *Salus RT310i* mobile app, so it can do what the app
does: read the room temperature, change the target, switch modes, edit the weekly schedule
and set a holiday.

> This project is not affiliated with or endorsed by Salus Controls.

## Features

- Sign in with the e-mail and password of the official app. Every thermostat linked to the
  account is discovered automatically: no device IDs or serial numbers to type in.
- **Climate entity** with heat (or cool) / off, target temperature 5–35 °C in 0.5 °C steps,
  and the current heating action.
- **Presets** that match the thermostat's modes:

  | Preset | Thermostat mode |
  |---|---|
  | Schedule | follows the weekly program |
  | Temporary override | target changed by hand until the next schedule period |
  | Manual | fixed target, schedule ignored |
  | Holiday | holds the frost protection temperature until the holiday ends |

- **Weekly schedule** with up to 6 periods per day, in the three layouts of the app:
  same every day, weekdays/weekend (5/2), or each day separately. The schedule is shown as an
  attribute of the climate entity and is written with the `salus_rt310i.set_schedule` action.
- **Holiday** with exact start and end dates (`salus_rt310i.set_holiday`).
- Sensors: room temperature, target temperature, frost protection temperature, radio signal
  strength (disabled by default).
- Binary sensors: heating relay, frost protection active, holiday, battery, online.
- After every change the integration asks the thermostat for a fresh report, so Home Assistant
  shows the state the device really has, not only what the cloud accepted.
- Re-authentication flow when the password changes; only an MD5 hash of the password is stored,
  which is what the Salus cloud expects.

## Requirements

- Home Assistant 2025.1 or newer.
- A Salus RT310i already set up in the official app (the integration does not pair new devices).
- The account must be on the EMEA Salus cloud (`sal-emea-p01-api.arrayent.com`), which is the
  one used by the RT310i app.

## Installation

### HACS (recommended)

1. In HACS open the menu (⋮) → **Custom repositories**.
2. Add `https://github.com/sezikua/ha-salus-rt310i` with category **Integration**.
3. Install **Salus RT310i** and restart Home Assistant.

### Manual

1. Copy `custom_components/salus_rt310i` into the `custom_components` folder of your
   Home Assistant configuration directory.
2. Restart Home Assistant.

## Configuration

1. **Settings → Devices & services → Add integration → Salus RT310i**.
2. Enter the e-mail and password of the Salus app.

The integration signs in, reads the account's user ID from the login answer and the list of
thermostats (device ID, serial number, device type) from the cloud. These identifiers are
different for every account, so they are never configured by hand and never stored in code.

### Options

| Option | Default | Description |
|---|---|---|
| Polling interval | 30 s | How often the cloud is read. |
| Return to the schedule when the next period starts | on | Ends a temporary override at the next schedule period, like the official app. |
| Length of the away (holiday) preset | 30 days | Duration used when the *Holiday* preset is selected. |

## Entities

For a thermostat called *My Home*:

| Entity | Description |
|---|---|
| `climate.my_home` | Thermostat |
| `sensor.my_home_room_temperature` | Room temperature (`unknown` when the probe reports an error, LO or HI) |
| `sensor.my_home_target_temperature` | Current target |
| `sensor.my_home_frost_protection_temperature` | Frost protection setpoint (diagnostic) |
| `sensor.my_home_signal_strength` | Radio signal, dBm (diagnostic, disabled) |
| `binary_sensor.my_home_heating` | Relay is on: the boiler is heating |
| `binary_sensor.my_home_frost_protection_active` | Heating because of frost protection or pre-heat |
| `binary_sensor.my_home_holiday` | Holiday mode is on |
| `binary_sensor.my_home_battery` | Battery problem (diagnostic) |
| `binary_sensor.my_home_online` | Thermostat is connected to the cloud (diagnostic) |

### Climate attributes

| Attribute | Example |
|---|---|
| `schedule_type` | `all`, `5_2` or `individual` |
| `schedule` | `{"monday": [{"time": "06:30", "temperature": 21.0}, ...], ...}` |
| `schedule_temperature` | temperature of the period in force now |
| `next_change`, `next_temperature` | next period start (thermostat time) and its temperature |
| `thermostat_time` | the thermostat's local clock |
| `frost_protection_temperature`, `manual_setpoint` | °C |
| `holiday`, `holiday_start`, `holiday_end` | holiday state and dates |
| `room_sensor` | `ok`, `error`, `low` or `high` |

## Behaviour

| You do in Home Assistant | Thermostat |
|---|---|
| Set temperature in *Schedule* | becomes *Temporary override* until the next period |
| Set temperature in *Manual* | new manual target |
| Set temperature when *Off* or on *Holiday* | refused: turn it on or cancel the holiday first |
| HVAC mode *Off* | thermostat off, only frost protection stays active |
| HVAC mode *Heat* from *Off* | back to the mode it had before |
| Preset *Schedule* | ends override, manual mode and off |
| Preset *Holiday* | holiday from now for the configured number of days |

The thermostat runs its schedule on its own clock: UTC plus the time zone set on the
device, with EU daylight saving time if enabled. The integration uses the same clock for
`next_change` and for ending temporary overrides.

## Actions

### `salus_rt310i.set_schedule`

Writes the whole week in one request. Each day takes 1 to 6 periods; a period starts at
`time` (minutes in steps of 10) and holds `temperature` (5–35 °C in steps of 0.5) until the
next period. Days you leave out keep their current periods. `schedule_type` defaults to the
current one.

Weekdays / weekend:

```yaml
action: salus_rt310i.set_schedule
target:
  entity_id: climate.my_home
data:
  schedule_type: "5_2"
  weekdays:
    - { time: "06:00", temperature: 21 }
    - { time: "08:30", temperature: 18 }
    - { time: "17:00", temperature: 21.5 }
    - { time: "22:30", temperature: 17 }
  weekend:
    - { time: "08:00", temperature: 21.5 }
    - { time: "23:00", temperature: 17 }
```

Same every day:

```yaml
action: salus_rt310i.set_schedule
target:
  entity_id: climate.my_home
data:
  schedule_type: all
  all_days:
    - { time: "06:30", temperature: 21 }
    - { time: "22:00", temperature: 17 }
```

Each day separately (only Friday changes here):

```yaml
action: salus_rt310i.set_schedule
target:
  entity_id: climate.my_home
data:
  schedule_type: individual
  friday:
    - { time: "06:00", temperature: 21 }
    - { time: "23:30", temperature: 17 }
```

The cloud waits until the thermostat accepts a schedule, so this action can take around
30 seconds.

### `salus_rt310i.set_holiday`

```yaml
action: salus_rt310i.set_holiday
target:
  entity_id: climate.my_home
data:
  start: "2026-12-24 10:00:00"   # optional, defaults to now
  end: "2027-01-02 18:00:00"
```

Times are the thermostat's local time.

### `salus_rt310i.cancel_holiday`, `salus_rt310i.resume_schedule`

Take only a target. `resume_schedule` ends a temporary override, manual mode or off.

## Automation example

Lower the temperature when everyone leaves, and go back to the schedule on return:

```yaml
automation:
  - alias: Heating eco when away
    triggers:
      - trigger: state
        entity_id: zone.home
        to: "0"
        for: "00:15:00"
    actions:
      - action: climate.set_temperature
        target:
          entity_id: climate.my_home
        data:
          temperature: 17
  - alias: Heating back to schedule
    triggers:
      - trigger: numeric_state
        entity_id: zone.home
        above: 0
    actions:
      - action: salus_rt310i.resume_schedule
        target:
          entity_id: climate.my_home
```

## How it works

The RT310i has no local API. The thermostat syncs a set of attributes with the Salus cloud,
and the app reads and writes them:

- Login: `POST /acc/applications/SalusService/sessions` with the e-mail and the MD5 of the
  password; the answer carries a security token and the user ID.
- `getDeviceList` lists the account's thermostats; `getDeviceAttributesWithValues` reads the
  state; `setMultiDeviceAttributes2` writes it.
- Temperatures are integers in hundredths of a degree (`2150` = 21.5 °C). Key attributes:
  `A84` room temperature, `A85` target, `A86` schedule type, `A87` relay, `A88` temporary
  override, `A89` off, `A92` manual, `A00`–`A06` schedule Monday–Sunday, `S09` frost
  temperature, `S10`–`S12` holiday.
- A write first lands in the cloud. Writing `F=1` asks the thermostat for a fast report; a
  room temperature report newer than that write confirms the change, then `F=0` is written.

## Troubleshooting

- **Invalid authentication**: check the login in the official app. Accounts must be activated
  by e-mail.
- **Changes appear late**: the thermostat syncs every few seconds when asked and less often
  otherwise. The state is confirmed in the background after each change.
- **Debug logging**:

  ```yaml
  logger:
    logs:
      custom_components.salus_rt310i: debug
  ```

## Limitations

- Cloud only: no control without internet access.
- The server keeps no temperature history; Home Assistant's recorder does that.
- Manual mode, off, holiday and schedules with fewer than six periods follow the official app's
  code but have been tested less than the schedule mode and temperature changes.
- If Home Assistant is down when a schedule period starts, a temporary override is not ended
  automatically for that period.

## License

MIT
