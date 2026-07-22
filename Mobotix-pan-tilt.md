# Mobotix Pan-Tilt Control & Panorama Scanning

How Bhupendra Raut (`braut@anl.gov`) moves the Mobotix PT camera to build a
panorama, as implemented in the Sage ECR plugin **`mobotix-scan`**.

- **ECR image:** `bhupendraraut/mobotix-scan` (latest observed `0.24.8.20a`)
- **Repo:** https://github.com/waggle-sensor/plugin-mobotix-scan
- **Movement code:** `app/MobotixControl.py` (class `MobotixPT`)
- **Scan sequencing:** `app/MobotixScan.py`
- **CLI / entry:** `app/app.py`
- Reviewed: 2026-07 (clone was at `/tmp/plugin-mobotix-scan`).

---

## TL;DR

The Mobotix camera sits on an RS-232 pan-tilt (PT) unit. Raut does **not** use a
dedicated PTZ API — he sends raw **Pelco-D** protocol byte strings through the
camera's **HTTP serial-passthrough endpoint** via a single `curl` per move. The
camera relays the bytes to the PT motor and replies `OK`. A panorama is just a
scripted sequence of these moves interleaved with image captures; the frames are
tagged in order and uploaded. (Actual pixel *stitching* is left to
post-processing — it is NOT in the plugin.)

---

## The core mechanism: Pelco-D over HTTP

Every camera move is one HTTP POST (`MobotixControl.py::_send_command`):

```bash
curl -u USER:PASS -X POST \
  "http://<ip>/control/rcontrol?action=putrs232&rs232outtext=<PELCO_CODE>"
```

- `action=putrs232` + `rs232outtext=<code>` tells the camera to emit `<code>` out
  its RS-232 port to the PT unit.
- `<PELCO_CODE>` is a URL-encoded **Pelco-D** command frame.
- A successful command returns the literal string `OK`; anything else is treated
  as an error (`INVALID_CREDENTIALS_OR_CONNECTION_ERROR`).
- Move timeout: `DEFAULT_MOVEMENT_TIMEOUT = 15s`; camera-fetch timeout: 30s.

### Pelco-D frame format (7 bytes)
`FF | ADDR | CMD1 | CMD2 | DATA1 | DATA2 | CHECKSUM`
- `FF` — sync byte
- `01` — camera address
- `CMD1/CMD2` — the command (e.g. call-preset, pan-left, tilt-up, stop)
- `DATA1/DATA2` — pan speed / tilt speed / preset number
- `CHECKSUM` — `(sum of bytes 2..6) mod 256`

