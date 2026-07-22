#!/usr/bin/env python3
"""
mobotix_move.py — command-line driver for moving a Mobotix PT camera.

Uses the MobotixPT movement library (mobotix_pt.py, extracted from Bhupendra
Raut's mobotix-scan plugin). Depends only on `curl` + the Python standard
library, so it runs directly on a Thor node (H00F) with no extra installs.

Credentials may be given as flags OR via env (CAMERA_IP / CAMERA_USER /
CAMERA_PASSWORD) — env is preferred so the password never lands in your shell
history / process list.

EXAMPLES
--------
# Go to preset 5 (env creds):
  export CAMERA_IP=CAMERA_IP_HERE CAMERA_USER=admin CAMERA_PASSWORD=secret
  ./mobotix_move.py preset 5

# Jog right at speed 3 for 0.5s, then stop:
  ./mobotix_move.py jog right --speed 3 --duration 0.5

# Go to a compass direction (North-East-Horizon), given preset 1 points south:
  ./mobotix_move.py direction NEH --south 1

# Sweep: start at preset 1, take 10 steps to the right (speed 2, 400ms each),
# pausing 1s between steps (a panorama-style sweep, no capture):
  ./mobotix_move.py sweep --start 1 --dir right --steps 10 --speed 2 \
      --duration 0.4 --pause 1

# Stop / home:
  ./mobotix_move.py stop
  ./mobotix_move.py home

# Print the raw Pelco-D frame(s) WITHOUT sending (safe offline check):
  ./mobotix_move.py preset 5 --dry-run
"""

import argparse
import logging
import os
import sys
import time

from mobotix_pt import MobotixPT, calculate_pt


def _resolve_creds(args):
    ip = args.ip or os.getenv("CAMERA_IP", "")
    user = args.user or os.getenv("CAMERA_USER", "admin")
    passwd = args.password or os.getenv("CAMERA_PASSWORD", "")
    missing = [n for n, v in (("ip", ip), ("password", passwd)) if not v]
    if missing:
        sys.exit(
            f"error: missing {', '.join(missing)} — pass --{missing[0]} or set "
            f"CAMERA_IP / CAMERA_USER / CAMERA_PASSWORD in the environment."
        )
    return ip, user, passwd


def _dry_run_frame(pt, action, **kw):
    """Print the Pelco-D frame(s) that WOULD be sent, without contacting the cam."""
    if action == "preset":
        print(f"preset {kw['pt_id']}: {pt.presets.get(int(kw['pt_id']))}")
    elif action == "jog":
        print(f"jog {kw['direction']} speed {kw['speed']}: "
              f"{pt.speed_codes[kw['direction']].get(int(kw['speed']))}")
        print(f"stop: %FF%01%00%00%00%00%01")
    elif action == "stop":
        print("stop: %FF%01%00%00%00%00%01")
    elif action == "home":
        print("home/reset: %FF%01%00%0F%00%00%10")


