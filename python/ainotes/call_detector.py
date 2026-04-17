"""
Detects active audio calls using Windows Audio Session API (pycaw).

Detection strategy:
- Query all active Windows audio sessions via pycaw
- Cross-reference with known call/conferencing app names
- Browsers (Chrome, Edge, Firefox) are flagged separately since they could be
  playing music OR running a web call (Google Meet, Teams web, etc.)
"""

from typing import Dict, Any, List

# Known call/conferencing app process names → friendly labels
_DEDICATED_CALL_APPS: Dict[str, str] = {
    "teams.exe":          "Microsoft Teams",
    "ms-teams.exe":       "Microsoft Teams",
    "zoom.exe":           "Zoom",
    "zoomphone.exe":      "Zoom Phone",
    "discord.exe":        "Discord",
    "slack.exe":          "Slack",
    "skype.exe":          "Skype",
    "skypeapp.exe":       "Skype",
    "webex.exe":          "Cisco Webex",
    "webexmta.exe":       "Cisco Webex",
    "meet.exe":           "Google Meet",
    "gotomeeting.exe":    "GoToMeeting",
    "ringcentral.exe":    "RingCentral",
    "lync.exe":           "Skype for Business",
    "communicator.exe":   "Skype for Business",
}

_BROWSER_APPS: Dict[str, str] = {
    "chrome.exe":         "Google Chrome",
    "msedge.exe":         "Microsoft Edge",
    "firefox.exe":        "Firefox",
    "opera.exe":          "Opera",
    "brave.exe":          "Brave",
    "vivaldi.exe":        "Vivaldi",
}


def detect_active_call() -> Dict[str, Any]:
    """
    Returns a dict:
    {
        "detected": bool,
        "calls": [{"app": str, "process": str, "is_browser": bool}],
        "error": str | None
    }
    """
    calls: List[Dict[str, Any]] = []
    error = None

    try:
        from pycaw.pycaw import AudioUtilities

        sessions = AudioUtilities.GetAllSessions()
        seen_apps: set = set()

        for session in sessions:
            if session.Process is None:
                continue
            proc_name = session.Process.name()
            proc_lower = proc_name.lower()

            if proc_lower in seen_apps:
                continue

            if proc_lower in _DEDICATED_CALL_APPS:
                seen_apps.add(proc_lower)
                calls.append({
                    "app": _DEDICATED_CALL_APPS[proc_lower],
                    "process": proc_name,
                    "is_browser": False,
                    "pid": session.Process.pid,
                })
            elif proc_lower in _BROWSER_APPS:
                seen_apps.add(proc_lower)
                calls.append({
                    "app": _BROWSER_APPS[proc_lower],
                    "process": proc_name,
                    "is_browser": True,
                    "pid": session.Process.pid,
                })

    except ImportError:
        error = "pycaw not installed"
    except Exception as e:
        error = str(e)

    # Sort: dedicated apps first, browsers second
    calls.sort(key=lambda x: x["is_browser"])

    return {
        "detected": len(calls) > 0,
        "calls": calls,
        "error": error,
    }


def has_loopback_device() -> bool:
    """Returns True if a WASAPI loopback (system audio) device is available."""
    try:
        import soundcard as sc
        mics = sc.all_microphones(include_loopback=True)
        return any(getattr(m, "isloopback", False) for m in mics)
    except Exception:
        return False
