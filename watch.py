"""Tells a Discord channel when Path of Exile 2 is patched, and whether the game's exe changed.

    python watch.py --watch   check every 15 seconds until stopped, with an alarm on this PC (Windows)
    python watch.py --github  check once against the newest release (what the GitHub workflow runs)
    python watch.py --test    show a sample alarm on this PC only

Each patch becomes a release of REPO. Whoever makes the release posts, so any number of watchers post once. README.md.
"""

import json
import os
import re
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path
from xml.sax.saxutils import escape

PATCH_SERVER = ("patch.pathofexile2.com", 13060)
HELLO = b"\x01\x07"  # protocol 7: answered with the CDN folder of the current version, in UTF-16
FOLDER = re.compile(r"https://[a-z0-9.-]+\.poecdn\.com/(?:patch/)?(\d+(?:\.\d+)+)/")
REPO = os.environ.get("GITHUB_REPOSITORY", "xlatents/poe2-patch-watch")
EVERY_S = 15
ALARM_S = 60
SILENT_S = 3 * 3600  # without an answer for so long, say that the watch is blind

HERE = Path(__file__).parent
STATE = HERE / "state.json"
LOG = HERE / "watch.log"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Toasts need a registered app id; PowerShell's own is there on every Windows.
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
SHOW = """
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($env:TOAST_XML)
$t = New-Object Windows.UI.Notifications.ToastNotification $x
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:TOAST_APP).Show($t)
"""


# --- the game --------------------------------------------------------------------------------------------------------

def current_version():
    """(version, CDN folder) that the patch server hands to clients now."""
    raw = b""
    with socket.create_connection(PATCH_SERVER, timeout=10) as s:
        s.settimeout(5)
        s.sendall(HELLO)
        while len(raw) < 4096:
            try:
                part = s.recv(4096)
            except socket.timeout:
                break
            if not part:
                break
            raw += part
            if found := version_in(raw):
                return found
    raise ValueError(f"no version in the answer: {raw[:80].hex()}")


def version_in(raw):
    for run in re.findall(rb"(?:[\x20-\x7e]\x00){8,}", raw):
        if found := FOLDER.search(run.decode("utf-16-le")):
            return found.group(1), found.group(0)
    return None


