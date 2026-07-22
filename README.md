# Mobotix-mover

Move a Mobotix Pan-Tilt (PT) camera from the command line — e.g. directly on a
Thor node (H00F). Give it the camera IP, user, and password, plus movement
parameters (preset / jog / compass direction / sweep).

The movement library is extracted from Bhupendra Raut's Sage plugin
`mobotix-scan` (https://github.com/waggle-sensor/plugin-mobotix-scan). It moves
the camera by POSTing URL-encoded **Pelco-D** protocol frames through the
camera's HTTP serial-passthrough endpoint. See **Mobotix-pan-tilt.md** for the
full technical writeup.

## Files
- `mobotix_pt.py`   — the movement library (`MobotixPT` class + `calculate_pt`).
                       Depends ONLY on `curl` + Python stdlib.
- `mobotix_move.py` — the command-line driver.
- `test_mobotix_pt.py` — unit tests for the direction math (Raut's own cases).
- `Mobotix-pan-tilt.md` — how Raut's panorama scan works, in detail.

## Requirements
- Python 3
- `curl` on PATH
- Network reachability to the camera (on H00F the PT camera is on the node LAN).

Nothing to pip install — the mover is deliberately dependency-free.

## Credentials
Prefer environment variables so the password never lands in your shell history
or the process list:

```bash
export CAMERA_IP=CAMERA_IP_HERE
export CAMERA_USER=admin
export CAMERA_PASSWORD='your-password'
```

…or pass `--ip / --user / --password` as flags (any position, before or after
the subcommand).

## Usage on H00F

```bash
# get the files onto the node (from this dir):
rsync -av ~/AI-projects/Mobotix-mover/ USER@your-node:~/Mobotix-mover/
ssh USER@your-node
cd ~/Mobotix-mover
export CAMERA_IP=CAMERA_IP_HERE CAMERA_USER=admin CAMERA_PASSWORD='...'

# ALWAYS dry-run first to see the exact Pelco-D frame without touching the cam:
python3 mobotix_move.py preset 5 --dry-run

# then for real:
python3 mobotix_move.py preset 5
```

## Commands

| Command | What it does | Example |
|---------|--------------|---------|
| `preset <id>` | Go to preset 1..32 | `mobotix_move.py preset 5` |
| `jog <dir>` | Move left/right/up/down for a duration, then stop | `mobotix_move.py jog right --speed 3 --duration 0.5` |
| `direction <name>` | Go to a compass+tilt position | `mobotix_move.py direction NEH --south 1` |
| `sweep` | Panorama-style: step + pause, N times | `mobotix_move.py sweep --start 1 --dir right --steps 10 --speed 2 --duration 0.4 --pause 1` |
| `stop` | Stop all movement | `mobotix_move.py stop` |
| `home` | Reset to home position | `mobotix_move.py home` |

Global flags (work in any position): `--ip --user --password --dry-run --debug`.

### The 32 presets
Presets tile the sky as **8 compass directions × 4 tilt planes**:
- directions: S, SW, W, NW, N, NE, E, SE
- tilt planes: **S**ky, **H**orizon, **B**ase, **G**round

So `direction NEH` = North-East-Horizon. `--south <preset>` tells the tool which
preset physically points south, and it rotates the mapping accordingly (default
`--south 1`).

### jog / sweep notes
- Speed is 1..5; movement AMOUNT is `speed × duration` (open-loop, timing-based —
  there is no position feedback). Tune per camera.
- `left` / `right` are the most useful for a horizontal panorama.
- `sweep` interleaves a jog step with a `--pause` at each stop; the pause is your
  window to capture a frame with a separate tool if you're building a panorama.

## Safety
- Use `--dry-run` to preview the exact Pelco-D frame(s) before sending.
- Every jog auto-stops after its duration; `stop` and `home` are always available.
- The Pelco-D camera address is hard-coded to `01` (as in Raut's original). If
  your PT unit uses another address, the frame bytes + checksums must change.

## Tests
```bash
python3 test_mobotix_pt.py          # verifies the compass->preset math
```

## Credit
Movement codes, presets, and the compass mapping are Bhupendra Raut's work
(`braut@anl.gov`), from the `mobotix-scan` plugin. This package repackages the
movement portion as a standalone CLI tool (no pywaggle / netCDF / capture deps).
