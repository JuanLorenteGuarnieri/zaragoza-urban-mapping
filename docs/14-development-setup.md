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

Open `apps/android/urban-capture/` in Android Studio. The project is configured
for compile/target SDK 35 and min SDK 26. The current app includes a Camera2 and
sensor capability probe, a UCP writer, and accelerometer/gyroscope logging.

No Gradle wrapper or Android SDK is bundled. Generate/use a Gradle wrapper from
the Gradle version compatible with the pinned Android Gradle Plugin, then build
on a machine with the Android SDK installed. The Android source was not
compiled in the repository-authoring environment, so successful Android Studio
build and Vivo Y33s field checks are explicit acceptance gates.

First on-device procedure:
1. Install the debug build and grant camera permission.
2. Generate/export `device_profile.json`.
3. Inspect camera IDs, timestamp source, supported JPEG/YUV sizes, sensor inventory and advertised minimum delays.
4. Compare advertised sensor delays with measured rates from a short IMU capture.
5. Do not select the largest advertised image stream until sustained capture, thermal behaviour and storage throughput are measured.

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
