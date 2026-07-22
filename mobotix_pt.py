"""
mobotix_pt.py — Mobotix Pan-Tilt control library.

The MobotixPT class is extracted (largely verbatim) from Bhupendra Raut's
Sage plugin `mobotix-scan` (app/MobotixControl.py):
  https://github.com/waggle-sensor/plugin-mobotix-scan
Author of the original codes/presets: Bhupendra Raut <braut@anl.gov>.

It moves a Mobotix PT camera by POSTing URL-encoded Pelco-D protocol frames
through the camera's HTTP serial-passthrough endpoint:

    curl -u USER:PASS -X POST \
      "http://<ip>/control/rcontrol?action=putrs232&rs232outtext=<PELCO_CODE>"

This module depends ONLY on `curl` + the Python standard library — no pywaggle,
numpy, or xarray — so it runs anywhere (e.g. from the command line on a Thor node).
See mobotix_move.py for the CLI wrapper.
"""

import logging
import subprocess
import time

# camera move timeout (seconds)
DEFAULT_MOVEMENT_TIMEOUT = 15

# settle time after a preset move, seconds (Raut used a fixed sleep(3) in the scan)
DEFAULT_SETTLE_S = 3


class MobotixPT:
    """A class representing Mobotix Pan-Tilt camera control.

    Parameters:
        user (str): Camera user ID.
        passwd (str): Camera password.
        ip (str): Camera IP or URL (host only, no scheme).
    """

    def __init__(self, user, passwd, ip):
        logging.info("Initializing MobotixPT with IP: %s", ip)
        self.user = user
        self.passwd = passwd
        self.ip = ip

        # Pelco-D "call preset" frames, presets 1..32.
        # The 32 presets tile the sky as 8 compass directions x 4 tilt planes
        # (Sky / Horizon / Base / Ground). See Mobotix-pan-tilt.md.
        self.presets = {
            1: "%FF%01%00%07%00%01%09",
            2: "%FF%01%00%07%00%02%0A",
            3: "%FF%01%00%07%00%03%0B",
            4: "%FF%01%00%07%00%04%0C",
            5: "%FF%01%00%07%00%05%0D",
            6: "%FF%01%00%07%00%06%0E",
            7: "%FF%01%00%07%00%07%0F",
            8: "%FF%01%00%07%00%08%10",
            9: "%FF%01%00%07%00%09%11",
            10: "%FF%01%00%07%00%10%18",
            11: "%FF%01%00%07%00%11%19",
            12: "%FF%01%00%07%00%12%1A",
            13: "%FF%01%00%07%00%13%1B",
            14: "%FF%01%00%07%00%14%1C",
            15: "%FF%01%00%07%00%15%1D",
            16: "%FF%01%00%07%00%16%1E",
            17: "%FF%01%00%07%00%17%1F",
            18: "%FF%01%00%07%00%18%20",
            19: "%FF%01%00%07%00%19%21",
            20: "%FF%01%00%07%00%20%28",
            21: "%FF%01%00%07%00%21%29",
            22: "%FF%01%00%07%00%22%2A",
            23: "%FF%01%00%07%00%23%2B",
            24: "%FF%01%00%07%00%24%2C",
            25: "%FF%01%00%07%00%25%2D",
            26: "%FF%01%00%07%00%26%2E",
            27: "%FF%01%00%07%00%27%2F",
            28: "%FF%01%00%07%00%28%30",
            29: "%FF%01%00%07%00%29%31",
            30: "%FF%01%00%07%00%30%38",
            31: "%FF%01%00%07%00%31%39",
            32: "%FF%01%00%07%00%32%3A",
        }

        # Pelco-D continuous-move frames, by direction and speed (1..5).
        # Movement AMOUNT is controlled by how long you sleep before stop().
        self.speed_codes = {
            'right': {
                1: '%FF%01%00%02%01%00%04',
                2: '%FF%01%00%02%0F%00%12',
                3: '%FF%01%00%02%1F%00%22',
                4: '%FF%01%00%02%2F%00%32',
                5: '%FF%01%00%02%FF%00%02',
            },
            'left': {
                1: '%FF%01%00%04%01%00%06',
                2: '%FF%01%00%04%0F%00%14',
                3: '%FF%01%00%04%1F%00%24',
                4: '%FF%01%00%04%2F%00%34',
                5: '%FF%01%00%04%FF%00%04',
            },
            'up': {
                1: '%FF%01%00%08%00%01%0A',
                2: '%FF%01%00%08%00%0F%18',
                3: '%FF%01%00%08%00%1F%28',
                4: '%FF%01%00%08%00%2F%38',
                5: '%FF%01%00%08%00%FF%08',
            },
            'down': {
                1: '%FF%01%00%10%00%01%12',
                2: '%FF%01%00%10%00%0F%20',
                3: '%FF%01%00%10%00%1F%30',
                4: '%FF%01%00%10%00%2F%40',
                5: '%FF%01%00%10%00%FF%10',
            },
        }

    def _send_command(self, code):
        """POST a single URL-encoded Pelco-D frame to the camera. Returns the
        camera's response string ('OK' on success)."""
        url = (f"http://{self.ip}/control/rcontrol"
               f"?action=putrs232&rs232outtext={code}")
        cmd = ["curl", "-s", "-u", f"{self.user}:{self.passwd}", "-X", "POST", url]

        # Log without the credentials.
        logging.info("Sending Pelco-D frame %s to %s", code, self.ip)

        try:
            # stdout/stderr=PIPE + universal_newlines instead of capture_output=
            # / text= (those are Python 3.7+; W06C runs 3.6).
            result = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                timeout=DEFAULT_MOVEMENT_TIMEOUT, universal_newlines=True,
            )
            out = (result.stdout or "").strip()
            if out != 'OK':
                logging.warning("PT unit did not respond with OK (got: %r)", out)
                raise RuntimeError(
                    f"INVALID_CREDENTIALS_OR_CONNECTION_ERROR: {out!r}"
                )
            return out
        except subprocess.TimeoutExpired as e:
            logging.error("Movement command timed out: %s", e)
            raise

    # ----- high-level moves -----------------------------------------------

    def move_to_preset(self, pt_id, settle_s=DEFAULT_SETTLE_S):
        """Move the camera to the specified preset location (1..32)."""
        preset_code = self.presets.get(int(pt_id))
        if not preset_code:
            raise ValueError(f"Invalid preset ID: {pt_id} (valid: 1..32)")
        logging.info("Moving to preset %s", pt_id)
        out = self._send_command(preset_code)
        if settle_s:
            time.sleep(settle_s)  # let the PT unit settle
        return out

    def move(self, direction, speed, duration):
        """Jog the camera in `direction` at `speed` (1..5) for `duration`
        seconds, then stop. Open-loop: step size = speed x duration."""
        if direction not in self.speed_codes:
            raise ValueError(
                f"Invalid direction {direction!r} (valid: {list(self.speed_codes)})"
            )
        code = self.speed_codes[direction].get(int(speed))
        if not code:
            raise ValueError(f"Invalid speed {speed!r} (valid: 1..5)")
        self._send_command(code)   # start moving
        time.sleep(duration)       # move for `duration` seconds
        return self.stop()         # stop

    def stop(self):
        """Stop all camera movement."""
        return self._send_command('%FF%01%00%00%00%00%01')

    def remote_reset(self):
        """Remote reset — moves the camera to its home position."""
        return self._send_command('%FF%01%00%0F%00%00%10')


