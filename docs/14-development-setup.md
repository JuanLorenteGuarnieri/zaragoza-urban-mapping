# 14 — Development setup

## Workstation

Recommended:
- Windows 11 or Linux (Ubuntu LTS is a reasonable research baseline).
- CMake 3.20+ and a C++17 compiler.
- Python 3.10+; install `requirements-dev.txt` for JSON Schema validation and the geospatial dependencies used by the workstation tests.
- Git.
- PROJ development package (optional, enables the C++ CRS transformer; CMake detects it automatically). On Ubuntu, install `libproj-dev`; on Windows, install a compatible PROJ package and expose its CMake config package.
- NVIDIA driver/CUDA stack only when a selected reconstruction component requires it.
- PDAL, COLMAP and Blender installed as separately versioned tools for the workstation processing scripts. GDAL, Open3D/PCL remain optional future integrations.

Build and test C++:

```bash
cmake -S . -B build -DURBAN_BUILD_TESTS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

Run Python checks:

```bash
python -m pip install -r requirements-dev.txt
python scripts/validate_project.py
python -m unittest discover -s tests/python -v
```

## Android

Build without Android Studio using Gradle 8.13 and Android SDK 35:

```powershell
# Configure SDK location
$env:ANDROID_HOME = "C:\Android\sdk"
Set-Content apps\android\urban-capture\local.properties "sdk.dir=C:/Android/sdk"

# Build debug APK
cd apps\android\urban-capture
C:\Android\gradle-8.13\bin\gradle.bat assembleDebug --no-daemon

# Install on Vivo V2109
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

Alternatively open `apps/android/urban-capture/` in Android Studio. The project
is configured for compile/target SDK 35 and min SDK 26. The current app
includes a Camera2 and sensor capability probe, a UCP writer, and
accelerometer/gyroscope logging.

The Gradle wrapper scripts are included; the Gradle 8.13 distribution and
Android SDK are not vendored. Install compile SDK 35 and build-tools separately
if not already present. The v0.8.0 Android application was not rebuilt in the
current development environment because no Android SDK is configured and the
Gradle distribution could not be fetched. Build it locally, then run a
physical-device regression on the Vivo V2109.

First on-device procedure:
1. Install the debug build and grant camera permission.
2. Install the v0.8.0 build. The manifest declares
   `android.permission.HIGH_SAMPLING_RATE_SENSORS`, and the IMU recorder uses an
   explicit interval of at least 5,000 µs instead of requesting 0 µs with
   `SENSOR_DELAY_FASTEST`. This is a normal install-time permission, not a
   runtime dialog permission. See docs/25 and docs/27 if the old error persists.
3. Generate/export `device_profile.json`.
4. Inspect camera IDs, timestamp source, supported JPEG/YUV sizes, sensor inventory and advertised minimum delays.
5. Compare advertised sensor delays with measured rates from a short IMU capture.
6. Do not select the largest advertised image stream until sustained capture, thermal behaviour and storage throughput are measured.

## Data storage

Do not store raw city-scale datasets in Git. Suggested local layout (ignored by Git):

```text
data/
  third_party/pnoa/      # immutable original downloads
  raw/                   # original capture sessions
  derived/               # processing intermediates
  releases/              # accepted UrbanMap releases
  exports/               # GLB and mobile packages
```

Keep a second backup of original capture sessions and source data. Processing
intermediates should be reproducible from preserved inputs and parameters.
