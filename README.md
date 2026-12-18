# SolarBridge

Local-only Modbus TCP monitoring for hybrid solar inverters in Home Assistant. No vendor cloud, account, API key, or YAML configuration is required.

> [!WARNING]
> **Only Deye SUN-6K-SG05LP1-EU-SM2-P has been validated.** Every other model or profile is community-contributed and unverified. Register maps differ even between similarly named inverters; verify values before relying on them. See [supported hardware](SUPPORTED_HARDWARE.md).

SolarBridge is read-only. Write support is deliberately excluded from v1: incorrect register writes can alter safety-critical settings or damage equipment.

## Features

- UI config and options flows accepting IP addresses and hostnames
- Home Assistant-managed persistent Modbus connections shared safely across integrations and unit IDs
- Lazy connection and reconnection, serialized asynchronous access, and exponential reconnect backoff without presenting last-known data as a successful fresh read
- Profile-declared fast and slow polling tiers (minimum fast interval: 1 second)
- Correct Home Assistant device/state classes, diagnostics, and stable `{entry_id}_{register_key}` unique IDs
- Versioned, schema-validated register profiles and immediate unavailability after a failed or backoff-deferred poll
- Multiple independent inverter config entries
- Automatic voltage/capacity battery-mode detection, mode-appropriate protection thresholds, and voltage-based time-of-use targets

## HACS installation

SolarBridge requires Home Assistant 2026.9.0 or newer.

1. Open **HACS → Integrations**.
2. Select **⋮ → Custom repositories**.
3. Add `https://github.com/harunmahfud/ha-solarbridge` with category **Integration**.
4. Install **SolarBridge**, restart Home Assistant, then use **Settings → Devices & services → Add integration → SolarBridge**.

Port `502` is the default for RS485-to-TCP gateways. Deye WiFi/LAN loggers commonly expose their proprietary connection on port `8899`; only use that port when the logger also provides raw Modbus TCP.

## Profile contract

Profiles live under `custom_components/solarbridge/profiles/v1/`. Each YAML file declares FC03/FC04 ranges and polling tiers plus every entity's address, type, scale, offset, word order, optional bitmask, unit, device/state class, tier, and display name. Filenames are persistent config-entry identifiers and are never renamed without migration support.

The SM2-P profile reads only `3–112`, `150–279`, and `312–319`, all within the FC03 125-register limit. It intentionally excludes split-phase/L2 entities and exposes register `0x00A6` as signed **AUX Port Power** and `0x00C3` as diagnostic **AUX Status Raw**.

The profile also reads the Li-BMS telemetry block at registers `312–319`. Register 183 is the inverter's battery-terminal voltage, while register 317 is the voltage reported by the BMS; small differences between them are expected. The BMS block was validated by direct FC03 reads from the supported SUN-6K-SG05LP1-EU-SM2-P.

Register `0x009A` (154) is exposed read-only as **Inverter Output Voltage** (`uint16`, 0.1 V), following maintained Deye/Sunsynk single-phase register maps. The existing `150–249` read already includes this register, so the entity adds no Modbus request. Physical comparison with the SUN-6K-SG05LP1-EU-SM2-P inverter display was not possible in automated validation; treat the value as model-specific and verify it before relying on it for diagnostics.

### Energy readings during reconnects

If lifetime load, grid import, battery charge and battery discharge all read zero
together, SolarBridge marks all 12 daily and lifetime energy sensors unavailable.
This prevents Home Assistant from counting a reconnect as a meter reset, even
when the inverter still reports solar production. Live power readings and normal
midnight resets are unaffected.

On a new or factory-reset inverter, energy readings may stay unavailable until
one of those four lifetime counters becomes nonzero.

### Battery capacity