# --- direction (compass) helper, from Raut's MobotixScan.calculate_pt --------
# Maps compass+tilt names (e.g. 'NEH' = North-East-Horizon) to preset IDs,
# rotated so that the given `south` preset actually points south.

_DIR_LUT = {
    'SS': 1, 'SH': 2, 'SB': 3, 'SG': 4,
    'SWS': 5, 'SWH': 6, 'SWB': 7, 'SWG': 8,
    'WS': 9, 'WH': 10, 'WB': 11, 'WG': 12,
    'NWS': 13, 'NWH': 14, 'NWB': 15, 'NWG': 16,
    'NS': 17, 'NH': 18, 'NB': 19, 'NG': 20,
    'NES': 21, 'NEH': 22, 'NEB': 23, 'NEG': 24,
    'ES': 25, 'EH': 26, 'EB': 27, 'EG': 28,
    'SES': 29, 'SEH': 30, 'SEB': 31, 'SEG': 32,
}


def calculate_pt(south, pdir):
    """Convert comma-separated compass directions (e.g. 'NEH,ES') to preset IDs,
    compensating for which preset (`south`) physically points south.

    Returns a list of ints. Mirrors Raut's calculate_pt (which returned a string).
    """
    s_compensation = (int((int(south) - 1) / 4)) * 4
    values = []
    for direction in pdir.upper().replace(" ", "").split(','):
        if direction not in _DIR_LUT:
            raise ValueError(
                f"Invalid direction {direction!r}. Valid: {list(_DIR_LUT)}"
            )
        v = (s_compensation + _DIR_LUT[direction]) % 32
        if v == 0:
            v = 32
        values.append(v)
    return values
