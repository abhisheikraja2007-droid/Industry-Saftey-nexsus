# Telemetry Pipeline Results

- **Generator:** `data.synthetic.generator.generate_current_sensor_reading(zone)`
- **Ingestion:** `POST http://localhost:8000/api/sensor-data` (per-sensor payload: `sensor_id`, `sensor_type`, `location`, `zone`, `value`)
- **Correlation & Risk:** `correlation_engine.on_sensor_reading` -> `RiskGauge` updated to `19 / 100 (SAFE)`, `Zone-D` updated to `19`, `Hydrogen Sulfide` updated to `3.0 ppm (ZD: 3.0)`.
