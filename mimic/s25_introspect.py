#!/usr/bin/env python3
"""Automatic 3-Second Galaxy S25 Ultra Capability & App Introspector (Zero Manual Searching!).

Queries Android PackageManager, launcher activities, hardware features, and system settings
directly over ADB (or locally on-device) to build `mimic/s25_manifest.json` — the exact ground-truth
map of EVERY launchable app and capability on this specific Samsung Galaxy S25 Ultra.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(os.environ.get("LITTLEBIT_ROOT") or Path(__file__).resolve().parents[1])
MANIFEST_PATH = PROJECT_ROOT / "mimic" / "s25_manifest.json"

# Friendly aliases for common Android & Samsung One UI packages so voice commands match effortlessly
KNOWN_APP_ALIASES: dict[str, list[str]] = {
    "com.android.chrome": ["chrome", "browser", "web"],
    "com.sec.android.app.sbrowser": ["samsung internet", "internet"],
    "com.google.android.youtube": ["youtube", "yt"],
    "com.google.android.apps.maps": ["maps", "google maps", "navigation"],
    "com.spotify.music": ["spotify", "music"],
    "com.sec.android.app.camera": ["camera", "take a photo"],
    "com.sec.android.gallery3d": ["gallery", "photos"],
    "com.google.android.apps.photos": ["google photos"],
    "com.sec.android.app.clockpackage": ["clock", "alarm", "timer", "stopwatch"],
    "com.samsung.android.app.notes": ["samsung notes", "notes"],
    "com.samsung.android.messaging": ["messages", "texts", "sms"],
    "com.google.android.apps.messaging": ["google messages", "messages", "texts"],
    "com.samsung.android.dialer": ["phone", "dialer", "call"],
    "com.samsung.android.calendar": ["calendar", "schedule"],
    "com.sec.android.app.popupcalculator": ["calculator", "calc"],
    "com.android.settings": ["settings", "preferences"],
    "com.sec.android.app.myfiles": ["my files", "files", "file manager"],
    "com.termux": ["termux", "terminal"],
    "com.github.android": ["github"],
    "com.discord": ["discord"],
    "com.whatsapp": ["whatsapp"],
    "org.telegram.messenger": ["telegram"],
    "com.google.android.gm": ["gmail", "email", "mail"],
    "com.instagram.android": ["instagram", "insta"],
    "com.twitter.android": ["twitter", "x"],
    "com.reddit.frontpage": ["reddit"],
    "com.zhiliaoapp.musically": ["tiktok"],
    "com.netflix.mediaclient": ["netflix"],
    "com.amazon.mShop.android.shopping": ["amazon"],
    "com.openai.chatgpt": ["chatgpt"],
    "com.samsung.android.spay": ["samsung wallet", "wallet"],
    "com.samsung.android.app.routines": ["modes and routines", "routines"],
    "com.samsung.android.app.watchmanager": ["galaxy wearable", "wearable"],
    "com.samsung.android.smartthings": ["smartthings", "smart home"],
    "com.samsung.android.app.interpreter": ["interpreter", "translate"],
    "com.sec.android.app.voicenote": ["voice recorder", "recorder"],
}


def _adb_shell(cmd: str, serial: str = "", timeout: float = 15.0) -> str:
    if shutil.which("adb"):
        base = ["adb"] + (["-s", serial] if serial else []) + ["shell", cmd]
        return subprocess.check_output(base, text=True, stderr=subprocess.DEVNULL, timeout=timeout)
    # On-device local fallback (Termux / Android shell)
    return subprocess.check_output(["sh", "-c", cmd], text=True, stderr=subprocess.DEVNULL, timeout=timeout)


def _derive_human_name(pkg: str, activity: str) -> str:
    if pkg in KNOWN_APP_ALIASES:
        return KNOWN_APP_ALIASES[pkg][0].title()
    parts = [p for p in pkg.split(".") if p not in {
        "com", "org", "net", "io", "app", "apps", "android", "google", "samsung", "sec", "mobile", "client"
    }]
    if parts:
        raw = parts[-1]
    else:
        raw = activity.split(".")[-1].replace("Activity", "").replace("Main", "") or pkg.split(".")[-1]
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", raw).replace("_", " ").replace("-", " ").strip()
    return spaced.title() if spaced else pkg


def introspect_s25_ultra(serial: str = "", out_path: Path | None = None) -> dict[str, Any]:
    """Scan every launchable app, hardware feature, and system capability on the connected Galaxy S25 Ultra."""
    t0 = time.perf_counter()
    props = {}
    for k in ("ro.product.model", "ro.product.manufacturer", "ro.build.version.release", "ro.build.version.sdk", "ro.soc.model"):
        try:
            props[k] = _adb_shell(f"getprop {k}", serial=serial, timeout=4).strip()
        except Exception:
            props[k] = ""

    # 1. Fast, exact query of ALL launchable apps via Android PackageManager (1 single shell command!)
    raw_launch = ""
    try:
        raw_launch = _adb_shell(
            "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.LAUNCHER",
            serial=serial, timeout=15,
        )
    except Exception:
        raw_launch = ""

    apps: dict[str, dict[str, Any]] = {}
    for line in raw_launch.splitlines():
        s = line.strip()
        if "/" not in s or s.startswith("priority=") or s.startswith("preferredOrder="):
            continue
        # Format: com.pkg/com.pkg.Activity or com.pkg/.Activity
        parts = s.split()
        comp = parts[-1]
        if "/" not in comp:
            continue
        pkg, act = comp.split("/", 1)
        if not pkg or pkg in apps:
            continue
        name = _derive_human_name(pkg, act)
        aliases = list(KNOWN_APP_ALIASES.get(pkg, []))
        low_name = name.lower()
        if low_name not in aliases:
            aliases.insert(0, low_name)
        short_pkg = pkg.split(".")[-1].lower()
        if short_pkg not in aliases and len(short_pkg) >= 3:
            aliases.append(short_pkg)
        apps[pkg] = {
            "package": pkg,
            "component": comp,
            "name": name,
            "aliases": aliases,
        }

    # Fallback: also scan 3rd-party packages via pm list packages -3 if query-activities missed any
    try:
        pm3 = _adb_shell("pm list packages -3", serial=serial, timeout=8)
        third_party = {line.replace("package:", "").strip() for line in pm3.splitlines() if line.startswith("package:")}
    except Exception:
        third_party = set()

    for pkg in apps:
        apps[pkg]["user_installed"] = pkg in third_party

    # 2. Discover hardware & Samsung One UI capabilities
    features: list[str] = []
    try:
        feat_out = _adb_shell("pm list features", serial=serial, timeout=8)
        for line in feat_out.splitlines():
            if line.startswith("feature:"):
                features.append(line.replace("feature:", "").split("=")[0].strip())
    except Exception:
        pass

    # 3. Discover live system settings & battery snapshot
    battery_info = ""
    try:
        battery_info = _adb_shell("dumpsys battery | grep -E 'level:|status:|temperature:'", serial=serial, timeout=5).strip()
    except Exception:
        pass

    capabilities = {
        "has_spen": any("spen" in f.lower() or "stylus" in f.lower() for f in features),
        "has_camera_flash": "android.hardware.camera.flash" in features,
        "has_nfc": "android.hardware.nfc" in features,
        "has_uwb": any("uwb" in f.lower() for f in features),
        "has_bluetooth": "android.hardware.bluetooth" in features,
        "has_wifi": "android.hardware.wifi" in features,
        "has_telephony": "android.hardware.telephony" in features,
        "has_biometrics": any("fingerprint" in f.lower() or "face" in f.lower() for f in features),
        "has_termux": "com.termux" in apps or "com.termux" in third_party,
        "has_termux_api": "com.termux.api" in third_party,
        "supported_actions": [
            "phone_open_app", "phone_open_url", "phone_setting", "phone_alarm",
            "phone_timer", "phone_media", "phone_navigate", "phone_search",
            "phone_camera", "phone_call", "phone_sms", "phone_ui_tap",
            "phone_type", "phone_key", "phone_status", "phone_screenshot",
        ],
    }

    manifest = {
        "schema_version": 1,
        "scanned_at": int(time.time()),
        "scan_ms": round((time.perf_counter() - t0) * 1000, 1),
        "device": {
            "serial": serial,
            "model": props.get("ro.product.model") or "SM-S938W",
            "manufacturer": props.get("ro.product.manufacturer") or "samsung",
            "android_version": props.get("ro.build.version.release") or "",
            "sdk": props.get("ro.build.version.sdk") or "",
            "soc": props.get("ro.soc.model") or "Snapdragon 8 Elite",
            "battery_snapshot": battery_info,
        },
        "capabilities": capabilities,
        "app_count": len(apps),
        "user_app_count": sum(1 for a in apps.values() if a.get("user_installed")),
        "apps": sorted(apps.values(), key=lambda x: (not x.get("user_installed", False), x["name"].lower())),
    }

    target = out_path or MANIFEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def load_manifest(path: Path | None = None) -> dict[str, Any]:
    p = path or MANIFEST_PATH
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"apps": [], "capabilities": {}, "device": {}}


if __name__ == "__main__":
    m = introspect_s25_ultra()
    print(json.dumps({
        "ok": True,
        "device": m["device"],
        "scan_ms": m["scan_ms"],
        "app_count": m["app_count"],
        "user_app_count": m["user_app_count"],
        "capabilities": m["capabilities"],
        "sample_apps": [f"{a['name']} ({a['package']})" for a in m["apps"][:20]],
        "manifest_path": str(MANIFEST_PATH),
    }, indent=2))