Example — call preset 1: `%FF%01%00%07%00%01%09`
(`07` = call preset, `01` = preset #1, `09` = checksum). URL-encoded because it
travels as an HTTP query value.

---

## Two ways positions are addressed

### 1. 32 hard-coded preset codes (`MobotixPT.presets`)
A dict of preset IDs `1..32`, each mapped to its URL-encoded Pelco-D "go to
preset" frame. `move_to_preset(pt_id)` looks up and sends the code.

The 32 presets tile the sky as **8 compass directions × 4 tilt planes**:
- Directions: S, SW, W, NW, N, NE, E, SE
- Tilt planes: **S**ky, **H**orizon, **B**ase, **G**round
- So `NS` = North-Sky, `EH` = East-Horizon, etc. (see the `dir_lut` in
  `MobotixScan.calculate_pt`).

### 2. Continuous jog moves (`MobotixPT.speed_codes`)
For `left / right / up / down` at speeds `1..5`, each a Pelco-D continuous-move
frame. Movement AMOUNT is controlled by **time**, not by encoder feedback:

```python
def move(self, direction, speed, duration):
    self._send_command(self.speed_codes[direction][speed])  # start moving
    time.sleep(duration)                                    # move for N seconds
    self.stop()                                             # send STOP frame
```

- STOP frame: `%FF%01%00%00%00%00%01`
- Home/reset: `remote_reset()` → `%FF%01%00%0F%00%00%10`
- **This is open-loop / dead-reckoning** — the step size depends on
  `speed × duration`, so overlap and alignment must be calibrated per camera.

---

## How a panorama is built (`MobotixScan.py`, three modes)

Chosen with `app.py --mode {preset,custom,direction}`.

### `preset` mode — `scan_presets()`
Loop through a list of preset IDs. For each:
1. `move_to_preset(id)` → publish `mobotix.move.status`
2. `sleep(3)` to let the PT unit settle
3. `MobotixImager.capture()` — grab `--frames` frames
4. upload each file with `plugin.upload_file(..., meta={position, loop_num})`

Default preset list tiles all 32 positions (`default_preset()` interleaves the
tilt planes: `1,5,9,...,2,6,10,...`). Repeats for `--loops`, sleeping
`--loopsleep` between loops. This is the "visit every preset, snapshot each"
panorama.

### `direction` mode — `scan_presets()` after `calculate_pt()`
Same as preset, but you name **compass directions** (e.g. `NS,NEH,EB`) plus a
`--south` reference preset. `calculate_pt()` rotates the 32-slot lookup table so
the named directions map to the correct physical presets regardless of how the
camera is mounted:

```python
s_compensation = (int((int(sdir) - 1) / 4)) * 4
value = (s_compensation + dir_lut[direction]) % 32   # 0 -> 32
```

Portable across deployments where "south" isn't preset-plane-zero.

### `custom` mode — `scan_custom()` — the true sweeping panorama
Go to a start preset, then **repeatedly capture → jog a small step → capture**,
walking the camera across the scene:

```python
mobot_pt.move_to_preset(presets[loop]); time.sleep(3)
for img in range(num_shots[loop]):
    mobot_im.capture()
    mobot_pt.move(direction=move_direction,
                  speed=move_speed[loop],
                  duration=move_duration[loop])
    seq_name = generate_imgseq_name(...)   # encodes the step into the filename
    process_and_upload_files(...)          # uploads + copies to /archive
```

Filenames encode the step so frames can be ordered/stitched later:
`_Pt<preset>-<dir>-S<speed>xD<dur>ms_Img<n>`. Per-preset lists let you set
different `--ptshots / --ptspeed / --ptdur` for each starting preset.

---

## Image capture side (`MobotixControl.MobotixImager`)

Not movement, but part of the loop:
- Calls a bundled C++ binary `/thermal-raw --url <ip> --user --password --dir`
  (from the Mobotix event-stream SDK, `mobotix_sdk/`) to pull frames.
- Visible frames arrive as raw `.rgb` → converted to `.jpg` with `ffmpeg`
  (`-f rawvideo -pixel_format bgra -video_size WxH`).
- Thermal frames arrive as `celsius*.csv` → parsed (7-line header + temperature
  grid) → `xarray` Dataset → **netCDF** (`.nc`) + a `turbo`-colormap plot.
- `merge_netcdfs()` can concat all `.nc` shots along a new dim for a merged
  thermal cube.

---

## CLI parameters (`app.py`)

| Flag | Meaning |
|------|---------|
| `--ip` | Camera IP/URL (env `CAMERA_IP`) |
| `--user` / `--password` | Creds (env `CAMERA_USER` / `CAMERA_PASSWORD`; default user `admin`, default password is the Mobotix factory default) |
| `--mode` | `preset` \| `custom` \| `direction` |
| `--preset` / `-pt` | Preset IDs (or compass directions in `direction` mode); `0` = no move |
| `--frames` / `-f` | Frames captured per position |
| `--loops` / `-l` | Number of full scan loops (default 1 = one-shot) |
| `--loopsleep` / `-s` | Seconds between loops (default 300) |
| `--ptshots` | (custom) images per sweep, per preset |
| `--ptdir` | (custom) jog direction: left/right/up/down (left/right preferred) |
| `--ptspeed` | (custom) jog speed 1–5, per preset |
| `--ptdur` | (custom) jog duration in **ms**, per preset |
| `--south` | Reference preset that points south (for `direction` mode) |
| `--workdir` | Local cache dir before upload |
| `--debug` | Verbose logging |

Published telemetry: `loop.num`, `mobotix.move.status`, `capture.duration.sec`,
`scan.duration.sec`, `exit.status`. Whole scan is wrapped in a 900 s
`timeout_decorator` (`DEFAULT_SCAN_TIMEOUT`).

---

## Important caveats / gotchas

1. **Stitching is NOT included.** The plugin captures + order-tags an image
   sequence (and can merge the thermal netCDFs), but the actual panorama pixel
   stitch is left to post-processing. `scan_custom_panorama()` currently just
   calls `scan_custom()` — a placeholder.
2. **Open-loop motion.** Between presets, position is timing-based (`sleep`), no
   position feedback. Overlap/alignment for a good panorama requires calibrating
   `ptspeed × ptdur` per camera and scene.
3. **Settling delay.** A fixed `sleep(3)` after each preset move — tune if your PT
   unit is slower/faster.
4. **Pelco-D address hard-coded to `01`.** If your PT unit uses a different
   address the codes (and checksums) must change.
5. **Credentials.** Passed as CLI args / env; the `curl` puts user:pass in argv.
   (For our own plugins we keep creds env-only — worth improving if reused.)

---

## Reuse notes (for our own work)

The genuinely reusable nugget is `MobotixPT` — a ~130-line class that turns
"pan/tilt this camera" into HTTP POSTs of Pelco-D frames. To adapt:
- **Same Mobotix + PT unit:** lift `MobotixPT` verbatim; it needs only
  `user/passwd/ip` and `curl`.
- **Different camera:** the *pattern* (scripted moves interleaved with capture,
  ordered filenames, upload) transfers; only the transport (`_send_command`) and
  the position codes change. A Reolink/ONVIF camera would swap Pelco-D-over-HTTP
  for the vendor's PTZ API but keep the scan-loop structure.
- **To actually stitch:** feed the ordered `custom`-mode JPGs (they carry the
  step in the filename) into OpenCV `cv2.Stitcher` or a feature-based mosaic.

Clone for reference: `git clone https://github.com/waggle-sensor/plugin-mobotix-scan`
