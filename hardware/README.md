# hardware — sensor rig and data collection

Repeatable sensor rig for the PalaySigla numerical multimodal model. Each sample
produces one CSV row and one tray image for
`machine_learning/palay_sensor_fusion/`.

## Bill of materials

| Item | Example part | Purpose |
|---|---|---|
| Microcontroller | ESP32 or Arduino Uno | Logging and serial/WiFi |
| Load cell | 200 g–1 kg + HX711 | 1000-grain weight, bulk density |
| Fixed cup | 100 mL | Bulk density |
| Moisture cell | Capacitive cell or commercial meter | Moisture content |
| Color sensor | TCS34725 or AS7341 | Husk L\*a\*b\* |
| White LED ring | Diffused 6500 K | Controlled illumination |
| Gas sensor | CCS811, SGP30, or MQ-135 | VOC/CO2 |
| Temp/RH sensor | SHT31 or DHT22 | Context and correction |
| Digital caliper | 0.01 mm | Length/width/thickness |
| Sample chamber | Dark box + sealed jar | Color and gas readings |

## Rig

1. Load-cell platform for the 100 mL cup and the 1,000-grain tray.
2. Dark chamber with the RGB sensor and white LED ring.
3. Sealed jar with the gas sensor and a small fan.
4. SHT31 mounted beside the sample.
5. ESP32 logs all channels to CSV over serial/WiFi.

Keep the sample ID with the image filename and the CSV row.

## Calibration

| Sensor | Method | Acceptance |
|---|---|---|
| Load cell | Tare, then calibration weights | ±0.05 g repeatability |
| Moisture | Oven-dry reference at 3 levels | Calibration R² ≥ 0.95 |
| Color | White and black references, fixed LED | ΔE repeatability < 2 |
| Gas | Clean-air baseline, sealed chamber | Baseline drift < 10% |
| Caliper | Gauge blocks or known pin | ±0.02 mm |

Record every calibration in `calibration/calibration_template.csv`.

## Collection protocol

1. Label the sample: `sample_id`, `session_id`, `bag_id`, variety, storage days.
2. Weigh 1,000 filled grains; repeat three times; record the mean.
3. Fill the 100 mL cup, weigh, and calculate bulk density.
4. Measure moisture with the calibrated cell.
5. Measure color three times in the dark chamber; average L\*a\*b\*.
6. Seal the sample in the gas jar; record baseline and the reading after
   equilibration.
7. Record temperature and RH.
8. Measure 100 grains with the caliper; record mean and standard deviation.
9. Capture one tray image with consistent lighting and a scale reference.
10. Record `captured_at` in UTC.

## CSV handoff

Use the exact schema in
`machine_learning/palay_sensor_fusion/README.md`. Put the CSV and images under:

```text
machine_learning/datasets/sensor_fusion/
├── samples.csv
└── images/
```

## Data quality gates

- Three replicates per sensor; CV within 5% for weight, 10% for color/gas.
- Moisture calibration R² ≥ 0.95.
- No training sample with a missing core sensor.
- Test sessions must be unseen.
- At least 10 test samples per variety.

## Safety

Moldy grain can produce dust and spores. Wear a mask and gloves, work in a
ventilated area, and do not consume any sample. Use naturally aged/spoiled
samples; inoculation is not required.

## Firmware

Keep firmware under `hardware/firmware/`. It must print one JSON object per
sample with the same field names as the CSV; the desktop tool can then write the
CSV without a second mapping layer.
