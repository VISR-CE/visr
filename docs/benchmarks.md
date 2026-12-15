# Performance benchmarks

We try to make these comparisons fair, but numbers or projects may be wrong or out of date. Corrections? Updates? A new port or build we should add? [Open an issue](https://github.com/VISR-CE/visr/issues/new?template=benchmark.yml)

Last measured: 2026-12-15.

The [results spreadsheet](https://docs.google.com/spreadsheets/d/1tuTJpOxUTbqgzOSDSW-nSvWKL8HkZMVucvNRUIee0t4) holds every number. The [interactive version](https://visr.gg/benchmarks.html) adds suites and a choice of builds. The methodology is at the bottom of this page.

## Results

Campaign suite, newest build of each port. Where that build has no numbers for one of a platform's charts, the port's newest build that has them is also shown; each chart draws the builds it has numbers for.

<!-- BEGIN CHARTS -->

### Mac

Measured on a Mac mini M6 with the matched-stock settings and a 2560×1920 drawable, the frame cap and vsync off. Bars show median CPU time and median GPU time per frame in milliseconds, CPU above GPU for each build. Lower is better. A build that reports only one of the two is drawn with that bar alone; builds that report neither are listed as not reported. A build with no uncapped run is drawn from its run tied to the display's refresh rate, with the display rate and its settings named in the table. The FPS view shows average fps.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 484
    plotReservedSpacePercent: 30
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: CPU and GPU Frame Time (ms), Mac mini M6"
    x-axis "Port and version" ["VISR 0.6.24", "OpenCE-macOS v1.0.2", "CoreCE 0.3.67", "Halo OG v0.7.1", "OpenH1 2565", "OpenCE for Mac (bitmoda) 0.3.1", "MeshCE 0.3.78"]
    y-axis "Milliseconds per frame" 0 --> 8
    bar [0, 0, 5.4, 0, 0, 0, 0]
    bar [5.6, 5.2, 3, 4.3, 5.8, 6.3, 2.4]
```

🟦 Median CPU time 🟨 Median GPU time

Lower is better.

[VISR 0.6.24](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.24) (build 20261203.1043, measured 2026-12-03; 5.57 ms median GPU time per rendered frame, 6.58 ms 90th-percentile GPU time per rendered frame); [OpenCE-macOS v1.0.2](https://github.com/channelramble/OpenCE-macOS/releases/tag/v1.0.2) (build 2, measured 2026-10-28; 5.17 ms median GPU time per rendered frame, 7.57 ms 90th-percentile GPU time per rendered frame); [CoreCE 0.3.67](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-67) (build 67, measured 2026-11-05; 5.43 ms median CPU time per frame, 2.96 ms median GPU time per rendered frame, 3.93 ms 90th-percentile GPU time per rendered frame); [Halo OG v0.7.1](https://github.com/pfista/halo-og/releases/tag/v0.7.1) (build 131.1, measured 2026-12-03; 4.29 ms median GPU time per rendered frame, 11.06 ms 90th-percentile GPU time per rendered frame); [OpenH1 2565](https://github.com/OpenH1/OpenH1/releases/tag/build-2565) (build 2565, measured 2026-12-08; 5.81 ms median GPU time per rendered frame, 6.23 ms 90th-percentile GPU time per rendered frame); [OpenCE for Mac (bitmoda) 0.3.1](https://github.com/bitmoda/MeshCE/releases/tag/opence-build-1) (build 1, measured 2026-12-04; 6.3 ms median GPU time per rendered frame, 7.06 ms 90th-percentile GPU time per rendered frame); [MeshCE 0.3.78](https://github.com/bitmoda/MeshCE/releases/tag/build-78) (build 78, measured 2026-12-04; 2.42 ms median GPU time per rendered frame, 3.42 ms 90th-percentile GPU time per rendered frame).

Not measured: [VISR 0.6.0](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0) (Not reported: this build reports neither CPU nor GPU time per frame.); [VISR 0.5.1](https://github.com/VISR-CE/visr/releases/tag/visr-v0.5.1) (Not reported: this build reports neither CPU nor GPU time per frame.); [CoreCE 0.3.75 build 75](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-75) (Not run on this device.); [CoreCE 0.3.63](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-63) (Not run on this device.); [CoreCE 0.3.0 build 51](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-51) (Not run on this device.); [Chupathingy v0.9.2c](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.9.2c) (The campaign suite has not been run for this build.); [Chupathingy v0.9.0 (OpenGL)](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.9.0) (Not reported: this build reports neither CPU nor GPU time per frame.); [Chupathingy v0.8.1d](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.8.1d) (Not run on this device.); [Chupathingy v0.8.0h](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.8.0h) (Not reported: this build reports neither CPU nor GPU time per frame.); [Halo OG v0.7.2](https://github.com/pfista/halo-og/releases/tag/v0.7.2) (The campaign suite has not been run for this build.); [OpenH1 build-1910](https://github.com/OpenH1/OpenH1/releases/tag/build-1910) (The timing trace held no frames for this window.); [OpenH1 build-1662](https://github.com/OpenH1/OpenH1/releases/tag/build-1662) (Not run on this device.); [OpenH1 build-1463](https://github.com/OpenH1/OpenH1/releases/tag/build-1463) (Not run on this device.); [Halo Content Evolved 156](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-156) (The campaign suite has not been run for this build.); [Halo Content Evolved 154](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-154) (The campaign suite has not been run for this build.); [Halo Content Evolved 152](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-152) (The app is locked to the display's refresh rate even with its frame cap and vsync off, so its uncapped speed cannot be measured on this display.); [Halo Content Evolved 144](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-144) (The app is locked to the display's refresh rate even with its frame cap and vsync off, so its uncapped speed cannot be measured on this display.).

#### Mac: frame rate

Measured on a Mac mini M6 with the frame cap and vsync off, the matched-stock settings and a 2560×1920 drawable. Uncapped frame rate in frames per second; a build with no uncapped run has no bar here. Bars show average fps; the table lists median and 90th-percentile GPU time per rendered frame.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 328
    plotReservedSpacePercent: 30
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: uncapped fps, Mac mini M6"
    x-axis "Port and version" ["VISR 0.6.24", "OpenCE-macOS v1.0.2", "CoreCE 0.3.67", "Chupathingy v0.9.0", "Halo OG v0.7.1", "OpenH1 2565", "OpenCE for Mac (bitmoda) 0.3.1", "MeshCE 0.3.78"]
    y-axis "Frames per second" 0 --> 800
    bar [504.5, 332.8, 260, 225.7, 93.9, 220.2, 82.8, 272.2]
```

🟦 Average fps

Higher is better.

[VISR 0.6.24](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.24) (build 20261203.1043, measured 2026-12-03; 5.57 ms median GPU time per rendered frame, 6.58 ms 90th-percentile GPU time per rendered frame); [OpenCE-macOS v1.0.2](https://github.com/channelramble/OpenCE-macOS/releases/tag/v1.0.2) (build 2, measured 2026-10-28; 5.17 ms median GPU time per rendered frame, 7.57 ms 90th-percentile GPU time per rendered frame); [CoreCE 0.3.67](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-67) (build 67, measured 2026-11-05; 2.96 ms median GPU time per rendered frame, 3.93 ms 90th-percentile GPU time per rendered frame); [Chupathingy v0.9.0 (OpenGL)](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.9.0) (build 0.9.0, measured 2026-11-07; GPU time was not captured for this run yet. It will be added when the run is repeated with GPU capture.); [Halo OG v0.7.1](https://github.com/pfista/halo-og/releases/tag/v0.7.1) (build 131.1, measured 2026-12-03; 4.29 ms median GPU time per rendered frame, 11.06 ms 90th-percentile GPU time per rendered frame); [OpenH1 2565](https://github.com/OpenH1/OpenH1/releases/tag/build-2565) (build 2565, measured 2026-12-08; 5.81 ms median GPU time per rendered frame, 6.23 ms 90th-percentile GPU time per rendered frame); [OpenCE for Mac (bitmoda) 0.3.1](https://github.com/bitmoda/MeshCE/releases/tag/opence-build-1) (build 1, measured 2026-12-04; 6.3 ms median GPU time per rendered frame, 7.06 ms 90th-percentile GPU time per rendered frame); [MeshCE 0.3.78](https://github.com/bitmoda/MeshCE/releases/tag/build-78) (build 78, measured 2026-12-04; 2.42 ms median GPU time per rendered frame, 3.42 ms 90th-percentile GPU time per rendered frame).

Not measured: [VISR 0.6.0](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0) (Only measured with the frame cap on, at another size or with other settings.); [VISR 0.5.1](https://github.com/VISR-CE/visr/releases/tag/visr-v0.5.1) (Only measured with the frame cap on, at another size or with other settings.); [CoreCE 0.3.75 build 75](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-75) (Not run on this device.); [CoreCE 0.3.63](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-63) (Not run on this device.); [CoreCE 0.3.0 build 51](https://github.com/mastercheese-dev/CoreCE/releases/tag/build-51) (Not run on this device.); [Chupathingy v0.9.2c](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.9.2c) (The campaign suite has not been run for this build.); [Chupathingy v0.8.1d](https://github.com/ChupathingyCE/chupathingyce/releases/tag/v0.8.1d) (Not run on this device.); [Halo OG v0.7.2](https://github.com/pfista/halo-og/releases/tag/v0.7.2) (The campaign suite has not been run for this build.); [OpenH1 build-1910](https://github.com/OpenH1/OpenH1/releases/tag/build-1910) (The timing trace held no frames for this window.); [OpenH1 build-1662](https://github.com/OpenH1/OpenH1/releases/tag/build-1662) (Not run on this device.); [OpenH1 build-1463](https://github.com/OpenH1/OpenH1/releases/tag/build-1463) (Not run on this device.); [Halo Content Evolved 156](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-156) (The campaign suite has not been run for this build.); [Halo Content Evolved 154](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-154) (The campaign suite has not been run for this build.); [Halo Content Evolved 152](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-152) (The app is locked to the display's refresh rate even with its frame cap and vsync off, so its uncapped speed cannot be measured on this display.); [Halo Content Evolved 144](https://github.com/Watanoge/halo-content-evolved/releases/tag/build-144) (The app is locked to the display's refresh rate even with its frame cap and vsync off, so its uncapped speed cannot be measured on this display.).

### iPhone and iPad

Measured on an iPad Pro (M1) from runs presented at the display rate. Bars show median CPU time and median GPU time per frame in milliseconds, CPU above GPU for each build, on an axis that ends at the frame budget at the display rate. Lower is better. A build that reports only one of the two is drawn with that bar alone; builds that report neither are listed as not reported. The FPS view shows average fps with the 1% low fps directly below it.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 373
    plotReservedSpacePercent: 30
    xAxis:
      labelFontSize: 11
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: CPU and GPU Frame Time (ms) against the 8.3 ms frame budget, iPad Pro (M1)"
    x-axis "Port and version" ["VISR 0.6.25", "Chupathingy (iOS/tvOS) v0.4.1 (pre-release)", "Beeman apple-v0.3.0", "HaloPad v0.3.18"]
    y-axis "Milliseconds per frame" 0 --> 8.3
    bar [3.1, 4.3, 5.3, 5.2]
    bar [6.1, 0, 0, 2.9]
```

🟦 Median CPU time 🟨 Median GPU time

Lower is better.

[VISR 0.6.25 (iPad Pro 12.9-inch (5th generation))](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (build 20261207.182038, measured 2026-12-09; 3.12 ms median CPU time per frame, 6.09 ms median GPU time per rendered frame; a10 not measured yet); [Chupathingy (iOS/tvOS) v0.4.1 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.4.1) (build 0.8.0h-dev d7fafc8, measured 2026-11-03; 4.27 ms median CPU time per frame; a10 not measured yet); [Beeman apple-v0.3.0](https://github.com/bmanturner/halo-ce-universal/releases/tag/apple-v0.3.0) (build unknown, measured 2026-11-08; 5.27 ms median CPU time per frame; a10 not measured yet); [HaloPad v0.3.18](https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.18) (build unknown, measured 2026-12-13; 5.17 ms median CPU time per frame, 2.91 ms median GPU time per rendered frame, 3.19 ms 90th-percentile GPU time per rendered frame; a10 not measured yet).

Not measured: [VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (Not run on this device.); [VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (Not run on this device.); [VISR 0.6.24](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.24) (Not run on this device.); [VISR 0.6.24](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.24) (Not run on this device.); [VISR 0.6.18 (iPad Pro 12.9-inch (5th generation))](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.18) (The campaign suite has not been run for this build.); [VISR 0.6.13](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.13) (Not run on this device.); [VISR 0.6.5](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.5) (Not run on this device.); [VISR 0.6.0](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0) (Not reported: this build reports neither CPU nor GPU time per frame.); [Chupathingy (iOS/tvOS) v0.5.0 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.5.0) (Not reported: this build reports neither CPU nor GPU time per frame.); Chupathingy (iOS/tvOS) v0.9.2c (Not reported: this build reports neither CPU nor GPU time per frame.); Chupathingy (iOS/tvOS) v0.9.2b (Not reported: this build reports neither CPU nor GPU time per frame.); [Chupathingy (iOS/tvOS) v0.2.0 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.2.0) (Not reported: this build reports neither CPU nor GPU time per frame.); [117-vision b25332ef9](https://github.com/zschwendi/117-vision/commit/b25332ef9) (Not reported: this build reports neither CPU nor GPU time per frame.); [HaloPad v0.3.12](https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.12) (Not run on this device yet.); [SnailBBQ v0.2.118-beta](https://github.com/SnailBBQ/Halo-CE-IOS/releases/tag/v0.2.118-beta) (Not run on this device yet.).

#### iPhone and iPad: frame rate

Measured on an iPad Pro (M1) from runs presented at the display rate. Frame rate in frames per second; a missed frame shows here even when the work per frame above is low. Bars show average fps and 1% low fps (the slowest 1% of frames); the table lists the share of frames that arrive on time, within 5% of the display interval.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 380
    plotReservedSpacePercent: 30
    xAxis:
      labelFontSize: 11
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: fps at display rate, iPad Pro (M1)"
    x-axis "Port and version" ["VISR 0.6.25", "Chupathingy (iOS/tvOS) v0.4.1 (pre-release)", "117-vision b25332ef9", "Beeman apple-v0.3.0", "HaloPad v0.3.18"]
    y-axis "Frames per second" 0 --> 200
    bar [120.2, 119.9, 23.9, 106.9, 119.5]
    bar [104.6, 107.6, 21.6, 66.6, 119.5]
```

🟦 Average fps 🟨 1% low fps

Higher is better.

[VISR 0.6.25 (iPad Pro 12.9-inch (5th generation))](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (build 20261207.182038, measured 2026-12-09; 100% of frames on time; a10 not measured yet); [Chupathingy (iOS/tvOS) v0.4.1 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.4.1) (build 0.8.0h-dev d7fafc8, measured 2026-11-03; 95.9% of frames on time; a10 not measured yet); [117-vision b25332ef9](https://github.com/zschwendi/117-vision/commit/b25332ef9) (build 130, measured 2026-10-29; no on-time share reported; a10 not measured yet); [Beeman apple-v0.3.0](https://github.com/bmanturner/halo-ce-universal/releases/tag/apple-v0.3.0) (build unknown, measured 2026-11-08; no on-time share reported); [HaloPad v0.3.18](https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.18) (build unknown, measured 2026-12-13; 99.9% of frames on time; a10 not measured yet).

Not measured: [VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (Not run on this device.); [VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (Not run on this device.); [VISR 0.6.24](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.24) (Not run on this device.); [VISR 0.6.24](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.24) (Not run on this device.); [VISR 0.6.18 (iPad Pro 12.9-inch (5th generation))](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.18) (The campaign suite has not been run for this build.); [VISR 0.6.13](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.13) (Not run on this device.); [VISR 0.6.5](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.5) (Not run on this device.); [Chupathingy (iOS/tvOS) v0.5.0 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.5.0) (Only measured with other frame-rate or quality settings.); Chupathingy (iOS/tvOS) v0.9.2c (Only measured with other frame-rate or quality settings.); Chupathingy (iOS/tvOS) v0.9.2b (Only measured with other frame-rate or quality settings.); [HaloPad v0.3.12](https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.12) (Not run on this device yet.); [SnailBBQ v0.2.118-beta](https://github.com/SnailBBQ/Halo-CE-IOS/releases/tag/v0.2.118-beta) (Not run on this device yet.).

### Apple TV

Measured on an Apple TV 4K (3rd generation) from runs presented at the frame caps of its profile: 60 fps in play, 30 fps in cutscenes. Bars show median CPU time and median GPU time per frame in milliseconds, CPU above GPU for each build, on an axis that ends at the frame budget at the profile's frame cap. Lower is better. A build that reports only one of the two is drawn with that bar alone; builds that report neither are listed as not reported. The FPS view shows average fps with the 1% low fps directly below it.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 260
    plotReservedSpacePercent: 30
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: CPU and GPU Frame Time (ms) against the 16.7 ms frame budget, Apple TV 4K"
    x-axis "Port and version" ["VISR 0.6.25", "Beeman main e3abbd1"]
    y-axis "Milliseconds per frame" 0 --> 16.7
    bar [6.4, 8.4]
    bar [13.6, 0]
```

🟦 Median CPU time 🟨 Median GPU time

Lower is better.

[VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (build 20261208.060128, measured 2026-12-09; 6.37 ms median CPU time per frame, 13.59 ms median GPU time per rendered frame); Beeman main e3abbd1 (build unknown, measured 2026-11-05; 8.43 ms median CPU time per frame).

Not measured: [VISR 0.6.23](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.23) (Not run on this device.); [VISR 0.6.18](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.18) (The campaign suite has not been run for this build.); [VISR 0.6.16](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.16) (The campaign suite has not been run for this build.); [VISR 0.6.3](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.3) (Not run on this device.); [VISR 0.6.0](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0) (Not run on this device.); VISR 0.6.1 (Not run on this device.); [117-vision b25332ef9](https://github.com/zschwendi/117-vision/commit/b25332ef9) (The project has no tvOS app target: its Xcode project and sources build only for iPhone, iPad and Mac, so there is nothing to build or install on an Apple TV.); [HaloPad v0.3.17](https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.17) (The project has no tvOS app target: its Xcode project and sources build only for iPhone, iPad and Mac, so there is nothing to build or install on an Apple TV.); Chupathingy (iOS/tvOS) v0.5.0 (pre-release) (The tvOS app cannot be built from the source as its own instructions describe: the build stops with a compile error, because the game's networking code includes a macOS-only CoreGraphics header that the tvOS SDK does not have.); Chupathingy (iOS/tvOS) v0.9.2c (The Apple TV app, built from the project's source with the steps in its README (version 0.9.2c, build 12), starts and shows its launcher screen, and the game loads a map, but it cannot make a window: its log says "SDL_CreateWindow failed: OpenGL support is either not configured in SDL or not available in current SDL video driver (uikit) or platform" and "renderer=none", so the game is never drawn. Tested on December 7, 2026 on the Apple TV 4K with tvOS 27.2.1.); Chupathingy (iOS/tvOS) v0.9.2b (The Apple TV app, built from the project's source with the steps in its README (version 0.3.0), starts and shows its launcher screen, and the game loads a map, but it cannot make a window: its log says "SDL_CreateWindow failed: OpenGL support is either not configured in SDL or not available in current SDL video driver (uikit) or platform" and "renderer=none", so the game is never drawn. Tested on December 1, 2026 on the Apple TV 4K with tvOS 27.2.1.); Chupathingy (iOS/tvOS) release-0.9.0 d9068ec6f (The tvOS app cannot be built from the source as its own instructions describe: the build stops with a compile error, because the game's networking code includes a macOS-only CoreGraphics header that the tvOS SDK does not have.); [Chupathingy (iOS/tvOS) v0.4.1 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.4.1) (The release's tvOS app starts and loads a level but cannot draw: its window creation fails on tvOS (SDL reports that OpenGL support is not available in the uikit video driver) and the engine runs without a window, so no frame is ever presented and frame time cannot be measured.).

#### Apple TV: frame rate

Measured on an Apple TV 4K (3rd generation) from runs presented at the frame caps of its profile: 60 fps in play, 30 fps in cutscenes. Frame rate in frames per second; a missed frame shows here even when the work per frame above is low. Bars show average fps and 1% low fps (the slowest 1% of frames); the table lists the share of frames that arrive on time, within 5% of the display interval.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 260
    plotReservedSpacePercent: 30
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: fps at the profile's frame cap, Apple TV 4K"
    x-axis "Port and version" ["VISR 0.6.25", "Beeman main e3abbd1"]
    y-axis "Frames per second" 0 --> 80
    bar [59.8, 59.7]
    bar [58.8, 48.6]
```

🟦 Average fps 🟨 1% low fps

Higher is better.

[VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (build 20261208.060128, measured 2026-12-09; 100% of frames on time); Beeman main e3abbd1 (build unknown, measured 2026-11-05; 53.5% of frames on time).

Not measured: [VISR 0.6.23](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.23) (Not run on this device.); [VISR 0.6.18](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.18) (The campaign suite has not been run for this build.); [VISR 0.6.16](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.16) (The campaign suite has not been run for this build.); [VISR 0.6.3](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.3) (Not run on this device.); [VISR 0.6.0](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0) (Not run on this device.); VISR 0.6.1 (Not run on this device.); [117-vision b25332ef9](https://github.com/zschwendi/117-vision/commit/b25332ef9) (The project has no tvOS app target: its Xcode project and sources build only for iPhone, iPad and Mac, so there is nothing to build or install on an Apple TV.); [HaloPad v0.3.17](https://github.com/chrissotraidis/projectreach/releases/tag/v0.3.17) (The project has no tvOS app target: its Xcode project and sources build only for iPhone, iPad and Mac, so there is nothing to build or install on an Apple TV.); Chupathingy (iOS/tvOS) v0.5.0 (pre-release) (The tvOS app cannot be built from the source as its own instructions describe: the build stops with a compile error, because the game's networking code includes a macOS-only CoreGraphics header that the tvOS SDK does not have.); Chupathingy (iOS/tvOS) v0.9.2c (The Apple TV app, built from the project's source with the steps in its README (version 0.9.2c, build 12), starts and shows its launcher screen, and the game loads a map, but it cannot make a window: its log says "SDL_CreateWindow failed: OpenGL support is either not configured in SDL or not available in current SDL video driver (uikit) or platform" and "renderer=none", so the game is never drawn. Tested on December 7, 2026 on the Apple TV 4K with tvOS 27.2.1.); Chupathingy (iOS/tvOS) v0.9.2b (The Apple TV app, built from the project's source with the steps in its README (version 0.3.0), starts and shows its launcher screen, and the game loads a map, but it cannot make a window: its log says "SDL_CreateWindow failed: OpenGL support is either not configured in SDL or not available in current SDL video driver (uikit) or platform" and "renderer=none", so the game is never drawn. Tested on December 1, 2026 on the Apple TV 4K with tvOS 27.2.1.); Chupathingy (iOS/tvOS) release-0.9.0 d9068ec6f (The tvOS app cannot be built from the source as its own instructions describe: the build stops with a compile error, because the game's networking code includes a macOS-only CoreGraphics header that the tvOS SDK does not have.); [Chupathingy (iOS/tvOS) v0.4.1 (pre-release)](https://github.com/JizzyRivers/chupathingyce-ios/releases/tag/v0.4.1) (The release's tvOS app starts and loads a level but cannot draw: its window creation fails on tvOS (SDL reports that OpenGL support is not available in the uikit video driver) and the engine runs without a window, so no frame is ever presented and frame time cannot be measured.).

### Vision Pro

Measured on an M2 Vision Pro from runs presented at the display rate. Bars show median CPU time and median GPU time per frame in milliseconds, CPU above GPU for each build, on an axis that ends at the frame budget at the display rate. Lower is better. A build that reports only one of the two is drawn with that bar alone; builds that report neither are listed as not reported. The FPS view shows average fps with the 1% low fps directly below it.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 200
    plotReservedSpacePercent: 30
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: CPU and GPU Frame Time (ms) against the 11.1 ms frame budget, M2 Vision Pro"
    x-axis "" ["VISR 0.6.25"]
    y-axis "Milliseconds per frame" 0 --> 11.1
    bar [2.7]
    bar [5.7]
```

🟦 Median CPU time 🟨 Median GPU time

Lower is better.

[VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (build 20261212.140531, measured 2026-12-12; 2.68 ms median CPU time per frame, 5.7 ms median GPU time per rendered frame).

Not measured: [VISR 0.6.0](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.0) (Not reported: this build reports neither CPU nor GPU time per frame.); [117-vision b25332ef9](https://github.com/zschwendi/117-vision/commit/b25332ef9) (Not reported: this build reports neither CPU nor GPU time per frame.); [master-chef 1.0.3](https://github.com/mitchaiet/master-chef/releases/tag/v1.0.3) (Not reported: this build reports neither CPU nor GPU time per frame.).

#### Vision Pro: frame rate

Measured on an M2 Vision Pro from runs presented at the display rate. Frame rate in frames per second; a missed frame shows here even when the work per frame above is low. Bars show average fps, with the 1% low fps directly below it where the app reports one; the table lists 95th-percentile frame time and the share of frames on time, within 5% of the display interval, where reported.

```mermaid
---
config:
  xyChart:
    width: 520
    height: 276
    plotReservedSpacePercent: 30
  themeVariables:
    xyChart:
      plotColorPalette: "#1fa9d4, #ffc24d"
---
xychart-beta horizontal
    title "Campaign: fps at display rate, M2 Vision Pro"
    x-axis "" ["VISR 0.6.25", "117-vision b25332ef9", "master-chef 1.0.3"]
    y-axis "Frames per second" 0 --> 200
    bar [120.2, 21, 29.8]
    bar [107.6, 16.2, 0]
```

🟦 Average fps 🟨 1% low fps

Higher is better.

[VISR 0.6.25](https://github.com/VISR-CE/visr/releases/tag/visr-v0.6.25) (build 20261212.140531, measured 2026-12-12; 9.1 ms 95th-percentile frame time, 100% of frames on time; a10 not measured yet); [117-vision b25332ef9](https://github.com/zschwendi/117-vision/commit/b25332ef9) (build 130, measured 2026-10-29; no frame times reported; a10 not measured yet); [master-chef 1.0.3](https://github.com/mitchaiet/master-chef/releases/tag/v1.0.3) (build 103, measured 2026-10-27; no frame times reported).

<!-- END CHARTS -->

## Methodology

The snapshot holds 1051 measured windows for 14 ports on 4 platforms (Mac, iPhone/iPad, Apple TV, Vision Pro). Each window's value is the mean over its valid rounds. A bar is the geometric mean of the windows' average presentation rates, drawn beside the geometric mean of their 1% low rates (1000 divided by the 99th percentile interval). When a build was measured on several dates, the newest set is charted. Sets with fewer than three rounds, and targets that could not run, stay in the spreadsheet with their status. On-time share uses the recorded display rate with a 5% interval tolerance, is omitted for uncapped rows and does not establish a display tier. The methods measure different events and are not ranked against one another. Only released builds are shown. The spreadsheet's README tab describes each column.

A build's screenshots come from runs on the device shown for it, and a row without a frame from that device has none.

### Timing by platform

- **Mac** (M4 Mac mini, M6 Mac mini; frame cap on and uncapped): Metal's per-frame timing: `metalperftrace` on-glass drawable intervals for the app's process. Ports: VISR, OpenCE-macOS, CoreCE, Halo OG, MeshCE, Halo Content Evolved, OpenCE for Mac (bitmoda), OpenH1.
- **Mac** (M4 Mac mini, M6 Mac mini; uncapped, vsync off): The OpenGL frame swap, timestamped by a shim in the app's process (`flushBuffer` / `CGLFlushDrawable`), for a port that `metalperftrace` does not see. GPU time per frame is not available for these ports (OpenGL). Ports: Chupathingy.
- **Mac** (M4 Mac mini, M6 Mac mini; uncapped, vsync off): Instruments Metal System Trace recorded over the network; each frame's time is a row of the `displayed-surfaces-interval` table. Against VISR's own frame log over the same window, average rate and p95/p99 agree within 1%. Ports: OpenH1.
- **iPhone/iPad** (A10X iPad Pro, A14 iPad Air, A14 iPhone 12 Pro, A18 Pro iPhone 16 Pro, A19 Pro iPhone 17 Pro, A20 Pro iPhone Duo, M1 iPad Pro; frame cap on): Instruments Metal System Trace recorded over the network; each frame's time is a row of the `displayed-surfaces-interval` table. Against VISR's own frame log over the same window, average rate and p95/p99 agree within 1%. Ports: VISR, Beeman, Chupathingy (iOS/tvOS).
- **iPhone/iPad** (A10X iPad Pro, A14 iPad Air, A14 iPhone 12 Pro, A18 Pro iPhone 16 Pro, A19 Pro iPhone 17 Pro, A20 Pro iPhone Duo, M1 iPad Pro; frame cap on): The phone's on-device Metal performance trace, read with `metalperftrace`: each frame's presented interval and GPU time, used where Instruments Metal System Trace cannot record a full window. Against Instruments Metal System Trace on an iPad Pro, average rate agreed within 0.01 fps and GPU p90 within 2%. Ports: VISR, Beeman, HaloPad.
- **iPhone/iPad** (A10X iPad Pro, A14 iPad Air, A14 iPhone 12 Pro, A18 Pro iPhone 16 Pro, A19 Pro iPhone 17 Pro, A20 Pro iPhone Duo, M1 iPad Pro; frame cap on): The app's own benchmark report: VISR's report, or the telemetry of a port that has no timing tool, counted over the same warm-up and sampling window. Ports: 117-vision.
- **iPhone/iPad** (A10X iPad Pro, A14 iPad Air, A14 iPhone 12 Pro, A18 Pro iPhone 16 Pro, A19 Pro iPhone 17 Pro, A20 Pro iPhone Duo, M1 iPad Pro; frame cap on): Another method, named in the `method` column. Ports: Chupathingy (iOS/tvOS), Beeman, HaloPad, VISR.
- **Apple TV** (Apple TV 4K, Apple TV HD; frame cap on): Instruments Metal System Trace recorded over the network; each frame's time is a row of the `displayed-surfaces-interval` table. Against VISR's own frame log over the same window, average rate and p95/p99 agree within 1%. Ports: VISR.
- **Apple TV** (Apple TV 4K, Apple TV HD; frame cap on): Another method, named in the `method` column. Ports: VISR, Beeman.
- **Vision Pro** (Apple Vision Pro, M2 Vision Pro; frame cap on): The app's own benchmark report: VISR's report, or the telemetry of a port that has no timing tool, counted over the same warm-up and sampling window. Ports: master-chef, VISR, 117-vision.
- **Vision Pro** (Apple Vision Pro, M2 Vision Pro; frame cap on): Another method, named in the `method` column. Ports: VISR.

master-chef runs at a fixed 30 fps as shipped, below the 90 Hz display, so it has no uncapped rows.

iPhone/iPad, Apple TV, and Vision Pro charts use runs presented at the device's display rate or, where its profile sets a lower frame cap, at that cap, not an uncapped mode. Their on-time share (frames within 5% of the display interval) is in the spreadsheet, and a device that holds its display rate shows an average near that rate. The Mac chart uses the uncapped, matched-stock runs described below.

Where a build reports GPU or CPU time, a device section opens on the Frame Time view, the cost of a frame: median and 90th-percentile GPU time per rendered frame and median main-thread CPU time per frame, in milliseconds, on an axis that ends at the frame budget (1000 divided by the display rate or frame cap). Lower is better: less time per frame leaves more headroom before frames are missed and draws less power, which lengthens battery life and delays thermal throttling. GPU time on pipelined Metal can include time spent waiting for a drawable, so read it as a cost indicator. The FPS view shows frame rate and 1% low, since a missed frame still counts. A build that reports no GPU or CPU time is listed as not reported; a device section with no frame-cost data leads with frame rate and 1% low.

Halo OG's frame rate is limited by its CPU command submission, not by a frame cap: its uncapped settings are in force (the frame limit is 0 and vsync is off), its GPU is about half idle, and its rate does not change with the drawable size. It lacks several settings the other ports expose, among them shadow size, model LOD and field of view; its rows use its defaults.

### Uncapped charts

Uncapped charts show average fps and GPU time per rendered frame, not 1% low rates. When a game renders faster than the display refreshes, macOS hands drawables to the window server in bursts, so the on-glass intervals record when the window server latches drawables rather than the frames a player sees; VISR's intervals alternate between about 0 ms and about 5 ms. Percentiles of those intervals, the 1% low included, describe that latching. The average counts frames shown per second and is not affected. GPU time per rendered frame comes from the same Metal trace. A game that renders several frames for each frame it shows has all of their GPU time added to the next shown frame, so each shown interval's GPU time is split by its command buffers, one per rendered frame, and reported as the median and the 90th percentile over rendered frames. Capped and device charts keep the 1% low and add the share of frames that arrive on time. The spreadsheet keeps every column.

### Suites

- **Campaign:** the openings of c10 (343 Guilty Spark) and b30 (The Silent Cartographer). One player, no input, default enemies. Each window warms up for 15 seconds after player readiness, takes a five-second background CPU baseline, then samples for 60 seconds. Three rounds per set. A set with fewer than three valid rounds is marked incomplete. Earlier sets used the a10 opening and a b30 window 90 seconds later (`b30 +90 s`); those rows stay in the spreadsheet. Measured on 13 ports: VISR, OpenCE-macOS, CoreCE, master-chef, Beeman, Chupathingy (iOS/tvOS), Chupathingy, Halo OG, 117-vision, HaloPad, OpenH1, MeshCE, OpenCE for Mac (bitmoda).
- **Combat:** the player is made deathless and placed in a battle from the game console: the a50 hangar (`switch_bsp`, `object_teleport`, `ai_place` for the Covenant floors and the Marines, `ai_magically_see_encounter` and `ai_magically_see_players` so the sides engage at once) and Exterior A of b40 (the same commands), each sampled for 60 seconds after a 15-second warm-up, plus the b30 bot window: the scripted bot player for 1,800 game ticks (60 seconds of game time) from tick 900. Battles and the bot window are equivalent workloads, not replays: the AI's outcome differs by a few actors between runs, so each round's end counts (`ai_living_count`, player health, ticks) are kept in the `fingerprint` column and a round outside the other rounds' range is flagged in `notes`. A round is rejected when an encounter was not placed, the game reloaded a checkpoint, or the bot did not cover its ticks or throw a grenade. A port with no unattended console shows the status `not_measured`. Measured on 12 ports: VISR, OpenCE-macOS, CoreCE, Chupathingy, Halo OG, Beeman, HaloPad, OpenH1, Chupathingy (iOS/tvOS), MeshCE, Halo Content Evolved, OpenCE for Mac (bitmoda).
- **Cutscenes:** two whole in-engine cutscenes called from the console, `x70_bridge` on d40 and `cutscene_rescue` on a50, sampled from the call to the script's `print`. Their length is set by the game's ticks, so it is the same on every port. A round is rejected when the print does not arrive within 1.5 times the expected length or the sample covers less than 95% of it. Measured on 10 ports: VISR, OpenCE-macOS, CoreCE, Chupathingy, Halo OG, HaloPad, Chupathingy (iOS/tvOS), Beeman, Halo Content Evolved, OpenH1.
- **Multiplayer:** a hosted Slayer match on Chill Out and one on Blood Gulch, each a sampling window; the suite value is the mean over both maps' windows. One local player, driven by the scripted bot input, hosts and starts the match with no other humans. Bot input is paced from the wall clock, so runs on different ports, and repeated runs on one port, play equivalent workloads, not identical replays. Measured on 8 ports: VISR, OpenCE-macOS, CoreCE, Chupathingy, MeshCE, Halo OG, OpenCE for Mac (bitmoda), OpenH1.
- **Split-screen co-op:** local split-screen campaign co-op on one device, two players. Enemy scaling is set explicitly to static 1x on every port that has the option: VISR sets `debug.enemy_multiplier = 1`, and OpenCE-macOS and CoreCE set their enemies-per-player scaling to static 1x. A port without the option runs its own fixed behavior, and its notes column in the spreadsheet says so. A port without split screen shows "Does not support split screen" and the status `not_supported`; that differs from "not measured", which means the suite has not been run for the build. Measured on 4 ports: VISR, Chupathingy, Halo OG, OpenCE for Mac (bitmoda).
- **Overall:** per build, the geometric mean of the suites' average rates and the geometric mean of their 1% low rates, each suite weighted equally, so every suite counts the same whatever its frame-rate scale. Each chart averages the same suites for every build drawn in it, so its bars stay comparable; the caption names them. It picks the set of at least two suites that the most builds have measured, falling back to a port's older version when the newest lacks one. A build without every suite in the set is tagged "not enough data for overall score" and named in the caption. Ticking or unticking a build can change which suites a chart covers.

Mac charts use a 2560×1920 drawable (a 1280×960-point window at 2×), where the ports' frame times separate; 1280×960 rows stay in the spreadsheet. Device sets run the same windows through a hosted one-player game, with the console commands held until the level runs. Their `cpu_p50_ms` column is VISR's own median frame CPU time, which shows the work a window adds on a device where the CPU matters.

A round is rejected when the outside-process CPU average rises more than half a core above the baseline taken before the window. Each round allows three attempts. Rejected attempts appear in the spreadsheet with the status `rejected` and their reason. This snapshot has 0 rejected attempts.

Suite definitions and the harness are in [`tools/perf_compare`](https://github.com/VISR-CE/visr/blob/main/tools/perf_compare) ([`adapters.py`](https://github.com/VISR-CE/visr/blob/main/tools/perf_compare/adapters.py), [`refresh.py`](https://github.com/VISR-CE/visr/blob/main/tools/perf_compare/refresh.py)).

Background CPU is sampled for five seconds immediately before each native sampling window. Runs are rejected when average outside-process CPU rises more than half a core above that baseline. Steady background work remains active and may affect these estimates. Each round allows up to three attempts; rejected attempts do not enter the ranges.

Opening runs use a10 and b30 with no input: 15 seconds of warm-up after player readiness, a five-second background CPU baseline, then 60 seconds of sampling. Opening cinematics are included. Native apps use 1280×960 drawables on a 60 Hz display with interpolation. Capped rows request a 60 fps cap and keep each app's other graphics defaults. These runs do not establish combat performance or identical image quality. Player readiness does not align cinematic clocks, so opening sequences can have phase offsets between apps.

Uncapped runs request `display.frame_rate = "unlimited"` in VISR, `display.max_fps = -1` in OpenCE-macOS, and `display.frame_limit = 0` in CoreCE, with `display.vsync = false` and interpolation enabled in each. The `frame_mode` and `delay_s` columns of the spreadsheet identify each mode and extra delay after warm-up (0 s is the opening window). The 60 Hz display still limits visible refreshes; presentation intervals do not establish simulation speed or unique displayed frames. Above-refresh trace rates have unverified physical meaning and are not verified submission throughput. The same elapsed window does not prove identical gameplay. Each launch uses fresh isolated data/save folders; OS and driver caches are not reset or equalized.

The matched-stock preset disables antialiasing, replacement HUD/text, and first-person legs in each native app, and each uses direct camera and 128-pixel shadow maps. VISR also uses automatic model LOD, the Xbox-size effect buffer, 1× anisotropic filtering, no replacement textures, and no first-person body. OpenCE-macOS uses native resolution scaling, stock world/weapon FOV, and disables optional per-pixel lighting, weapon shields, and shield glow. CoreCE uses the same options as OpenCE-macOS and `model_detail = "stock"`. Other defaults remain unchanged. VISR uses native Metal and compressed GPU textures; OpenCE-macOS uses ANGLE over Metal. These runs could not verify the other ports' internal filtering, LOD, effect-buffer, or texture-storage policy, so identical image quality remains unverified. Weapon framing and texture filtering still differ visibly. Capped rows keep each app's graphics defaults and are not quality-matched to the matched-stock rows.

Configuration references: [VISR settings](../port/ios/README.md), [OpenCE-macOS v1.0.2 settings](https://github.com/channelramble/OpenCE-macOS/blob/v1.0.2/port/linux/README.md#settings), [CoreCE graphics settings](https://github.com/mastercheese-dev/CoreCE/blob/cccbf6fcc/README.md#graphics).

The later b30 window adds 90 seconds after warm-up, reaching the beach encounter at about 110 seconds after player readiness once the CPU baseline is included. It samples 60 seconds with a stationary player and no input. Start/end screenshots qualify the camera location, but AI and combat state can vary between apps and rounds; this is not a deterministic combat replay.

CoreCE rows come from separate matrices run after the VISR and OpenCE-macOS matrices on the same hosts and dates, so they do not share round rotation with them. CoreCE reads the same maps from a copied folder, because its Mac host does not accept a linked maps folder.

Apple's metalperftrace records per-frame on-glass drawable intervals. CPU/GPU durations and aggregate FPS are excluded. Repeated image content is not detected.

A shim in the app's process timestamps each OpenGL frame swap (`flushBuffer` / `CGLFlushDrawable`) for ports that `metalperftrace` does not see. On two Metal ports its average rate matched `metalperftrace` to the digit. It reports no GPU time per frame.

Instruments Metal System Trace records the displayed-surfaces-interval table over the network: the time each frame is swapped onto the display. Repeated image content is not detected.

The on-device Metal performance trace records each presented frame's interval and GPU time, read with `metalperftrace`. It is used where Instruments Metal System Trace cannot record a full window. Against Instruments Metal System Trace on an iPad Pro, average rate agreed within 0.01 fps and GPU p90 within 2%. Repeated image content is not detected.

The app's own benchmark report counts the frames it presents; its intervals are the app's, not the display's.

These records use another method; their relationship to displayed pacing is unverified.