def main():
    p = argparse.ArgumentParser(
        description="Move a Mobotix PT camera from the command line.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    # Shared connection args, available BEFORE or AFTER the subcommand via parents=.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--ip", help="Camera IP/host (or env CAMERA_IP)")
    common.add_argument("--user", help="Camera user (or env CAMERA_USER; default admin)")
    common.add_argument("--password", help="Camera password (or env CAMERA_PASSWORD)")
    common.add_argument("--dry-run", action="store_true",
                        help="Print the Pelco-D frame(s) instead of sending them.")
    common.add_argument("--debug", action="store_true", help="Verbose logging")

    # required=True isn't accepted by add_subparsers on Python <3.7 (W06C runs
    # 3.6); set it as an attribute instead, which works on all versions.
    sub = p.add_subparsers(dest="cmd")
    sub.required = True

    sp = sub.add_parser("preset", parents=[common], help="Move to a preset (1..32)")
    sp.add_argument("id", type=int, help="Preset ID 1..32")
    sp.add_argument("--settle", type=float, default=3.0,
                    help="Seconds to wait after the move (default 3)")

    sj = sub.add_parser("jog", parents=[common],
                        help="Jog in a direction for a duration, then stop")
    sj.add_argument("direction", choices=["left", "right", "up", "down"])
    sj.add_argument("--speed", type=int, default=3, help="Speed 1..5 (default 3)")
    sj.add_argument("--duration", type=float, default=0.5,
                    help="Seconds to move before stopping (default 0.5)")

    sd = sub.add_parser("direction", parents=[common],
                        help="Move to a compass direction (e.g. NEH)")
    sd.add_argument("name", help="Compass+tilt, e.g. NEH (N/S/E/W/NE.. + S/H/B/G)")
    sd.add_argument("--south", type=int, default=1,
                    help="Preset ID that points south (default 1)")
    sd.add_argument("--settle", type=float, default=3.0)

    ss = sub.add_parser("sweep", parents=[common],
                        help="Panorama-style sweep: step + pause, N times")
    ss.add_argument("--start", type=int, default=0,
                    help="Preset to start from (0 = don't move to a preset first)")
    ss.add_argument("--dir", dest="direction", default="right",
                    choices=["left", "right", "up", "down"])
    ss.add_argument("--steps", type=int, default=10, help="Number of steps")
    ss.add_argument("--speed", type=int, default=2, help="Jog speed 1..5")
    ss.add_argument("--duration", type=float, default=0.4,
                    help="Seconds to move per step")
    ss.add_argument("--pause", type=float, default=1.0,
                    help="Seconds to pause at each stop (settle / capture window)")

    sub.add_parser("stop", parents=[common], help="Stop all movement")
    sub.add_parser("home", parents=[common], help="Reset to home position")

    args = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(message)s", datefmt="%Y/%m/%d %H:%M:%S",
    )

    ip, user, passwd = _resolve_creds(args)
    pt = MobotixPT(user, passwd, ip)

    # dry-run: show frames and exit, don't touch the camera
    if args.dry_run:
        if args.cmd == "preset":
            _dry_run_frame(pt, "preset", pt_id=args.id)
        elif args.cmd == "jog":
            _dry_run_frame(pt, "jog", direction=args.direction, speed=args.speed)
        elif args.cmd == "direction":
            pid = calculate_pt(args.south, args.name)[0]
            print(f"direction {args.name} (south={args.south}) -> preset {pid}: "
                  f"{pt.presets.get(pid)}")
        elif args.cmd == "sweep":
            if args.start:
                print(f"start preset {args.start}: {pt.presets.get(args.start)}")
            _dry_run_frame(pt, "jog", direction=args.direction, speed=args.speed)
            print(f"... repeated {args.steps}x with {args.pause}s pauses")
        else:
            _dry_run_frame(pt, args.cmd)
        return

    if args.cmd == "preset":
        print(pt.move_to_preset(args.id, settle_s=args.settle))
    elif args.cmd == "jog":
        pt.move(args.direction, args.speed, args.duration)
        print("OK (jogged and stopped)")
    elif args.cmd == "direction":
        pid = calculate_pt(args.south, args.name)[0]
        logging.info("direction %s (south=%s) -> preset %d", args.name, args.south, pid)
        print(pt.move_to_preset(pid, settle_s=args.settle))
    elif args.cmd == "sweep":
        if args.start:
            logging.info("Sweep: moving to start preset %d", args.start)
            pt.move_to_preset(args.start)
        for i in range(args.steps):
            logging.info("Sweep step %d/%d", i + 1, args.steps)
            pt.move(args.direction, args.speed, args.duration)
            time.sleep(args.pause)
        print(f"OK (swept {args.steps} steps {args.direction})")
    elif args.cmd == "stop":
        print(pt.stop())
    elif args.cmd == "home":
        print(pt.remote_reset())


if __name__ == "__main__":
    main()
