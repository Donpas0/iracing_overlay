# Gridline

**Race overlays for iRacing.** Professional, RaceLab-style overlays: Standings, Relative, Inputs, Radar and Clock, with live iRating gain/loss prediction, a race history and OBS support.

## Overlays

**Standings** – leaderboard grouped by class: position, positions gained/lost, car number, driver, license (`2.6 | B`), iRating, predicted iRating change (±iR), last and best lap (fastest in class in purple), gap to the class leader. Long fields show the top of the class plus a window around you. Cars in the pits/garage keep their lap times (`PIT` / `GAR`).

**Relative** – cars ahead of and behind you on track with gaps in seconds, license, iRating and ±iR. Cars a lap ahead are red, lapped cars are blue.

Both have a session bar: **time left**, **lap X / Y**, **laps left** (estimated from the leader's pace in timed races), SOF / track temp / iR prediction and a progress line.

**Inputs** – throttle, brake and clutch trace (~5 s), bars in %, steering wheel rotating with your input and its angle in degrees, gear and speed, plus a live delta bar (green = gaining, red = losing) against the fastest lap of the current session (default), your best lap in this session or your optimal lap (Settings). Up to 60 fps.

**Radar** – your car in the middle, cars ahead/behind within 16 m and cars alongside (from the iRacing spotter). A car closer than 8 m or alongside lights up **yellow**. Transparent background, shows only when someone is close (optional). Up to 60 fps.

**Clock** – current time, date and session time remaining.

Relative and Radar are hidden in qualifying by default (switch in Settings).

## Getting the .exe

Every push builds `Gridline.exe` with GitHub Actions (**Actions → Build EXE → Artifacts**). No Python needed.
If Windows SmartScreen warns about an unknown publisher: **More info → Run anyway**.

Have Python? `build_exe.bat` builds the same file into `dist\`.

## Important: iRacing display mode

Overlays are not visible in **exclusive fullscreen**. Run iRacing in **borderless windowed** mode.

## Using it

1. Click **▶ Start Layouts** in the bottom bar.
2. Click **🔓 Edit** (or press **Ctrl+Shift+L** in game). Drag overlays with the mouse, resize them with the corner handle or mouse wheel. They snap to screen edges and to each other.
3. Click **🔒 Lock** (or press Ctrl+Shift+L again) – clicks go through to the game.

**Ctrl+Shift+H** hides/shows all overlays. **Reset positions** brings back the defaults.

Settings, overlay positions and race history are stored in `%APPDATA%\Gridline` – shared by every version of the .exe. Errors are logged to `Gridline.log` in the same folder.

## OBS (streaming / recording)

Open the **OBS / Stream** tab. In OBS add **Sources → + → Browser** and paste:
- `http://localhost:8186/stream` – all overlays in one source, positioned as on your screen (set the source size to your screen resolution),
- `http://localhost:8186/overlay/standings` (also `relative`, `inputs`, `radar`, `clock`) – a single overlay.

The background is transparent. Overlays are sent to OBS even when hidden on your screen. Enable **Allow LAN access** to use the URL from a second PC (replace `localhost` with this PC's IP).

## Recent races and licenses

A race is saved automatically when you take the checkered flag with the app running: track, car, series, SOF, finishing position, your best lap vs. session best, incidents and iRating change (predicted at the finish).
Click the license bar on **Main** (or ✎ Edit) to enter all your licenses once; Gridline then keeps each one up to date automatically whenever you drive a session in that category. (Fetching them online needs an iRacing Data API OAuth client ID, and iRacing has paused issuing new ones.)

## Telemetry analysis

The app records your car at 60 Hz in the background (speed, throttle, brake, clutch, steering, gear, RPM, g-forces, heading) and saves every completed lap to `%APPDATA%\Gridline\telemetry`. Laps with an off-track or pit-road moment are marked invalid.

**Telemetry tab:** pick a session, click a lap to compare it (B, orange) with the reference lap (A, cyan – the best valid lap by default, double-click another lap to change it).
- Charts vs distance: time delta, speed, throttle %, brake %, steering angle, gear. Hover to see exact values.
- Track map coloured by where lap B gains (green) or loses (red) time.
- Corner table: braking point, max brake %, minimum speed, average throttle in the corner, exit speed and time gained/lost per corner.

With no recorded sessions yet, a demo session is shown. Recording can be turned off in Settings.

## How the iRating prediction works

iRacing does not publish its formula. The app uses the community formula (the same one RaceLab and others use): win probabilities for every pair of drivers in the class based on `1600 / ln 2`, summed into an expected score, then `(drivers beaten − expected − fudge) × 200 / starters`. Calculated per class from live positions; usually within a few points of the real result. Races only.

## Files

| file | what it does |
|---|---|
| `main.py` | control panel, main loop, settings |
| `overlays.py` | overlay window base, Standings and Relative |
| `widgets.py` | Inputs, Radar, Clock |
| `render.py` | anti-aliased drawing (Pillow) and per-pixel transparent windows |
| `telemetry.py` | iRacing telemetry (pyirsdk) and demo mode |
| `irating.py` | iRating prediction and SOF |
| `history.py` | race history and licenses |
| `obs.py` | local server for OBS browser sources |


_Gridline is not affiliated with or endorsed by iRacing.com Motorsport Simulations._
