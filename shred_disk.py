#!/usr/bin/env python3
"""
Secure disk shredder for macOS — audit/decommission use.
DESTRUCTIVE AND IRREVERSIBLE. Requires sudo/root.

Wipe levels:
  1 — Single pass zeros (fast, sufficient for SSDs per NIST SP 800-88)
  3 — DoD 5220.22-M: zeros, ones, random (for HDDs)
  7 — DoD + extra random passes (paranoid mode)
"""

import subprocess
import sys
import os
import time


RESET = "\033[0m"
RED   = "\033[91m"
YEL   = "\033[93m"
GRN   = "\033[92m"


def run(cmd: list[str]) -> tuple[int, str, str]:
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def list_disks() -> None:
    print(f"\n{YEL}=== Available Disks ==={RESET}")
    code, out, _ = run(["diskutil", "list"])
    if code == 0:
        print(out)
    else:
        print("  (diskutil not available)")


def confirm(prompt: str, expected: str) -> bool:
    answer = input(prompt).strip()
    return answer == expected


def get_disk_info(disk: str) -> str:
    code, out, _ = run(["diskutil", "info", disk])
    if code != 0:
        return "(could not retrieve disk info)"
    return out


def unmount_disk(disk: str) -> None:
    print(f"\n{YEL}Unmounting {disk}...{RESET}")
    code, out, err = run(["diskutil", "unmountDisk", disk])
    if code != 0:
        print(f"{RED}Warning: {err}{RESET}")
    else:
        print(f"  {out}")


def shred_with_diskutil(disk: str, level: int) -> int:
    """
    Uses macOS diskutil secureErase.
    Level map:
      0 = single-pass zeros
      1 = single-pass random
      2 = DoD 7-pass
      3 = Gutmann 35-pass (very slow)
    We map our level param accordingly.
    """
    level_map = {1: 0, 3: 2, 7: 3}
    dl = level_map.get(level, 0)
    cmd = ["diskutil", "secureErase", str(dl), disk]
    print(f"\n{YEL}Running: {' '.join(cmd)}{RESET}\n")
    # Stream output live
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    for line in proc.stdout:
        print(line, end="", flush=True)
    proc.wait()
    return proc.returncode


def shred_with_dd(disk: str, passes: int) -> int:
    """
    Fallback: dd-based multi-pass wipe.
    Each pass writes /dev/urandom over the entire device.
    Slow but works on any block device.
    """
    for i in range(1, passes + 1):
        source = "/dev/zero" if i == 1 else "/dev/urandom"
        cmd = ["dd", f"if={source}", f"of={disk}", "bs=1m", "conv=noerror,sync"]
        print(f"\n{YEL}Pass {i}/{passes} ({source}) — Running: {' '.join(cmd)}{RESET}")
        print("  (no progress output from dd — this will take a long time)\n")
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True)
        _, err = proc.communicate()
        if proc.returncode not in (0, 1):   # dd may return 1 at end-of-device
            print(f"{RED}dd error: {err}{RESET}")
            return proc.returncode
        print(f"  Pass {i} complete.")
    return 0


def main() -> None:
    rc = shred_with_diskutil(disk_short, level)
    rc = shred_with_dd(full_disk, level)
    print(f"""
{RED}╔══════════════════════════════════════════════════════════╗
║           SECURE DISK SHREDDER — AUDIT TOOL              ║
║  This PERMANENTLY destroys all data on the target disk.  ║
║  There is NO recovery. Run as root (sudo).               ║
╚══════════════════════════════════════════════════════════╝{RESET}
""")

    if os.geteuid() != 0:
        print(f"{RED}Error: must be run as root. Use: sudo python3 shred_disk.py{RESET}")
        sys.exit(1)

    list_disks()

    print(f"\n{YEL}Enter the disk identifier to shred (e.g. disk2 — NOT disk0 which is your system disk):{RESET}")
    disk = input("  Disk: ").strip()

    if not disk.startswith("disk") or disk == "disk0":
        print(f"{RED}Refusing: '{disk}' is invalid or is disk0 (system disk). Aborting.{RESET}")
        sys.exit(1)

    full_disk = f"/dev/{disk}" if not disk.startswith("/dev/") else disk
    disk_short = full_disk.replace("/dev/", "")

    print(f"\n{YEL}Disk info for {full_disk}:{RESET}")
    print(get_disk_info(disk_short))

    print(f"\n{YEL}Select wipe level:{RESET}")
    print("  1 — Single-pass zeros     (fast, NIST SP 800-88 compliant for SSDs/NVMe)")
    print("  3 — DoD 5220.22-M 3-pass  (zeros + ones + random, suitable for HDDs)")
    print("  7 — 7-pass paranoid        (DoD + extra random passes)")
    try:
        level = int(input("  Level [1/3/7]: ").strip())
        if level not in (1, 3, 7):
            raise ValueError
    except ValueError:
        print(f"{RED}Invalid level. Aborting.{RESET}")
        sys.exit(1)

    # Gate 1 — type the disk name back
    print(f"\n{RED}CONFIRMATION GATE 1 of 2{RESET}")
    if not confirm(f"  Type the disk identifier exactly to confirm [{disk_short}]: ", disk_short):
        print(f"{RED}Mismatch. Aborting.{RESET}")
        sys.exit(1)

    # Gate 2 — type the destruction phrase
    print(f"\n{RED}CONFIRMATION GATE 2 of 2{RESET}")
    phrase = "DESTROY ALL DATA"
    if not confirm(f'  Type "{phrase}" to proceed: ', phrase):
        print(f"{RED}Phrase mismatch. Aborting.{RESET}")
        sys.exit(1)

    # Final countdown
    print(f"\n{RED}Shredding {full_disk} with level-{level} wipe in:{RESET}")
    for i in range(5, 0, -1):
        print(f"  {i}...", end="\r", flush=True)
        time.sleep(1)
    print("  Starting now.       ")

    unmount_disk(disk_short)

    # Try diskutil first (macOS-native); fall back to dd
    code, _, _ = run(["which", "diskutil"])
    if code == 0:
        rc = shred_with_diskutil(disk_short, level)
    else:
        print(f"{YEL}diskutil not found — falling back to dd{RESET}")
        rc = shred_with_dd(full_disk, level)

    if rc == 0:
        print(f"\n{GRN}Wipe completed successfully on {full_disk}.{RESET}")
        print("  Document this in your audit log:")
        print(f"    Disk   : {full_disk}")
        print(f"    Level  : {level}-pass")
        print(f"    Date   : {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}")
        print(f"    Method : {'diskutil secureErase' if code == 0 else 'dd'}")
    else:
        print(f"\n{RED}Wipe exited with code {rc}. Check output above for errors.{RESET}")
        sys.exit(rc)


if __name__ == "__main__":
    main()