def exe_of(folder):
    """(PE timestamp, upload time) of that version's exe. The first tells one build of the game from another."""
    request = urllib.request.Request(folder + "PathOfExile.exe",
                                     headers={"User-Agent": "Mozilla/5.0", "Range": "bytes=0-4095"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        head = reply.read(4096)
        uploaded = reply.headers.get("Last-Modified")
    if head[:2] != b"MZ":
        raise ValueError("not an exe")
    pe = struct.unpack_from("<I", head, 60)[0]
    return (f"0x{struct.unpack_from('<I', head, pe + 8)[0]:08X}",
            int(parsedate_to_datetime(uploaded).timestamp()) if uploaded else None)


# --- the releases ----------------------------------------------------------------------------------------------------

def github(method, path, body=None):
    token = os.environ.get("GITHUB_TOKEN") or subprocess.run(
        ["gh", "auth", "token"], capture_output=True, text=True, check=True, timeout=10,
        creationflags=NO_WINDOW).stdout.strip()
    request = urllib.request.Request(f"https://api.github.com/repos/{REPO}/{path}", method=method,
                                     data=json.dumps(body).encode() if body else None,
                                     headers={"Authorization": f"Bearer {token}", "User-Agent": "poe2-patch-watch",
                                              "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return json.load(reply)


def latest():
    """What the newest release says was seen last: {version, stamp, exe_pending}."""
    release = github("GET", "releases/latest")
    kept = re.search(r"<!-- (\{.*\}) -->", release["body"] or "")
    if not kept:
        raise ValueError(f"release {release['tag_name']} was not made by a watcher")
    return {**json.loads(kept.group(1)), "version": release["tag_name"].split("-")[0]}


def claim(state, title, text):
    """Makes the release for what `state` says now. False when another watcher has made it already."""
    seen = {k: state.get(k) for k in ("stamp", "exe_pending")}
    tag = state["version"] + ("-exe" if state.get("was_pending") else "")
    for n in range(1, 10):   # a version that was taken back and comes again has its release already
        try:
            github("POST", "releases", {"tag_name": tag if n == 1 else f"{tag}-{n}", "name": title,
                                        "body": f"{text}\n\n<!-- {json.dumps(seen)} -->", "make_latest": "true"})
            return True
        except urllib.error.HTTPError as e:
            if e.code != 422 or b"already_exists" not in e.read():
                raise
        now = latest()
        if now["version"] == state["version"] and (seen["exe_pending"] or not now["exe_pending"]):
            return False
    raise ValueError(f"{tag} has too many releases")


# --- telling ---------------------------------------------------------------------------------------------------------

def webhook():
    file = HERE / "webhook.txt"
    return os.environ.get("DISCORD_WEBHOOK") or (file.read_text(encoding="utf-8").strip() if file.exists() else "")


def post(text):
    body = json.dumps({"username": "PoE2 patch watch", "content": text, "allowed_mentions": {"parse": []}})
    # Discord refuses Python's own User-Agent.
    request = urllib.request.Request(webhook(), data=body.encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "poe2-patch-watch/1.0"})
    urllib.request.urlopen(request, timeout=10).close()


def toast(title, text):
    # A reminder stays on the screen until it is dismissed.
    xml = (f'<toast scenario="reminder"><visual><binding template="ToastGeneric"><text>{escape(title)}</text>'
           f'<text>{escape(text)}</text></binding></visual><actions><action content="OK" arguments="ok"/></actions>'
           "</toast>")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SHOW], check=True, timeout=30,
                   env={**os.environ, "TOAST_XML": xml, "TOAST_APP": APP_ID}, creationflags=NO_WINDOW)


def alarm(title, text):
    """A window over all others until it is closed, with a sound for the first minute. Blocks: run it with --alarm."""
    import ctypes
    import threading
    import winsound
    sound = str(Path(os.environ["WINDIR"]) / "Media" / "Alarm01.wav")
    winsound.PlaySound(sound, winsound.SND_FILENAME | winsound.SND_LOOP | winsound.SND_ASYNC)
    quiet = threading.Timer(ALARM_S, winsound.PlaySound, (None, 0))
    quiet.daemon = True
    quiet.start()
    warning, system_modal, foreground, topmost = 0x30, 0x1000, 0x10000, 0x40000
    ctypes.windll.user32.MessageBoxW(None, text, title, warning | system_modal | foreground | topmost)
    winsound.PlaySound(None, 0)


def start_alarm(title, text):
    subprocess.Popen([sys.executable, __file__, "--alarm", title, text], creationflags=NO_WINDOW)


def log(line):
    if sys.stdout:
        print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")


def tell(state, title, text, extra="", urgent=False, patch=True):
    """To the channel first. A post that fails waits in `state` for the next check."""
    ours = True
    if patch:
        try:
            ours = claim(state, title, text)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            log(f"no release, posting all the same: {e}")
    if ours:
        state.setdefault("unsent", []).append(f"**{title}**\n{text}{extra}")
        deliver(state)
    else:
        log("another watcher has posted it")
    if os.name == "nt":
        try:
            (start_alarm if urgent else toast)(title, text)
        except (OSError, subprocess.SubprocessError) as e:
            log(f"no notification on this PC: {e}")


def deliver(state):
    while state.get("unsent"):
        try:
            post(state["unsent"][0])
        except OSError as e:
            log(f"Discord did not take a post, trying again: {e}")
            return
        state["unsent"].pop(0)
        save(state)
        log("posted to Discord")


# --- checking --------------------------------------------------------------------------------------------------------

def check(state):
    """Tells of what changed since `state`, and brings it up to date."""
    deliver(state)
    version, folder = current_version()
    state["answered"] = time.time()
    state["blind"] = False
    is_new = version != state.get("version")
    if not is_new and not state.get("exe_pending"):
        return

    try:
        stamp, uploaded = exe_of(folder)
    except (OSError, ValueError) as e:
        state.update(version=version, exe_pending=True, was_pending=False)
        if is_new:
            log(f"{version}: its exe cannot be read yet ({e})")
            tell(state, f"PoE2 {version} is live", "Still checking whether the game's exe changed.")
        return

    before = state.get("stamp")
    state.update(version=version, stamp=stamp, exe_pending=False, was_pending=not is_new)
    log(f"{version}, exe {stamp}{'' if stamp == before else f' (was {before})'}")
    if stamp == before:
        text = f"The game's exe is the same ({stamp}), so our tools should still work."
    else:
        text = f"The game's exe changed: {before} -> {stamp}. Our tools need an update for it."
    tell(state, f"PoE2 {version} is live", text, f"\nExe uploaded <t:{uploaded}:R>." if uploaded else "",
         urgent=stamp != before)


def step(state):
    try:
        check(state)
    except (OSError, ValueError) as e:
        answered = state.setdefault("answered", time.time())
        if time.time() - answered > SILENT_S and not state.get("blind"):
            state["blind"] = True
            log(f"no answer for {SILENT_S // 3600} hours: {e}")
            tell(state, "PoE2 patch watch is blind", "The patch server has not answered for 3 hours.", patch=False)
    save(state)


def save(state):
    fresh = STATE.with_suffix(".tmp")
    fresh.write_text(json.dumps(state, indent=2), encoding="utf-8")
    fresh.replace(STATE)


def once_on_github():
    """Fails, for GitHub to mail the owner, when the channel cannot be told or the patch server's answer is not
    understood. A patch server that is down for a while is only a warning: every run would send another mail."""
    with urllib.request.urlopen(urllib.request.Request(webhook(), headers={"User-Agent": "poe2-patch-watch/1.0"}),
                                timeout=10):
        pass   # reading a webhook posts nothing, and says that it still works
    state = latest()
    try:
        check(state)
    except OSError as e:
        return log(f"::warning::the patch server does not answer: {e}")
    log(f"current: {state['version']}, exe {state['stamp']}")
    for wait in (5, 15, 30, 60):
        if not state.get("unsent"):
            return
        time.sleep(wait)
        deliver(state)
    sys.exit("Discord did not take the post")


def main():
    if "--test" in sys.argv:
        return start_alarm("PoE2 patch watch: TEST", "This is how a patch that needs a tool update will show up.")
    if "--alarm" in sys.argv:
        return alarm(*sys.argv[sys.argv.index("--alarm") + 1:][:2])
    if "--github" in sys.argv:
        return once_on_github()
    if "--watch" not in sys.argv:
        return print(__doc__)
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    while True:
        step(state)
        time.sleep(EVERY_S)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"stopped: {e!r}")
        raise