**Battery capacity** (`battery_capacity`) is a read-only diagnostic sensor for
the inverter's configured battery capacity in **Ah**, not SOC, remaining charge,
or a measured usable-capacity estimate. It reads storage-inverter register
**204** (`uint16`, 1 Ah per count), already included in the `150–249` fast read,
so it adds no Modbus requests and works in both Voltage and Capacity modes.
The [Deye Modbus protocol V118](https://github.com/user-attachments/files/16597960/Deye.Modbus.protocol.V118.pdf#page=21),
page 21, lists “Batt Capacity,” range `0–2000`, unit `1 Ah`, and
“200 means 200AH.” Although the protocol marks the setting R/W, SolarBridge
only reads it. No percentage or energy conversion is applied. Verify it against
your inverter's configured value; this mapping has not been physically checked
on the supported inverter during automated testing.

### Battery control mode

Battery chemistry and control basis are separate inverter settings. SolarBridge
reads **Battery type** at register 200 (`0`: Lead-acid, `1`: Lithium) and
**Battery operation mode** at register 213 (`0`: Voltage, `1`: Capacity,
`2`: No battery). It never infers voltage mode from chemistry or BMS readings.

| Control basis | Live level | Shutdown / restart / low thresholds | Time-of-use targets |
| --- | --- | --- | --- |
| Voltage | `battery_voltage`, register 183, 0.01 V | `battery_shutdown_voltage`, `battery_restart_voltage`, `battery_low_voltage`, registers 220–222, 0.01 V | `tou_voltage_1`–`tou_voltage_6`, registers 262–267, 0.01 V |
| Capacity | `battery_soc`, register 184, % | `battery_shutdown_soc`, `battery_restart_soc`, `battery_low_soc`, registers 217–219, % | `tou_soc_1`–`tou_soc_6`, registers 268–273, % |

SOC and mode-specific thresholds/TOU entities become unavailable when their
control basis is inactive, unknown, or set to No battery. Mode changes take
effect on the next successful fast poll, together with freshly read TOU
targets. Battery-terminal voltage remains available as a physical measurement.
Both level entities include `battery_mode` and `battery_type` state attributes
for dashboards. All entity IDs and units stay stable: volts never replace the
value of a percentage entity, and no generic voltage-to-SOC curve is assumed.
The separate BMS entities remain literal BMS register readings, not a fallback
for a voltage-controlled battery's level.

These settings use registers already covered by the existing read ranges.
Definitions follow the original [Deye Modbus protocol
V118](https://github.com/user-attachments/files/16597960/Deye.Modbus.protocol.V118.pdf),
pages 21–24, cross-checked against the maintained
[SG0*LP1 mapping](https://github.com/davidrapan/ha-solarman/blob/main/custom_components/solarman/inverter_definitions/deye_hybrid.yaml).
Automated tests validate decoding and live mode changes, but these newly
exposed settings have not been compared with the physical inverter display;
verify them on your firmware before relying on them for diagnostics.

### External changes and Weather Shield

Operation mode, battery type, protection thresholds, and every TOU time, power,
SOC/voltage target and grid/generator charge flag are read on each configured
fast poll (10 seconds by default). The `250–279` TOU block now runs every fast
poll rather than once a minute; other slow telemetry remains on the 60-second
tier. Values reflect the last completed device read, not instantaneous changes
between polls. The existing addresses, scales, units, and entity IDs are unchanged.

Any failed or backoff-deferred poll marks entities unavailable immediately,
rather than displaying cached settings as current for three failed attempts.
Home Assistant omits battery mode/type attributes while those entities are unavailable.
Recovery and reload read the inverter again; nothing is restored or written back.

The [Deye Cloud App User Manual V2.2](https://eo.deyeinverter.com/deyeinverter/2026/10/14/DeyeCloudAppUserManual-cLdm.pdf),
section 6.3.3, describes Weather Shield overriding existing strategies and preset
values when severe weather is forecast. SolarBridge displays those changes just
like changes from the inverter panel, another integration, or an automation.
No verified local Weather Shield-active register is known for this profile.
High targets or enabled grid charging do not prove a storm override, so no
inferred active indicator is exposed. Check the Deye Cloud app for its actual
Weather Shield status, alerts, and command records.

To investigate a settings change, retain exact before/after values and timestamps.
In HA History/Logbook inspect Battery operation mode, Battery type, the applicable
voltage/SOC thresholds, and TOU time/target/grid-charge/generator-charge sensors
for all affected slots. Find their actual entity IDs on the integration device
page; entity names may have been customized. Check the owning integration of
any writable `number`, `select`, `switch`, or `time` entities, plus automation and
script traces near the change. SolarBridge itself creates only `sensor` entities
and registers no write services. Sensor history shows when a change was observed,
not who wrote it; correlate with cloud command logs and available HA context.

### Power sign semantics

SolarBridge exposes the profile's decoded and scaled register values without
normalizing or inverting their signs. For the validated
SUN-6K-SG05LP1-EU-SM2-P profile, use these semantics:

| Register / entity | Positive | Negative | Notes |
| --- | --- | --- | --- |
| 169 · Grid power | Importing from grid | Exporting to grid | Signed `int16`, W |
| 173 · Inverter power | Supplying AC output | Absorbing AC power | Signed `int16`, W; this is the L1/output register and does not identify whether the source is PV, battery, or grid |
| 178 · Load power | Load consumption | Not expected from the unsigned register | `uint16`, W |
| 186/187 · PV1/PV2 power | PV generation | Not expected from the unsigned registers | Separate string values; no aggregate PV value is calculated |
| 190 · Battery power | Discharging | Charging | Signed `int16`, W |
| 191 · Battery current | Discharging | Charging | Signed `int16`, scaled to A; follows the battery-power direction |

Maintained Deye mappings identify register 175 as aggregate inverter output
power, while this exact profile currently exposes register 173 as L1/output
power. The values matched on the validated single-phase unit during read-only
sampling, but that does not establish equivalence on every firmware or model.
Register 175 is therefore not silently substituted or exposed without further
model validation.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-test.txt
.venv/bin/pytest
.venv/bin/ruff check custom_components tests
```

Raw register payloads are available only at debug log level under `custom_components.solarbridge` / `tmodbus`. Download redacted diagnostics from the integration's device page when reporting a problem.

## Lineage

SolarBridge is a clean-room rewrite inspired by [comdif/ha-solarmodbus](https://github.com/comdif/ha-solarmodbus) and the corrected [harunmahfud/ha-solarmodbus](https://github.com/harunmahfud/ha-solarmodbus) fork. Register mapping references came from [StephanJoubert/solarman](https://github.com/StephanJoubert/solarman). Card design inspiration came from [heavenknows1978/hass-deyecloud](https://github.com/heavenknows1978/hass-deyecloud) and [harunmahfud/hass-deyecloud](https://github.com/harunmahfud/hass-deyecloud). Details and licenses are in [ATTRIBUTION.md](ATTRIBUTION.md).
