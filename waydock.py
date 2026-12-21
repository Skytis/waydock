#!/usr/bin/env python3
# Waydock: a companion window for OBS Studio on Wayland
# Copyright (C) 2026 Skytis
# SPDX-License-Identifier: GPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU General Public License as published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version. It is distributed in the hope that it will be
# useful, but WITHOUT ANY WARRANTY; see the GNU General Public License for more details.
"""Waydock: web pages, OBS stats/audio status, Streamer.bot events and a to-do list in ONE window.

Every panel is a real browser view (not an iframe), so sites that refuse to be framed
(e.g. Twitch dashboard popouts) work. Layouts are grouped into profiles, and a profile's
panels can be split over several pages. Everything is configured in Settings.

Run:      python waydock.py [profile name] [--reset]
Hotkeys:  registered through the XDG GlobalShortcuts portal; command fallback:
          --toggle  --next-page  --prev-page  --next-profile  --prev-profile
          (e.g. `python waydock.py --next-page`)
"""
import os
import sys
import tempfile

APP = "waydock"  # internal name: config folder, saved layouts, browser-login storage, control socket
APP_TITLE = "Waydock"  # shown in window titles / About
VERSION = "0.1.1"
REPO_URL = "https://github.com/Skytis/waydock"
ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'packaging', 'waydock.png')
SOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), APP + ".sock")
COMMANDS = {"--toggle": "toggle", "--next-page": "next-page", "--prev-page": "prev-page",
            "--next-profile": "next-profile", "--prev-profile": "prev-profile"}



def _send(cmd):
    """Send a command to the running Waydock (standard library only, so it is instant)."""
    import socket as _s
    c = _s.socket(_s.AF_UNIX)
    try:
        c.connect(SOCK)
        c.sendall(cmd.encode())
        return True
    except OSError:
        return False
    finally:
        c.close()


_cmd = next((v for k, v in COMMANDS.items() if k in sys.argv), None)
if _cmd:  # a hotkey command: never starts a second Waydock
    if not _send(_cmd):
        _msg = "Waydock is not running: start it first."
        print(_msg, file=sys.stderr)
        import shutil
        import subprocess
        if shutil.which("notify-send"):  # hotkeys have no terminal, so tell the user on the desktop
            subprocess.run(["notify-send", "Waydock", _msg])
    sys.exit(0)

import base64
import collections
import hashlib
import html as htmllib
import json
import re
import time
import uuid

import PySide6
from PySide6.QtCore import QByteArray, QCoreApplication, QEvent, QEventLoop, QFile, QObject, QSettings, Qt, QTimer, QUrl, Signal, Slot, qVersion
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QKeySequence, QPixmap
from PySide6.QtNetwork import QLocalServer, QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebSockets import QWebSocket, QWebSocketHandshakeOptions
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
                               QSpinBox, QTextBrowser, QVBoxLayout, QWidget)

from obs_uptime import StreamClock
from global_shortcuts import APP_ID, GlobalShortcuts
from plasma_toggle import PlasmaToggle, PlasmaUnavailable

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), APP)
CONFIG = os.path.join(CONFIG_DIR, "config.json")
GHOST_STUB = True  # keep a minimized stub window in the taskbar while the dashboard is hidden
ZOOMS = [50, 67, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300]
PANEL_TYPES = {"web": "Web page", "obs": "OBS stats & audio", "todo": "To-do list", "streamerbot": "Streamer.bot event history"}
# One place for all explanations: used for the tooltips in Settings and for Help → Help.
FIELD_HELP = [
    ("Dashboard toggle", [
        ("toggle_mode", "Toggle mode", "Hide window (default) hides the dashboard and floating panels. Minimize / restore (KDE Plasma) asks KWin to minimize and restore Waydock's windows without requesting focus. It keeps the real taskbar entries and allows normal keyboard input after clicking Waydock. On KDE, Hide window can instead use an Accept focus → Force → No window rule, which prevents all typing in Waydock."),
    ]),
    ("Panels (Settings → right column)", [
        ("panel_title", "Title", "Name shown in the panel's title bar. Purely visual, use anything you like."),
        ("panel_type", "Type", "What the panel shows: a web page, the OBS stats and audio status, a to-do list, or (if enabled) the Streamer.bot event history."),
        ("panel_page", "Page", "Which page of the profile the panel is on (1–9). Pages split many panels over several screens: only one page is shown at a time. "
                               "Switch with View → Next/Previous page or the --next-page / --prev-page hotkey commands. A profile that only uses page 1 has no pages."),
        ("panel_zoom", "Zoom", "Zoom of this panel in percent. It is multiplied with the global zoom from the View menu."),
        ("panel_url", "URL", "Web page panels only: the address to load, e.g. https://example.com/page. It has to be a valid address."),
        ("panel_session", "Browser session", "Web page panels only: the name of a browser session, which holds the cookies and logins. Panels with the SAME session name share "
                                             "their logins; panels with different names are completely separate, e.g. one name per Twitch account. Any name works; the default is “default”."),
        ("panel_emotes", "Third-party emotes", "Show BetterTTV, FrankerFaceZ, and 7TV emotes in messages where available. "
                                              "Use the Twitch or YouTube live chat popout URL as the Web page URL. "
                                              "Off by default. When enabled, Waydock loads BetterTTV for that chat panel."),
        ("panel_css", "Custom CSS", "Web page panels only: CSS added to the page once it has loaded, e.g. to hide parts of a site. Leave it empty if you don't need it."),
        ("panel_items", "Items", "To-do list panels only: one item per line. Ticks are remembered per profile and panel."),
    ]),
    ("Profiles", [
        ("profiles", "Profiles", "A profile is a complete set of panels with its own arrangement, e.g. one per channel. Switch via the Profiles menu or the --next-profile / --prev-profile hotkey commands. Double-click a name to rename it."),
    ]),
    ("OBS connection", [
        ("obs_url", "WebSocket URL", "Address of OBS's WebSocket server, normally ws://localhost:4455. Enable it in OBS under Tools → WebSocket Server Settings."),
        ("obs_password", "Password", "The password set in OBS's WebSocket settings. Leave empty if authentication is switched off."),
        ("obs_inputs", "Audio inputs", "OBS audio inputs whose mute status the OBS panel shows, one per line, named exactly as in OBS (e.g. Mic/Aux). The Fetch button fills this in for you."),
        ("obs_outputs", "Outputs", "OBS outputs whose active/inactive state the OBS panel shows (streaming, recording, virtual camera, …), one per line. The Fetch button fills this in for you."),
    ]),
    ("OBS stat colors", [
        ("th_frames", "Frames", "Dropped, missed and skipped frames turn yellow and then red above these percentages of all frames. OBS's own stats window uses 1 % and 5 %."),
        ("th_fps", "FPS", "The frame rate turns yellow and then red below these percentages of your target FPS (OBS uses 95 % and 80 %)."),
        ("th_render", "Render time", "The average frame render time turns yellow and then red above these percentages of the time available per frame (OBS uses 75 % and 100 %)."),
    ]),
    ("Streamer.bot", [
        ("sb_enable", "Enable integration", "Adds the “Streamer.bot event history” panel type. When off, that type is hidden and nothing connects. NOTE: this integration is still untested against a real Streamer.bot."),
        ("sb_addr", "WebSocket address", "Address of Streamer.bot's WebSocket server, normally 127.0.0.1:8080. Enable it in Streamer.bot under Servers/Clients → WebSocket Server."),
        ("sb_pw", "Password", "The WebSocket server's password, if you set one."),
    ]),
]
TIP = {key: text for _, rows in FIELD_HELP for key, _, text in rows}
TIP.update({"fetch": "Connects to OBS with the address and password above and lets you tick which audio inputs and outputs to show.",
            "dup": "Create a new profile with all panels (and the arrangement) of the selected profile. You are asked for its name.",
            "copy": "Copy the selected panel. Select another profile and press Paste to add a copy there.",
            "paste": "Add a copy of the copied panel to the selected profile."})
HELP_EXTRA = """<h3>Chat emotes</h3><p>Open a Twitch or YouTube live chat popout, copy its address into a Web page panel,
and enable <b>Third-party emotes</b> in Settings. Supported addresses use <code>www.twitch.tv/popout/CHANNEL/chat</code>,
<code>dashboard.twitch.tv/popout/u/CHANNEL/stream-manager/chat</code>, or <code>/live_chat</code> on
<code>www.youtube.com</code> or <code>studio.youtube.com</code> with the stream’s query string.
BetterTTV displays the emotes available for that platform and channel.
If the download fails, ordinary chat opens. Use <b>File → Reload all panels</b> (F5) to retry.</p>
<h3>Hotkeys</h3><p>Waydock registers hide/show, next/previous page and next/previous profile through the XDG GlobalShortcuts portal.
Your desktop asks for permission and lets you assign the keys. Use Settings → Configure global shortcuts to open its configuration
(older portals require your desktop's shortcut settings). Settings → Re-register global shortcuts retries after cancellation or a portal restart.
The Settings menu also lets you disable portal shortcuts. Help → Diagnostics shows registration status and assigned keys.</p>
<p>Some desktops require a matching launcher. Use Settings → Create start menu entry to install
org.waydock.Waydock.desktop for the current script or AppImage; shortcut registration then retries.</p>
<p>This requires a desktop portal backend that supports GlobalShortcuts; support depends on the desktop, not just the distribution.
Command shortcuts remain available on all setups: bind keys in your desktop's keyboard settings that run Waydock with
<code>--toggle</code> (hide/show), <code>--next-page</code>, <code>--prev-page</code>, <code>--next-profile</code> or <code>--prev-profile</code>.
Bind them as a <i>command</i>, not as an application shortcut.</p>
<h3>Stream uptime</h3><p>Uptime uses elapsed time from the observed stream start, for both regular and enhanced broadcasts.
If Waydock joins a running stream, it measures OBS's duration rate for at least 10 seconds, then shows an approximate uptime prefixed by ≈.
This estimate refines for a minute. OBS's Enhanced Broadcasting duration is based on combined video-track frames, so an exact historical
start time cannot be recovered from that value. Keep Waydock connected before starting the stream for an observed start.</p>
<h3>Keeping Waydock on one monitor (KDE Plasma)</h3><p>Without a window rule, Waydock may reappear on the main monitor after hiding and showing it. In System Settings →
Window Management → Window Rules, add a rule matching the window title <code>Waydock</code> and add the property <i>Position</i> (or <i>Screen</i>) with <i>Remember</i> / <i>Force</i>.
Other desktops need their own workaround.</p>
<h3>Arranging panels</h3><p>Drag a panel's title bar to move it. View → Arrange panels also works with floating panels.
Choose New column in left/right dock area to create an additional column beside the existing panels in that area.
Move to an edge adds the panel to that area's existing stack. Relative to another panel lets you place it
above/below/next to/tabbed with that panel. A floating target is docked first.</p>"""

LOG = collections.deque(maxlen=300)  # shown in Help → Diagnostics


def log(msg):
    LOG.append(f"{time.strftime('%H:%M:%S')}  {msg}")


def uid():
    return uuid.uuid4().hex[:8]


def to_bytes(x):
    return bytes(x.data()) if hasattr(x, "data") else bytes(x)


TH_DEFAULT = {"frames_warn": 1.0, "frames_bad": 5.0,   # % of dropped / missed / skipped frames (above)
              "fps_warn": 95.0, "fps_bad": 80.0,        # % of the target FPS (below)
              "render_warn": 75.0, "render_bad": 100.0}  # % of the frame interval used for rendering (above)


def default_config():
    return {"toggle_mode": "hide",
            "thresholds": dict(TH_DEFAULT), "obs": {"url": "ws://localhost:4455", "password": "", "inputs": [], "outputs": []},
            "streamerbot": {"enabled": False, "address": "127.0.0.1:8080", "password": ""},
            "profiles": [{"id": uid(), "name": "Main", "panels": [
                {"id": uid(), "title": "OBS Stats & Audio", "type": "obs", "page": 1},
                {"id": uid(), "title": "To Do", "type": "todo", "page": 1, "items": [
                    "Set up game category", "Set up stream title", "Start bots", "Turn on camera",
                    "Add/Edit these from Waydock's settings"]}]}]}


def load_config():
    try:
        with open(CONFIG) as f:
            cfg = json.load(f)
        assert cfg.get("profiles")
    except (OSError, ValueError, AssertionError):
        return default_config()
    d = default_config()
    if cfg.get("toggle_mode") not in ("hide", "plasma"):
        cfg["toggle_mode"] = "hide"  # also retires the unreliable transparency mode
    cfg.pop("toggle_opacity", None)
    for k, v in d["thresholds"].items():
        cfg.setdefault("thresholds", {}).setdefault(k, v)
    o = cfg.setdefault("obs", {})
    for k, v in d["obs"].items():
        o.setdefault(k, v)
    for k, v in d["streamerbot"].items():
        cfg.setdefault("streamerbot", {}).setdefault(k, v)
    for pr in cfg["profiles"]:  # drop panel types this version doesn't know (e.g. removed ones)
        pr["panels"] = [p for p in pr.get("panels", []) if p.get("type") in PANEL_TYPES]
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, mode=0o700, exist_ok=True)
    write_private_json(CONFIG, cfg)
    log("config saved")


def write_private_json(path, data):
    """Write atomically, with mode 600 from the moment credentials reach disk."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, temporary = tempfile.mkstemp(prefix='.waydock-', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


PROFILE_FIELDS = ('id', 'name', 'panels')
PANEL_FIELDS = ('id', 'title', 'type', 'page', 'zoom', 'url', 'login', 'css', 'chat_emotes', 'items')


def public_profile(profile):
    """Only documented profile/panel fields belong in a shareable export."""
    result = {k: profile[k] for k in PROFILE_FIELDS if k in profile}
    result['panels'] = [{k: p[k] for k in PANEL_FIELDS if k in p} for p in profile['panels']]
    return result


def validate_profile_import(data):
    """Reject malformed input before dialogs or saved settings are changed."""
    def invalid(message):
        raise ValueError(message)

    def identifier(value):
        if value is None:
            return uid()
        if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
            invalid('Invalid profile or panel ID.')
        return value

    if not isinstance(data, dict) or not isinstance(data.get('profiles'), list) or not data['profiles']:
        invalid('This file must contain a non-empty profiles list.')
    if 'format' in data and data['format'] != 1:
        invalid('Unsupported profile export format.')
    if 'app' in data and data['app'] != APP:
        invalid('This export belongs to another application.')
    if 'zoom' in data and (type(data['zoom']) is not int or not 25 <= data['zoom'] <= 500):
        invalid('Global zoom must be between 25 and 500 percent.')
    profiles, profile_ids = [], set()
    for raw in data['profiles']:
        if not isinstance(raw, dict) or not isinstance(raw.get('name'), str) or not raw['name'].strip():
            invalid('Each profile must have a name.')
        if not isinstance(raw.get('panels'), list):
            invalid('Each profile must contain a panels list.')
        profile = dict(id=identifier(raw.get('id')), name=raw['name'], panels=[])
        if profile['id'] in profile_ids:
            invalid('Duplicate profile IDs in export.')
        profile_ids.add(profile['id'])
        panel_ids = set()
        for raw_panel in raw['panels']:
            if not isinstance(raw_panel, dict) or not isinstance(raw_panel.get('type'), str):
                invalid('Each panel must be an object with a type.')
            if raw_panel['type'] not in PANEL_TYPES:
                continue  # retain compatibility with removed/future panel types
            panel = {k: raw_panel[k] for k in PANEL_FIELDS if k in raw_panel}
            panel['id'] = identifier(panel.get('id'))
            if panel['id'] in panel_ids:
                invalid('Duplicate panel IDs in a profile.')
            panel_ids.add(panel['id'])
            panel.setdefault('title', PANEL_TYPES[panel['type']])
            for key in ('title', 'url', 'login', 'css'):
                if key in panel and not isinstance(panel[key], str):
                    invalid(f'Panel {key} must be text.')
            for key, low, high in (('page', 1, 9), ('zoom', 25, 500)):
                if key in panel and (type(panel[key]) is not int or not low <= panel[key] <= high):
                    invalid(f'Panel {key} must be between {low} and {high}.')
            if 'chat_emotes' in panel and not isinstance(panel['chat_emotes'], bool):
                invalid('Third-party emotes must be on or off.')
            if 'items' in panel and (not isinstance(panel['items'], list) or
                                     any(not isinstance(item, str) for item in panel['items'])):
                invalid('To-do items must be a list of text entries.')
            profile['panels'].append(panel)
        layouts = raw.get('layouts', {})
        if not isinstance(layouts, dict):
            invalid('Layouts must be an object.')
        for page, encoded in layouts.items():
            if page not in tuple(str(n) for n in range(1, 10)) or not isinstance(encoded, str):
                invalid('Invalid saved layout page.')
            base64.b64decode(encoded, validate=True)
        profile['layouts'] = dict(layouts)
        profiles.append(profile)
    return profiles


# Both panels below run inside a web view and talk to OBS / Streamer.bot over WebSocket from there.
# window.__diag is read by Help → Diagnostics.
OBS_HTML = r"""<!DOCTYPE html><meta charset=utf-8><style>
body{margin:0;background:#18181b;color:#efeff1;font:14px system-ui,sans-serif;overflow:auto}
.mic{display:flex;justify-content:space-between;gap:10px;padding:8px 12px;font-weight:700;border-bottom:1px solid #18181b}
.mic.on{background:#12351f;color:#2ecc71}.mic.muted{background:#451616;color:#e74c3c}.mic.unk{background:#26262c;color:#adadb8}.mic.warn{background:#4a3b0f}
#st{display:grid;grid-template-columns:1fr auto;gap:2px 12px;padding:8px 12px;font-variant-numeric:tabular-nums}
.k{color:#adadb8}.v{text-align:right;font-weight:600}.ok{color:#2ecc71}.warn{color:#f5b400}.bad{color:#e74c3c}
#conn{padding:4px 12px;font-size:11px;color:#adadb8}
</style><div id=mics></div><div id=st></div><div id=conn></div>
<script>
const C=__CFG__,IN=C.inputs||[],OUT=C.outputs||[],$=i=>document.getElementById(i),mute={},outs={};
const D=window.__diag={state:'connecting'};
const esc=s=>s.replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const sha=async s=>btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s)))));
let ws,ok=false,n=0,pend={},last=null,fps=60,uptime,busy=false;
const req=(t,d)=>new Promise((res,rej)=>{if(!ok)return rej();const r=String(++n);pend[r]={res,rej};ws.send(JSON.stringify({op:6,d:{requestType:t,requestId:r,requestData:d}}))});
const row=(name,cls,txt)=>`<div class="mic ${cls}"><span>${esc(name)}</span><span>${txt}</span></div>`;
function draw(){
  $('mics').innerHTML=IN.map(x=>{const v=mute[x];return row(x,v==null?'unk':v?'muted':'on',v==null?'?':v?'🔇 MUTED':'🔊 ON')}).concat(
    OUT.map(x=>{const v=outs[x];return row(x,v==null?'unk':v.rc?'warn':v.on?'on':'unk',v==null?'?':v.rc?'RECONNECTING':v.on?'● ACTIVE':'off')})).join('')}
async function poll(){
  for(const x of IN){try{mute[x]=(await req('GetInputMute',{inputName:x})).inputMuted}catch{mute[x]=null}}
  for(const x of OUT){try{const r=await req('GetOutputStatus',{outputName:x});outs[x]={on:r.outputActive,rc:r.outputReconnecting}}catch{outs[x]=null}}
  draw()}
function connect(){
  $('conn').textContent='OBS: connecting…';D.state='connecting';
  try{ws=new WebSocket(C.url,'obswebsocket.json')}catch(e){D.error=String(e);return setTimeout(connect,4000)}
  ws.onmessage=async m=>{const{op,d}=JSON.parse(m.data);
    if(op===0){const i={rpcVersion:1,eventSubscriptions:72}; // Inputs + Outputs events
      if(d.authentication)i.authentication=await sha(await sha(C.password+d.authentication.salt)+d.authentication.challenge);
      ws.send(JSON.stringify({op:1,d:i}))}
    else if(op===2){ok=true;D.state='connected';$('conn').textContent='OBS: connected';poll();
      req('GetVideoSettings').then(v=>{fps=v.fpsNumerator/v.fpsDenominator}).catch(()=>{});
      req('GetVersion').then(v=>{D.obs=v.obsVersion;D.websocket=v.obsWebSocketVersion;D.platform=v.platform}).catch(()=>{})}
    else if(op===5&&d.eventType==='InputMuteStateChanged'&&IN.includes(d.eventData.inputName)){mute[d.eventData.inputName]=d.eventData.inputMuted;draw()}
    else if(op===5&&d.eventType==='StreamStateChanged'){uptime.streamEvent(d.eventData.outputState)}
    else if(op===5&&d.eventType==='OutputStateChanged'&&OUT.includes(d.eventData.outputName)){outs[d.eventData.outputName]={on:d.eventData.outputActive,rc:/RECONNECTING/.test(d.eventData.outputState)};draw()}
    else if(op===7){const p=pend[d.requestId];if(p){delete pend[d.requestId];d.requestStatus.result?p.res(d.responseData||{}):p.rej()}}};
  ws.onclose=e=>{ok=false;uptime.disconnected();Object.values(pend).forEach(p=>p.rej());pend={};last=null;D.state='disconnected (code '+e.code+')';$('conn').textContent='OBS: not connected (retrying)';
    IN.forEach(x=>mute[x]=null);OUT.forEach(x=>outs[x]=null);draw();$('st').innerHTML='';setTimeout(connect,4000)};
}
// Colour limits come from Settings (defaults = OBS's own stats window).
const T=C.thresholds,pct=(a,b)=>b?100*a/b:0,lvl=p=>p>T.frames_bad?'bad':p>T.frames_warn?'warn':'ok';
async function tick(){
  if(!ok||busy||!uptime)return;
  busy=true;
  try{
    const [s,t]=await Promise.all([req('GetStats'),req('GetStreamStatus')]);
    const now=Date.now();let kbps=null;
    if(last&&t.outputActive&&t.outputBytes>=last.b)kbps=(t.outputBytes-last.b)*8/1000/((now-last.t)/1000);
    last={b:t.outputBytes,t:now};
    const dp=pct(t.outputSkippedFrames,t.outputTotalFrames),mp=pct(s.renderSkippedFrames,s.renderTotalFrames),ep=pct(s.outputSkippedFrames,s.outputTotalFrames);
    const clock=await new Promise(resolve=>uptime.status(t.outputActive,t.outputDuration,t.outputReconnecting,resolve));
    D.uptime=clock;
    const fr=(a,b,p)=>`<span class="${lvl(p)}">${a} / ${b} (${p.toFixed(2)}%)</span>`;
    const iv=1000/fps,fc=s.activeFps<T.fps_bad/100*fps?'bad':s.activeFps<T.fps_warn/100*fps?'warn':'ok',rc=s.averageFrameRenderTime>T.render_bad/100*iv?'bad':s.averageFrameRenderTime>T.render_warn/100*iv?'warn':'ok';
    const rows=[['Stream',t.outputActive?'<span class=ok>LIVE</span>':'offline'],['Uptime',`<span title="${esc(clock.source)}">${esc(clock.text)}</span>`],
      ['Bitrate',kbps==null?'–':kbps.toFixed(0)+' kb/s'],['Dropped frames (network)',fr(t.outputSkippedFrames,t.outputTotalFrames,dp)],
      ['Missed frames (rendering lag)',fr(s.renderSkippedFrames,s.renderTotalFrames,mp)],['Skipped frames (encoding lag)',fr(s.outputSkippedFrames,s.outputTotalFrames,ep)],
      ['Congestion',(t.outputCongestion*100).toFixed(0)+'%'],['FPS',`<span class="${fc}">${s.activeFps.toFixed(1)}</span>`],
      ['Frame render time',`<span class="${rc}">${s.averageFrameRenderTime.toFixed(1)} ms</span>`],
      ['CPU',s.cpuUsage.toFixed(1)+'%'],['Memory',s.memoryUsage.toFixed(0)+' MB'],['Disk free',(s.availableDiskSpace/1024).toFixed(1)+' GB']];
    if(t.outputReconnecting)rows.unshift(['','<span class=bad>RECONNECTING</span>']);
    $('st').innerHTML=rows.map(([k,v])=>`<span class=k>${k}</span><span class=v>${v}</span>`).join('');
  }catch{}finally{busy=false}
}
draw();setInterval(tick,1000);setInterval(poll,5000);
new QWebChannel(qt.webChannelTransport,channel=>{uptime=channel.objects.uptime;connect()});
</script>"""

SBOT_HTML = r"""<!DOCTYPE html><meta charset=utf-8><style>
body{margin:0;background:#18181b;color:#efeff1;font:13px system-ui,sans-serif}
#hd{position:sticky;top:0;display:flex;justify-content:space-between;align-items:center;padding:5px 10px;background:#26262c;font-size:11px;color:#adadb8}
#hd button{background:none;color:#adadb8;border:1px solid #3a3a44;border-radius:4px;padding:1px 8px;cursor:pointer}
.ev{display:flex;flex-wrap:wrap;gap:4px 8px;padding:6px 10px;border-bottom:1px solid #26262c;align-items:baseline}
.t{color:#adadb8;font-variant-numeric:tabular-nums}.src{font-size:10px;background:#3a3a44;border-radius:3px;padding:0 4px}
.ty{color:#bf94ff}.dt{color:#adadb8}.empty{padding:14px;color:#adadb8}
</style><div id=hd><span id=conn></span><button onclick="hist=[];save();render()">Clear</button></div><div id=list></div>
<script>
const C=__CFG__,$=i=>document.getElementById(i),KEY='sbHistory.v1',MAX=200;
const D=window.__diag={state:'connecting',events:0};
let hist=[];try{hist=JSON.parse(localStorage.getItem(KEY)||'[]')}catch{}
const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(hist.slice(0,MAX)))}catch{}};
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const sha=async s=>btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s)))));
const g=(o,p)=>p.split('.').reduce((a,k)=>a==null?a:a[k],o);
// events we ask for (only those this Streamer.bot version actually offers are subscribed)
const WANT={Twitch:['Follow','Cheer','Sub','ReSub','GiftSub','GiftBomb','Raid','RewardRedemption','HypeTrainStart','HypeTrainEnd'],
            YouTube:['NewSubscriber','SuperChat','SuperSticker','NewSponsor','MemberMileStone','MembershipGift']};
// payload field names differ per event; this is best effort, hover an entry to see the raw data
function summarize(type,d){
  d=d||{};const parts=[];
  const who=['displayName','user.display','user.name','message.displayName','userName','fromBroadcasterUserName','username','name'].map(p=>g(d,p)).find(v=>typeof v==='string'&&v)||'';
  const bits=g(d,'message.bits')??d.bits;if(bits)parts.push(bits+' bits');
  const tier=d.subTier||d.tier;if(tier)parts.push(String(tier));
  if(d.viewers)parts.push(d.viewers+' viewers');
  const rw=g(d,'reward.title')||d.rewardTitle;if(rw)parts.push(rw);
  const gc=d.total||d.gifts||d.recipientCount;if(gc&&/Gift/.test(type))parts.push(gc+' gifts');
  const mo=d.cumulativeMonths||d.cumulative;if(mo)parts.push(mo+' months');
  const msg=g(d,'message.message')||(typeof d.message==='string'?d.message:'');if(msg)parts.push('“'+msg.slice(0,120)+'”');
  return{who,detail:parts.join(' · ')};
}
function render(){$('list').innerHTML=hist.length?hist.map(e=>`<div class=ev title="${esc(e.raw)}"><span class=t>${new Date(e.t).toLocaleTimeString()}</span><span class=src>${esc(e.src)}</span><b class=ty>${esc(e.type)}</b><span>${esc(e.who)}</span><span class=dt>${esc(e.detail)}</span></div>`).join(''):'<div class=empty>No events yet</div>'}
function add(j){const s=summarize(j.event.type,j.data);D.events++;
  hist.unshift({t:Date.now(),src:j.event.source,type:j.event.type,who:s.who,detail:s.detail,raw:JSON.stringify(j.data||{}).slice(0,600)});
  hist=hist.slice(0,MAX);save();render()}
function connect(){
  $('conn').textContent='Streamer.bot: connecting…';D.state='connecting';
  let ws;try{ws=new WebSocket('ws://'+C.address+'/')}catch(e){D.error=String(e);return setTimeout(connect,5000)}
  const send=o=>ws.send(JSON.stringify(o)),start=()=>send({request:'GetEvents',id:'ev'});
  ws.onmessage=async m=>{const j=JSON.parse(m.data);
    if(j.request==='Hello'){D.info=j.info||null;
      if(j.authentication){const sec=await sha(C.password+j.authentication.salt);send({request:'Authenticate',id:'auth',authentication:await sha(sec+j.authentication.challenge)})}
      else start()}
    else if(j.id==='auth'){if(j.status==='ok')start();else{D.state='authentication failed';$('conn').textContent='Streamer.bot: wrong password'}}
    else if(j.id==='ev'){const sub={},av=j.events||{};
      for(const [src,names] of Object.entries(WANT)){const k=Object.keys(av).find(x=>x.toLowerCase()===src.toLowerCase());if(!k)continue;
        const l=av[k].filter(x=>names.some(w=>w.toLowerCase()===x.toLowerCase()));if(l.length)sub[k]=l}
      send({request:'Subscribe',id:'sub',events:sub})}
    else if(j.id==='sub'){D.state=j.status==='ok'?'subscribed':'subscribe failed';D.subscribed=j.events;
      $('conn').textContent=j.status==='ok'?'Streamer.bot: connected':'Streamer.bot: subscribe failed'}
    else if(j.event&&j.event.source)add(j)};
  ws.onclose=()=>{D.state='disconnected';$('conn').textContent='Streamer.bot: not connected (retrying)';setTimeout(connect,5000)};
}
render();connect();
</script>"""


class TodoWidget(QWidget):
    """Checklist: click anywhere on a row to (un)check it; scrolls when too small. Ticks persist."""

    def __init__(self, items, key, settings):
        super().__init__()
        self.settings, self.key = settings, key
        try:
            done = set(json.loads(settings.value(key, "[]")))
        except ValueError:
            done = set()
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list.setWordWrap(True)
        self.list.setStyleSheet("QListWidget::item{padding:5px}")
        for t in items:
            it = QListWidgetItem(t)
            # the default flags make the checkbox toggle itself, which together with our own click handler
            # toggled twice (= no change) when the box was clicked; only our handler may toggle
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if t in done else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.itemClicked.connect(self.toggle)
        self.info = QLabel()
        btn = QPushButton("Uncheck all")
        btn.clicked.connect(self.clear)
        top = QHBoxLayout()
        top.addWidget(self.info, 1)
        top.addWidget(btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addLayout(top)
        lay.addWidget(self.list)
        self.persist()

    def toggle(self, it):
        on = it.checkState() != Qt.CheckState.Checked
        it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.persist()

    def clear(self):
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.CheckState.Unchecked)
        self.persist()

    def persist(self):
        done = [self.list.item(i).text() for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]
        self.settings.setValue(self.key, json.dumps(done))
        self.info.setText(f"{len(done)} / {self.list.count()} done")


# ---- talking to OBS from Python (only for the "Fetch from OBS" dialog) ---------------------------
class ObsError(Exception):
    pass


class ObsSession:
    """Minimal blocking obs-websocket v5 client (pumps the Qt event loop while waiting)."""

    def __init__(self, url, password):
        self.url, self.pw = url, password
        self.ws = QWebSocket()
        self.ready = self.closed = False
        self.err, self.res, self.n = "", {}, 0
        self.ws.textMessageReceived.connect(self.on_msg)
        self.ws.disconnected.connect(lambda: setattr(self, "closed", True))
        self.ws.errorOccurred.connect(lambda *_: setattr(self, "err", self.ws.errorString()))

    def pump(self, cond, ms):
        end = time.monotonic() + ms / 1000
        while not cond() and not self.closed and time.monotonic() < end:
            QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        return cond()

    def open(self):
        opts = QWebSocketHandshakeOptions()
        opts.setSubprotocols(["obswebsocket.json"])
        self.ws.open(QNetworkRequest(QUrl(self.url)), opts)
        if not self.pump(lambda: self.ready, 5000):
            raise ObsError(self.err or "could not connect (wrong URL/password, or the WebSocket server is off in OBS)")

    def on_msg(self, text):
        m = json.loads(text)
        op, d = m["op"], m["d"]
        if op == 0:
            ident = {"rpcVersion": 1, "eventSubscriptions": 0}
            a = d.get("authentication")
            if a:
                b64 = lambda b: base64.b64encode(b).decode()
                secret = b64(hashlib.sha256((self.pw + a["salt"]).encode()).digest())
                ident["authentication"] = b64(hashlib.sha256((secret + a["challenge"]).encode()).digest())
            self.ws.sendTextMessage(json.dumps({"op": 1, "d": ident}))
        elif op == 2:
            self.ready = True
        elif op == 7:
            self.res[d["requestId"]] = d

    def call(self, typ, data=None):
        self.n += 1
        rid = str(self.n)
        self.ws.sendTextMessage(json.dumps({"op": 6, "d": {"requestType": typ, "requestId": rid, "requestData": data or {}}}))
        if not self.pump(lambda: rid in self.res, 4000):
            raise ObsError("OBS did not answer")
        d = self.res.pop(rid)
        if not d["requestStatus"]["result"]:
            raise ObsError(d["requestStatus"].get("comment", "request failed"))
        return d.get("responseData") or {}

    def close(self):
        self.ws.close()


def fetch_obs_lists(url, password):
    """Returns the audio inputs and the outputs known to OBS as lists of (name, kind)."""
    s = ObsSession(url, password)
    try:
        s.open()
        inputs = []
        for i in s.call("GetInputList").get("inputs", []):
            try:
                s.call("GetInputMute", {"inputName": i["inputName"]})  # only audio inputs can answer this
                inputs.append((i["inputName"], i.get("inputKind", "")))
            except ObsError:
                pass
        outputs = [(o["outputName"], o.get("outputKind", "")) for o in s.call("GetOutputList").get("outputs", [])]
        return {"inputs": inputs, "outputs": outputs}
    finally:
        s.close()


def checklist(items, checked):
    """QListWidget of (label, value) pairs with checkboxes."""
    lw = QListWidget()
    for label, value in items:
        it = QListWidgetItem(label)
        it.setData(Qt.ItemDataRole.UserRole, value)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if value in checked else Qt.CheckState.Unchecked)
        lw.addItem(it)
    return lw


def checked_values(lw):
    return [lw.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lw.count())
            if lw.item(i).checkState() == Qt.CheckState.Checked]


class ObsPickDialog(QDialog):
    def __init__(self, data, cur_in, cur_out, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose what to show from OBS")
        self.resize(520, 560)

        def entries(found, cur):
            names = {n for n, _ in found}
            return [(f"{n}   ({k})", n) for n, k in found] + [(f"{c}   (not found in OBS)", c) for c in cur if c not in names]

        self.lin = checklist(entries(data["inputs"], cur_in), cur_in)
        self.lout = checklist(entries(data["outputs"], cur_out), cur_out)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Audio inputs (mute status):"))
        lay.addWidget(self.lin)
        lay.addWidget(QLabel("Outputs (active / inactive: stream, recording, virtual camera, …):"))
        lay.addWidget(self.lout)
        lay.addWidget(bb)

    def picked(self):
        return checked_values(self.lin), checked_values(self.lout)


class PickDialog(QDialog):
    """Pick some of a list of names (used by profile export / import)."""

    def __init__(self, title, text, names, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(460, 380)
        self.lw = checklist([(n, i) for i, n in enumerate(names)], set(range(len(names))))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        lay.addWidget(self.lw)
        lay.addWidget(bb)

    def picked(self):
        return checked_values(self.lw)


PANEL_CLIPBOARD = {"panel": None}  # lives as long as the program, so it survives closing Settings


class SettingsDialog(QDialog):
    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_TITLE} – Settings")
        self.resize(1000, 700)
        self.cfg = json.loads(json.dumps(cfg))
        self.loading = True
        self.duplicates = []  # (new profile id, source profile id): their saved layouts get copied on save
        self.note = QLabel()
        o, sb = self.cfg["obs"], self.cfg["streamerbot"]

        self.o_url, self.o_pw = QLineEdit(o["url"]), QLineEdit(o["password"])
        self.o_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.o_inputs, self.o_outputs = QPlainTextEdit("\n".join(o["inputs"])), QPlainTextEdit("\n".join(o["outputs"]))
        self.o_inputs.setPlaceholderText("One OBS audio input per line (names exactly as in OBS)")
        self.o_outputs.setPlaceholderText("One OBS output per line (stream, recording, …)")
        for w in (self.o_inputs, self.o_outputs):
            w.setMaximumHeight(64)
        fetch = QPushButton("Fetch inputs and outputs from OBS…")
        fetch.setToolTip(TIP["fetch"])
        fetch.clicked.connect(self.fetch_obs)
        of = self.of = QFormLayout()
        of.addRow("WebSocket URL", self.o_url)
        of.addRow("Password", self.o_pw)
        of.addRow("Audio inputs", self.o_inputs)
        of.addRow("Outputs", self.o_outputs)
        of.addRow(fetch)
        obs_box = QGroupBox("OBS connection")
        obs_box.setLayout(of)

        self.sb_box = QGroupBox("Streamer.bot integration (event history panel) – untested")
        self.sb_box.setCheckable(True)
        self.sb_box.setChecked(sb["enabled"])
        self.sb_addr, self.sb_pw = QLineEdit(sb["address"]), QLineEdit(sb["password"])
        self.sb_pw.setEchoMode(QLineEdit.EchoMode.Password)
        sf = self.sf = QFormLayout()
        sf.addRow("WebSocket address", self.sb_addr)
        sf.addRow("Password (if set)", self.sb_pw)
        hint = QLabel("Needs the WebSocket Server enabled in Streamer.bot (Servers/Clients → WebSocket Server).\n"
                      "When unchecked, the panel type is hidden and nothing connects.\n"
                      "This integration has not been tested against a real Streamer.bot yet.")
        hint.setWordWrap(True)
        sf.addRow(hint)
        self.sb_box.setLayout(sf)
        top = QHBoxLayout()
        top.addWidget(obs_box, 3)
        top.addWidget(self.sb_box, 2)

        th = self.cfg["thresholds"]
        self.th = {}
        grid = QGridLayout()
        for r, (tipkey, label, kw, kb, unit) in enumerate([
                ("th_frames", "Dropped / missed / skipped frames: yellow above, red above", "frames_warn", "frames_bad", "% of frames"),
                ("th_fps", "FPS: yellow below, red below", "fps_warn", "fps_bad", "% of target FPS"),
                ("th_render", "Frame render time: yellow above, red above", "render_warn", "render_bad", "% of frame interval")]):
            lbl = QLabel(label)
            lbl.setToolTip(TIP[tipkey])
            grid.addWidget(lbl, r, 0)
            for c, key in ((1, kw), (2, kb)):
                sp = QDoubleSpinBox()
                sp.setRange(0, 1000)
                sp.setDecimals(1)
                sp.setValue(th[key])
                sp.setToolTip(TIP[tipkey])
                self.th[key] = sp
                grid.addWidget(sp, r, c)
            grid.addWidget(QLabel(unit), r, 3)
        reset = QPushButton("Reset to OBS defaults")
        reset.clicked.connect(lambda: [self.th[k].setValue(v) for k, v in TH_DEFAULT.items()])
        grid.addWidget(reset, 0, 4)
        th_box = QGroupBox("OBS stat colors (OBS panel)")
        th_box.setLayout(grid)

        self.toggle_mode = QComboBox()
        self.toggle_mode.addItem("Hide window (default)", "hide")
        self.toggle_mode.addItem("Minimize / restore (KDE Plasma)", "plasma")
        self.toggle_mode.setCurrentIndex(max(0, self.toggle_mode.findData(self.cfg.get("toggle_mode", "hide"))))
        self.toggle_form = QFormLayout()
        self.toggle_form.addRow("Toggle mode", self.toggle_mode)
        toggle_hint = QLabel("On KDE Plasma, Minimize / restore keeps keyboard focus with your current application. "
                            "You can still click Waydock to interact normally. Other desktops use Hide window.")
        toggle_hint.setWordWrap(True)
        self.toggle_form.addRow(toggle_hint)
        toggle_box = QGroupBox("Dashboard toggle")
        toggle_box.setLayout(self.toggle_form)

        self.pl, self.ql = QListWidget(), QListWidget()
        self.f_title, self.f_type, self.f_page, self.f_zoom = QLineEdit(), QComboBox(), QSpinBox(), QSpinBox()
        self.f_page.setRange(1, 9)
        self.f_zoom.setRange(25, 500)
        self.f_zoom.setSingleStep(5)
        self.f_zoom.setSuffix(" %")
        self.f_url, self.f_login = QLineEdit(), QLineEdit()
        self.f_emotes = QCheckBox("Show in chat messages")
        self.f_url.setPlaceholderText("https://…")
        self.f_login.setPlaceholderText("default")
        self.f_css = QPlainTextEdit()
        self.f_css.setPlaceholderText("Custom CSS applied to this page, e.g.\n.some-banner { display: none; }")
        self.f_items = QPlainTextEdit()
        self.f_items.setPlaceholderText("One item per line")
        self.form = QFormLayout()
        for label, w in [("Title", self.f_title), ("Type", self.f_type), ("Page", self.f_page), ("Zoom", self.f_zoom),
                         ("URL", self.f_url), ("Browser session", self.f_login), ("Third-party emotes", self.f_emotes),
                         ("Custom CSS", self.f_css), ("Items", self.f_items)]:
            self.form.addRow(label, w)
        fw = QWidget()
        fw.setLayout(self.form)

        for p in self.cfg["profiles"]:
            self._pitem(p)
        self.pl.currentRowChanged.connect(self.pick_profile)
        self.ql.currentRowChanged.connect(self.pick_panel)
        self.pl.itemChanged.connect(self.rename)
        self.sb_box.toggled.connect(lambda *_: self.refresh_types())
        for w in (self.f_title, self.f_url, self.f_login):
            w.textChanged.connect(self.edited)
        for w in (self.f_items, self.f_css):
            w.textChanged.connect(self.edited)
        self.f_type.currentIndexChanged.connect(self.edited)
        self.f_page.valueChanged.connect(self.edited)
        self.f_zoom.valueChanged.connect(self.edited)
        self.f_emotes.toggled.connect(self.edited)

        cols = QHBoxLayout()
        cols.addLayout(self._col("Profiles (double-click to rename)", self.pl, self.add_profile, self.del_profile,
                                 extra=[("Duplicate", self.dup_profile)]), 1)
        cols.addLayout(self._col("Panels", self.ql, self.add_panel, self.del_panel, self.move_panel,
                                 extra=[("Copy", self.copy_panel), ("Paste", self.paste_panel)]), 1)
        cols.addWidget(fw, 2)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(th_box)
        lay.addWidget(toggle_box)
        lay.addLayout(cols, 1)
        lay.addWidget(self.note)
        lay.addWidget(bb)
        self.loading = False
        self.apply_tips()
        self.pl.setCurrentRow(0)
        self.pick_panel()

    def apply_tips(self):
        pairs = [("obs_url", self.o_url), ("obs_password", self.o_pw), ("obs_inputs", self.o_inputs), ("obs_outputs", self.o_outputs),
                 ("sb_addr", self.sb_addr), ("sb_pw", self.sb_pw), ("panel_title", self.f_title), ("panel_type", self.f_type),
                 ("panel_page", self.f_page), ("panel_zoom", self.f_zoom), ("panel_url", self.f_url), ("panel_session", self.f_login),
                 ("panel_emotes", self.f_emotes), ("panel_css", self.f_css), ("panel_items", self.f_items),
                 ("toggle_mode", self.toggle_mode)]
        for key, w in pairs:
            w.setToolTip(TIP[key])
            for form in (self.of, self.sf, self.form, self.toggle_form):  # the label gets the same tooltip
                lab = form.labelForField(w)
                if lab:
                    lab.setToolTip(TIP[key])
        self.sb_box.setToolTip(TIP["sb_enable"])
        self.pl.setToolTip(TIP["profiles"])

    def fetch_obs(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            data = fetch_obs_lists(self.o_url.text().strip(), self.o_pw.text())
        except Exception as e:  # noqa: BLE001 - show any failure to the user
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "OBS", f"Could not fetch from OBS:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        split = lambda w: [x.strip() for x in w.toPlainText().splitlines() if x.strip()]
        dlg = ObsPickDialog(data, split(self.o_inputs), split(self.o_outputs), self)
        if dlg.exec():
            ins, outs = dlg.picked()
            self.o_inputs.setPlainText("\n".join(ins))
            self.o_outputs.setPlainText("\n".join(outs))

    def _col(self, title, lw, add, rem, move=None, extra=()):
        c = QVBoxLayout()
        c.addWidget(QLabel(title))
        c.addWidget(lw)
        row = QHBoxLayout()
        buttons = [("+", add), ("−", rem)] + ([("▲", lambda: move(-1)), ("▼", lambda: move(1))] if move else []) + list(extra)
        noun = "profile" if lw is self.pl else "panel"
        tips = {"+": f"Add a new {noun}.", "−": f"Remove the selected {noun}.", "▲": "Move the selected panel up (earlier in the default arrangement).",
                "▼": "Move the selected panel down.", "Duplicate": TIP["dup"], "Copy": TIP["copy"], "Paste": TIP["paste"]}
        for text, fn in buttons:
            b = QPushButton(text)
            b.setToolTip(tips.get(text, ""))
            b.clicked.connect(lambda _=False, fn=fn: fn())
            row.addWidget(b)
        c.addLayout(row)
        return c

    def profile(self):
        r = self.pl.currentRow()
        return self.cfg["profiles"][r] if 0 <= r < len(self.cfg["profiles"]) else None

    def panel(self):
        pr, r = self.profile(), self.ql.currentRow()
        return pr["panels"][r] if pr and 0 <= r < len(pr["panels"]) else None

    def _pitem(self, p):
        it = QListWidgetItem(p["name"])
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        self.pl.addItem(it)

    def add_profile(self):
        p = {"id": uid(), "name": "New profile", "panels": []}
        self.cfg["profiles"].append(p)
        self.loading = True
        self._pitem(p)
        self.loading = False
        self.pl.setCurrentRow(self.pl.count() - 1)

    def del_profile(self):
        r = self.pl.currentRow()
        if r >= 0 and len(self.cfg["profiles"]) > 1:
            del self.cfg["profiles"][r]
            self.pl.takeItem(r)
            self.pick_profile()

    def dup_profile(self):
        src = self.profile()
        if src is None:
            return
        name, ok = QInputDialog.getText(self, "Duplicate profile", "Name of the new profile:", text=f"{src['name']} copy")
        if not ok or not name.strip():
            return
        # panel ids stay the same, so the saved arrangement of the source can be copied as well
        p = {"id": uid(), "name": name.strip(), "panels": json.loads(json.dumps(src["panels"]))}
        self.cfg["profiles"].append(p)
        self.duplicates.append((p["id"], src["id"]))
        self.loading = True
        self._pitem(p)
        self.loading = False
        self.pl.setCurrentRow(self.pl.count() - 1)
        self.note.setText(f"Created “{p['name']}” with {len(p['panels'])} panel(s) copied from “{src['name']}”.")

    def copy_panel(self):
        p = self.panel()
        if p:
            PANEL_CLIPBOARD["panel"] = json.loads(json.dumps(p))
            self.note.setText(f"Copied “{p['title']}”. Select another profile and press Paste.")

    def paste_panel(self):
        c, pr = PANEL_CLIPBOARD["panel"], self.profile()
        if c is None:
            self.note.setText("Nothing copied yet: select a panel and press Copy first.")
            return
        if pr is None:
            return
        p = json.loads(json.dumps(c))
        p["id"] = uid()
        pr["panels"].append(p)
        self.loading = True
        self.ql.addItem(p["title"])
        self.loading = False
        self.ql.setCurrentRow(self.ql.count() - 1)
        self.note.setText(f"Pasted “{p['title']}” into “{pr['name']}”.")

    def rename(self, it):
        if not self.loading:
            self.cfg["profiles"][self.pl.row(it)]["name"] = it.text()

    def pick_profile(self, _=None):
        pr = self.profile()
        self.loading = True
        self.ql.clear()
        for p in (pr["panels"] if pr else []):
            self.ql.addItem(p["title"])
        self.loading = False
        if self.ql.count():
            self.ql.setCurrentRow(0)
        self.pick_panel()

    def add_panel(self):
        pr = self.profile()
        if pr is None:
            return
        p = {"id": uid(), "title": "New panel", "type": "web", "page": 1, "zoom": 100, "url": "", "login": "default", "css": "", "items": []}
        pr["panels"].append(p)
        self.loading = True
        self.ql.addItem(p["title"])
        self.loading = False
        self.ql.setCurrentRow(self.ql.count() - 1)

    def del_panel(self):
        pr, r = self.profile(), self.ql.currentRow()
        if pr and r >= 0:
            del pr["panels"][r]
            self.ql.takeItem(r)
            self.pick_panel()

    def move_panel(self, d):
        pr, r = self.profile(), self.ql.currentRow()
        s = r + d
        if pr and 0 <= r < len(pr["panels"]) and 0 <= s < len(pr["panels"]):
            pa = pr["panels"]
            pa[r], pa[s] = pa[s], pa[r]
            self.pick_profile()
            self.ql.setCurrentRow(s)

    def refresh_types(self, keep=None):
        """The Streamer.bot type is only offered while the integration is enabled."""
        cur = keep or self.f_type.currentData()
        was = self.loading
        self.loading = True
        self.f_type.clear()
        for k, label in PANEL_TYPES.items():
            if k != "streamerbot" or self.sb_box.isChecked() or cur == "streamerbot":
                self.f_type.addItem(label + (" (integration disabled)" if k == "streamerbot" and not self.sb_box.isChecked() else ""), k)
        self.f_type.setCurrentIndex(max(0, self.f_type.findData(cur)))
        self.loading = was

    def rows(self, t):
        web = t == "web"
        for w in (self.f_url, self.f_login, self.f_emotes, self.f_css):
            self.form.setRowVisible(w, web)
        self.form.setRowVisible(self.f_items, t == "todo")

    def pick_panel(self, _=None):
        p = self.panel()
        self.loading = True
        self.refresh_types(p["type"] if p else "web")
        for w in (self.f_title, self.f_type, self.f_page, self.f_zoom, self.f_url, self.f_login, self.f_emotes, self.f_css, self.f_items):
            w.setEnabled(p is not None)
        if p:
            self.f_title.setText(p["title"])
            self.f_page.setValue(p.get("page", 1))
            self.f_zoom.setValue(p.get("zoom", 100))
            self.f_url.setText(p.get("url", ""))
            self.f_login.setText(p.get("login", "default"))
            self.f_emotes.setChecked(p.get("chat_emotes") is True)
            self.f_css.setPlainText(p.get("css", ""))
            self.f_items.setPlainText("\n".join(p.get("items", [])))
        self.loading = False
        self.rows(p["type"] if p else None)

    def edited(self, *_):
        p = self.panel()
        if p is None or self.loading:
            return
        p.update(title=self.f_title.text(), type=self.f_type.currentData(), page=self.f_page.value(), zoom=self.f_zoom.value(),
                 url=self.f_url.text().strip(), login=self.f_login.text().strip() or "default", css=self.f_css.toPlainText(),
                 chat_emotes=self.f_emotes.isChecked(),
                 items=[x.strip() for x in self.f_items.toPlainText().splitlines() if x.strip()])
        self.ql.currentItem().setText(p["title"])
        self.rows(p["type"])

    def result(self):
        self.cfg["toggle_mode"] = self.toggle_mode.currentData()
        self.cfg.pop("toggle_opacity", None)
        split = lambda w: [x.strip() for x in w.toPlainText().splitlines() if x.strip()]
        self.cfg["obs"] = {"url": self.o_url.text().strip(), "password": self.o_pw.text(),
                           "inputs": split(self.o_inputs), "outputs": split(self.o_outputs)}
        v = {k: sp.value() for k, sp in self.th.items()}
        for k_warn, k_bad, low_is_bad in (("frames_warn", "frames_bad", False), ("render_warn", "render_bad", False), ("fps_warn", "fps_bad", True)):
            a, b = sorted((v[k_warn], v[k_bad]), reverse=low_is_bad)  # keep yellow before red
            v[k_warn], v[k_bad] = a, b
        self.cfg["thresholds"] = v
        self.cfg["streamerbot"] = {"enabled": self.sb_box.isChecked(), "address": self.sb_addr.text().strip() or "127.0.0.1:8080",
                                   "password": self.sb_pw.text()}
        return self.cfg


class Stub(QWidget):
    """Tiny window kept minimized in the taskbar while the dashboard is hidden;
    clicking its taskbar entry activates it, which brings the dashboard back."""
    activated = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} (hidden – click to show)")
        self.resize(300, 40)
        self.armed = False

    def show_minimized(self):
        self.armed = False
        self.showMinimized()
        QTimer.singleShot(800, lambda: setattr(self, "armed", True))  # ignore activation caused by showing

    def event(self, e):
        if e.type() == QEvent.Type.WindowActivate and self.armed:
            self.armed = False
            self.activated.emit()
        return super().event(e)


_web_profiles = {}
BETTERTTV_URL = "https://cdn.betterttv.net/betterttv.js"
CHAT_POPOUT_PATTERN = (r"https://(?:www\.twitch\.tv/popout/[a-zA-Z0-9_]+/chat|"
                       r"dashboard\.twitch\.tv/popout/u/[a-zA-Z0-9_]+/stream-manager/chat|"
                       r"(?:www|studio)\.youtube\.com/live_chat)/?")


def is_chat_popout(url):
    if not url.isValid() or url.userInfo() or url.port(443) != 443:
        return False
    path = url.path(QUrl.ComponentFormattingOption.FullyEncoded)
    return bool(re.fullmatch(CHAT_POPOUT_PATTERN, f"{url.scheme()}://{url.host()}{path}"))


def chat_emote_script(bundle):
    script = QWebEngineScript()
    script.setName("waydock-chat-emotes")
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    # The guard also checks the actual document after redirects and subsequent navigations.
    script.setSourceCode(r"""(() => {
        const route = new RegExp(__ROUTE__);
        if (window !== window.top || !route.test(location.origin + location.pathname)) return;
        if (window.BetterTTV || window.__betterttv) return;
        try {
            const settings = JSON.parse(localStorage.getItem('bttv_settings')) || {};
            // BTTV, animated, FFZ, 7TV and emote modifiers in BetterTTV's EmoteTypeFlags.
            const displayFlags = 1 | 2 | 4 | 16 | 32;
            const [flags, changed] = Array.isArray(settings.emotes) ? settings.emotes : [0, 0];
            settings.emotes = [flags | displayFlags, changed | displayFlags];
            settings.emoteMenu = 0;
            settings.emoteAutocomplete = false;
            settings.chatbotCommandAutocomplete = false;
            settings.autoJoinRaids = false;
            localStorage.setItem('bttv_settings', JSON.stringify(settings));
        } catch (error) {
            console.error('Waydock could not configure BetterTTV emotes', error);
        }

        // Qt executes the userscript directly. BetterTTV reads currentScript synchronously
        // to locate its stylesheet and other assets relative to the CDN script URL.
        Object.defineProperty(document, 'currentScript', {configurable: true, value: {src: __CDN__}});
        try {
            __BUNDLE__
        } finally {
            delete document.currentScript;
        }
    })();""".replace("__ROUTE__", json.dumps(f"^{CHAT_POPOUT_PATTERN}$"))
                  .replace("__CDN__", json.dumps(BETTERTTV_URL))
                  .replace("__BUNDLE__", bundle))
    return script


def web_profile(login):  # one persistent cookie store per login name
    if login not in _web_profiles:
        # parented to the app (not the window) so it outlives the pages that use it
        _web_profiles[login] = QWebEngineProfile(f"{APP}-{re.sub(r'[^A-Za-z0-9_-]', '_', login)}", QApplication.instance())
    return _web_profiles[login]


class LoggingPage(QWebEnginePage):
    """Web page that reports JavaScript errors to the diagnostics log."""

    def __init__(self, profile, parent, tag, local):
        super().__init__(profile, parent)
        self.tag, self.local = tag, local

    def javaScriptConsoleMessage(self, level, message, line, source):
        L = QWebEnginePage.JavaScriptConsoleMessageLevel
        if level == L.ErrorMessageLevel or (self.local and level == L.WarningMessageLevel):
            log(f"[{self.tag}] JS {level.name.replace('MessageLevel', '').lower()}: {message[:200]} ({source.rsplit('/', 1)[-1]}:{line})")


class ChatPage(LoggingPage):
    def __init__(self, profile, parent, tag, url):
        super().__init__(profile, parent, tag, False)
        self.chat_url = url

    @Slot(str)
    def load_chat(self, bundle):
        if bundle:
            self.scripts().insert(chat_emote_script(bundle))
        self.load(self.chat_url)


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_TITLE} – Help")
        self.resize(760, 680)
        h = [f"<h2>{APP_TITLE} help</h2><p>The same explanations show up as tooltips when you hover over a field in Settings. "
             "The Streamer.bot integration is untested.</p>"]
        for section, rows in FIELD_HELP:
            h.append(f"<h3>{htmllib.escape(section)}</h3><table cellpadding='4'>")
            h += [f"<tr><td valign='top'><b>{htmllib.escape(label)}</b></td><td>{htmllib.escape(text)}</td></tr>" for _, label, text in rows]
            h.append("</table>")
        h.append(HELP_EXTRA)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setHtml("".join(h))
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        lay = QVBoxLayout(self)
        lay.addWidget(tb)
        lay.addWidget(close)


class DiagDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(f"{APP_TITLE} – Diagnostics")
        self.resize(780, 580)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        mono = QFont("monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.text.setFont(mono)
        refresh, copy, close = QPushButton("Refresh"), QPushButton("Copy to clipboard"), QPushButton("Close")
        refresh.clicked.connect(self.refresh)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        close.clicked.connect(self.close)
        row = QHBoxLayout()
        row.addWidget(refresh)
        row.addWidget(copy)
        row.addStretch(1)
        row.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.text)
        lay.addLayout(row)
        self.refresh()

    def refresh(self):
        self.win.collect_diag(lambda t: self.text.setPlainText(t))


class ObsClockBridge(QObject):
    def __init__(self, clock, parent):
        super().__init__(parent)
        self.clock = clock

    @Slot(str)
    def streamEvent(self, state):
        self.clock.event(state)

    @Slot()
    def disconnected(self):
        self.clock.disconnect()

    @Slot(bool, float, bool, result='QVariantMap')
    def status(self, active, duration, reconnecting):
        return self.clock.update(active, duration, reconnecting)


class Dashboard(QMainWindow):
    betterttv_ready = Signal(str)

    def __init__(self, cfg, pid=None, reset=False, first_run=False):
        super().__init__()
        self.cfg, self.pid, self.page = cfg, pid, 1
        self.obs_clocks = {}  # shared by panels; survives profile changes/reloads
        self.shortcuts = GlobalShortcuts(self)
        self.shortcuts.activated.connect(self.dispatch_command)
        self.shortcuts.status_changed.connect(lambda text: log('global shortcuts: ' + text))
        self.shortcuts.enabled = cfg.get('portal_shortcuts', True)
        QApplication.instance().aboutToQuit.connect(self.shortcuts.stop)
        self.setDockNestingEnabled(True)
        self.settings = QSettings(APP, "layout")
        self.docks, self.panels, self.page_nums, self.load_state = [], [], [1], {}
        self.ghost, self.ghosted = False, []
        self.plasma = PlasmaToggle()
        self.zoom = int(self.settings.value("zoom", 100))
        self.locked = self.settings.value("locked", "false") == "true"
        pt = QApplication.font().pointSizeF()
        self.base_pt = pt if pt > 0 else 10.0
        self.nam = QNetworkAccessManager(self)
        self.betterttv_bundle = ""
        self.betterttv_reply = None
        self.page_label = QLabel()
        self.statusBar().addPermanentWidget(self.page_label)
        self.build_menus()

        self.stub = Stub()
        self.stub.activated.connect(self.show_window)
        QLocalServer.removeServer(SOCK)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._on_ctl)
        self.server.listen(SOCK)

        self.resize(1600, 900)
        if not reset and self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
        log(f"{APP_TITLE} {VERSION} started")
        self.load_profile(self.pid, reset)
        QTimer.singleShot(0, self.shortcuts.start)
        if first_run:
            QTimer.singleShot(0, self.open_settings)

    # ---- menus -------------------------------------------------------------
    def add(self, menu, text, fn, shortcut=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(lambda *_: fn())
        menu.addAction(a)
        return a

    def build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        self.add(m, "Hide / show dashboard", self.toggle_ghost, "Ctrl+H")
        self.add(m, "Reload all panels", self.reload_panels, "F5")
        m.addSeparator()
        self.add(m, "Quit", self.close, "Ctrl+Q")

        self.m_prof = mb.addMenu("&Profiles")
        self.m_prof.aboutToShow.connect(self.fill_profiles)

        m = mb.addMenu("&View")
        self.add(m, "Zoom in", lambda: self.zoom_step(1), "Ctrl++")
        self.add(m, "Zoom out", lambda: self.zoom_step(-1), "Ctrl+-")
        self.add(m, "Reset zoom", lambda: self.set_zoom(100), "Ctrl+0")
        m.addSeparator()
        self.add(m, "Next page", lambda: self.switch_page(1), "Ctrl+PgDown")
        self.add(m, "Previous page", lambda: self.switch_page(-1), "Ctrl+PgUp")
        m.addSeparator()
        self.lock_act = QAction("Lock layout", self)
        self.lock_act.setCheckable(True)
        self.lock_act.setChecked(self.locked)
        self.lock_act.toggled.connect(self.set_lock)
        m.addAction(self.lock_act)
        self.m_arr = m.addMenu("Arrange panels")
        self.m_arr.aboutToShow.connect(self.fill_arrange)
        self.add(m, "Reset layout of this profile", self.reset_layout)

        m = mb.addMenu("&Settings")
        self.add(m, "Settings…", self.open_settings, "Ctrl+,")
        self.portal_act = QAction("Enable portal global shortcuts", self)
        self.portal_act.setCheckable(True)
        self.portal_act.setChecked(self.cfg.get('portal_shortcuts', True))
        self.portal_act.toggled.connect(self.enable_portal_shortcuts)
        m.addAction(self.portal_act)
        self.add(m, "Configure global shortcuts…", self.shortcuts.configure)
        self.add(m, "Re-register global shortcuts", self.shortcuts.restart)
        self.add(m, "Create start menu entry…", self.create_launcher)
        self.add(m, "Open config folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(CONFIG_DIR)))

        m = mb.addMenu("&Help")
        self.add(m, "Help…", lambda: HelpDialog(self).show(), "F1")
        self.add(m, "GitHub page", lambda: QDesktopServices.openUrl(QUrl(REPO_URL)))
        self.add(m, "Check for updates…", self.check_updates)
        self.add(m, "Diagnostics…", self.show_diag)
        m.addSeparator()
        self.add(m, "About", self.about)

    def fill_profiles(self):
        m = self.m_prof
        m.clear()
        self.add(m, "Add profile…", self.add_profile)
        self.add(m, "Rename current profile…", self.rename_profile)
        self.add(m, "Duplicate current profile…", self.duplicate_profile)
        self.add(m, "Remove current profile…", self.remove_profile)
        m.addSeparator()
        self.add(m, "Export profiles…", self.export_profiles)
        self.add(m, "Import profiles…", self.import_profiles)
        m.addSeparator()
        for p in self.cfg["profiles"]:
            a = QAction(p["name"], self)
            a.setCheckable(True)
            a.setChecked(p["id"] == self.pid)
            a.triggered.connect(lambda *_, i=p["id"]: self.switch(i))
            m.addAction(a)

    def fill_arrange(self):
        """Menu alternative to dragging: place a panel at a window edge or relative to another panel."""
        m = self.m_arr
        m.clear()
        ds = self.page_docks(self.page)
        if not ds:
            m.addAction("(no panels on this page)").setEnabled(False)
            return
        A = Qt.DockWidgetArea
        for d in ds:
            sub = m.addMenu(d.windowTitle())
            for label, area in (("New column in left dock area", A.LeftDockWidgetArea),
                                ("New column in right dock area", A.RightDockWidgetArea)):
                self.add(sub, label, lambda d=d, area=area: self.move_dock(d, area, Qt.Orientation.Horizontal))
            sub.addSeparator()
            for label, area in (("Move to left edge", A.LeftDockWidgetArea), ("Move to right edge", A.RightDockWidgetArea),
                                ("Move to top edge", A.TopDockWidgetArea), ("Move to bottom edge", A.BottomDockWidgetArea)):
                self.add(sub, label, lambda d=d, area=area: self.move_dock(d, area))
            if len(ds) > 1:
                sub.addSeparator()
            for o in ds:
                if o is not d:
                    om = sub.addMenu(f"Relative to “{o.windowTitle()}”")
                    for label, mode in (("Below it", "below"), ("Above it", "above"), ("Right of it", "right"),
                                        ("Left of it", "left"), ("As a tab next to it", "tab")):
                        self.add(om, label, lambda d=d, o=o, mode=mode: self.place_dock(d, o, mode))

    def move_dock(self, d, area, orientation=None):
        # addDockWidget does not clear the floating flag by itself.
        d.setFloating(False)
        self.removeDockWidget(d)
        if orientation is None:
            self.addDockWidget(area, d)
        else:
            # Horizontal insertion adds a column alongside the entire existing
            # area, rather than splitting just one panel or stacking below it.
            self.addDockWidget(area, d, orientation)
        d.setFloating(False)
        d.show()

    def place_dock(self, d, o, mode):
        V, H = Qt.Orientation.Vertical, Qt.Orientation.Horizontal
        o.setFloating(False)
        if self.dockWidgetArea(o) == Qt.DockWidgetArea.NoDockWidgetArea:
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, o)
        d.setFloating(False)
        self.removeDockWidget(d)
        if mode == "tab":
            self.tabifyDockWidget(o, d)
        else:
            orient = V if mode in ("below", "above") else H
            self.splitDockWidget(o, d, orient)  # d goes below / right of o ...
            if mode in ("above", "left"):  # ... so for above / left, put o after d instead
                self.removeDockWidget(o)
                self.splitDockWidget(d, o, orient)
        d.setFloating(False)
        d.show()
        o.show()

    def about(self):
        QMessageBox.about(self, f"About {APP_TITLE}",
                          f"<b>{APP_TITLE}</b> {VERSION}<br>Companion window for OBS Studio on Wayland: web panels, OBS stats, event history.<br>"
                          f"Not affiliated with the OBS Project.<br><br>"
                          f"Qt {qVersion()} · PySide6 {PySide6.__version__} · Python {sys.version.split()[0]}<br>"
                          f'<a href="{REPO_URL}#license">GNU GPL v3.0 or later</a><br>'
                          f'<a href="{REPO_URL}">{REPO_URL}</a>')

    # ---- update check / diagnostics ----------------------------------------------
    def check_updates(self):
        m = re.match(r"https://github\.com/([^/]+)/([^/]+)", REPO_URL)
        if not m:
            QMessageBox.information(self, "Check for updates", "The configured repository URL is not a GitHub repository.")
            return
        req = QNetworkRequest(QUrl(f"https://api.github.com/repos/{m[1]}/{m[2]}/releases/latest"))
        req.setRawHeader(b"User-Agent", APP.encode())
        req.setRawHeader(b"Accept", b"application/vnd.github+json")
        req.setTransferTimeout(10000)
        reply = self.nam.get(req)
        reply.finished.connect(lambda r=reply: self.on_update_reply(r))
        self.statusBar().showMessage("Checking for updates…", 3000)

    def on_update_reply(self, reply):
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        body = to_bytes(reply.readAll())
        err = reply.errorString() if reply.error() else ""
        reply.deleteLater()
        if status == 404:
            return QMessageBox.information(self, "Check for updates",
                                           "No public release is available.\nThe repository may still be private, or no release has been published yet.")
        try:
            rel = json.loads(body)
            tag, url = rel["tag_name"], rel.get("html_url", REPO_URL)
        except (ValueError, KeyError):
            log(f"update check failed: {err or status}")
            return QMessageBox.warning(self, "Check for updates", f"Could not check for updates.\n{err or 'Unexpected answer from GitHub.'}")
        vt = lambda s: tuple(int(x) for x in re.findall(r"\d+", s)[:4])
        log(f"update check: latest {tag}, running {VERSION}")
        if vt(tag) > vt(VERSION):
            box = QMessageBox(QMessageBox.Icon.Information, "Update available", f"Version {tag} is available (you have {VERSION}).",
                              QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Close, self)
            if box.exec() == QMessageBox.StandardButton.Open:
                QDesktopServices.openUrl(QUrl(url))
        else:
            QMessageBox.information(self, "Check for updates", f"You're up to date (version {VERSION}).")

    def show_diag(self):
        DiagDialog(self).show()

    def collect_diag(self, done):
        prof = self.current()
        head = [f"{APP_TITLE} {VERSION}", f"Qt {qVersion()} · PySide6 {PySide6.__version__} · Python {sys.version.split()[0]}",
                f"Platform plugin: {QApplication.platformName()}",
                f"Toggle mode: {self.cfg.get('toggle_mode', 'hide')}",
                f"Global shortcuts: {self.shortcuts.status}",
                f"Portal app ID: {APP_ID} · launcher: {self.launcher_path() or 'not installed (Settings → Create start menu entry)'}",
                f"Config: {CONFIG} ({'exists' if os.path.exists(CONFIG) else 'not saved yet'})",
                f"Profile: {prof['name']} · page {self.page_nums.index(self.page) + 1}/{len(self.page_nums)} · global zoom {self.zoom}%",
                f"Streamer.bot integration: {'enabled' if self.cfg['streamerbot']['enabled'] else 'disabled'}", "", "Panels:"]
        js, state = {}, {"done": False}

        def finish():
            if state["done"]:
                return
            state["done"] = True
            lines = list(head)
            for d, p in zip(self.docks, self.panels):
                lines.append(f"  [page {p.get('page', 1)}] {p['title']} ({p['type']}) · zoom {p.get('zoom', 100)}% · {self.load_state.get(p['id'], '')}")
                if p["id"] in js:
                    lines.append(f"      {js[p['id']]}")
            done("\n".join(lines + ["", "Recent log:"] + list(LOG)[-80:]))

        targets = [d.widget() for d, p in zip(self.docks, self.panels) if p["type"] in ("obs", "streamerbot")]
        pids = [p["id"] for p in self.panels if p["type"] in ("obs", "streamerbot")]
        if not targets:
            return finish()
        for w, pid in zip(targets, pids):
            def cb(r, pid=pid):
                js[pid] = r
                if len(js) == len(targets):
                    finish()
            w.page().runJavaScript("JSON.stringify(window.__diag||{})", 0, cb)
        QTimer.singleShot(1500, finish)

    # ---- profiles / pages --------------------------------------------------
    def current(self):
        return next((p for p in self.cfg["profiles"] if p["id"] == self.pid), self.cfg["profiles"][0])

    def load_emote_chat(self, page):
        if self.betterttv_bundle:
            page.load_chat(self.betterttv_bundle)
            return
        self.betterttv_ready.connect(page.load_chat, Qt.ConnectionType.SingleShotConnection)
        if self.betterttv_reply is None:
            request = QNetworkRequest(QUrl(BETTERTTV_URL))
            request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                                 QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
            request.setTransferTimeout(5000)
            self.betterttv_reply = self.nam.get(request)
            self.betterttv_reply.finished.connect(self.on_betterttv_reply)

    def on_betterttv_reply(self):
        reply, self.betterttv_reply = self.betterttv_reply, None
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                log(f"BetterTTV download failed: {reply.errorString()}")
            else:
                self.betterttv_bundle = to_bytes(reply.readAll()).decode("utf-8-sig")
                if not self.betterttv_bundle:
                    log("BetterTTV download returned an empty script")
        except UnicodeDecodeError:
            log("BetterTTV download returned invalid UTF-8")
        finally:
            reply.deleteLater()
        self.betterttv_ready.emit(self.betterttv_bundle)

    def make_widget(self, p, prof):
        t, pid = p["type"], p["id"]
        if t == "todo":
            return TodoWidget(p.get("items", []), f"checks/{prof['id']}/{pid}", self.settings)
        view = QWebEngineView()
        profile = web_profile((p.get("login") or "default") if t == "web" else "local")
        url = QUrl(p.get("url") or "")
        if t == "web" and p.get("chat_emotes") is True and is_chat_popout(url):
            page = ChatPage(profile, view, p["title"], url)
        else:
            page = LoggingPage(profile, view, p["title"], t != "web")
        view.setPage(page)

        def fin(ok, pid=pid, title=p["title"]):
            self.load_state[pid] = "loaded" if ok else "FAILED to load"
            if not ok:
                log(f"[{title}] failed to load")
        page.loadStarted.connect(lambda pid=pid: self.load_state.__setitem__(pid, "loading…"))
        page.loadFinished.connect(fin)
        page.renderProcessTerminated.connect(lambda st, code, title=p["title"]: log(f"[{title}] render process terminated ({st.name}, {code})"))
        if t == "obs":
            page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            clock = self.obs_clocks.setdefault(self.cfg['obs']['url'], StreamClock())
            channel = QWebChannel(page)
            bridge = ObsClockBridge(clock, channel)
            channel.registerObject('uptime', bridge)
            page.setWebChannel(channel)
            # Inject Qt's bundled library before inline scripts. A file:// page
            # may not load a qrc:// script under WebEngine origin restrictions.
            resource = QFile(':/qtwebchannel/qwebchannel.js')
            if not resource.open(QFile.OpenModeFlag.ReadOnly):
                raise RuntimeError('Qt WebChannel JavaScript resource is unavailable')
            script = QWebEngineScript()
            script.setName('waydock-uptime-channel')
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setSourceCode(bytes(resource.readAll()).decode('utf-8'))
            resource.close()
            page.scripts().insert(script)
            # Retain Python wrappers as long as the page uses its channel.
            page.uptime_channel, page.uptime_bridge = channel, bridge
            page.destroyed.connect(clock.disconnect)
            payload = dict(self.cfg["obs"], thresholds=self.cfg["thresholds"])
            view.setHtml(OBS_HTML.replace("__CFG__", json.dumps(payload).replace("</", "<\\/")), QUrl("file:///"))
        elif t == "streamerbot":
            page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
            sb = {"address": self.cfg["streamerbot"]["address"], "password": self.cfg["streamerbot"]["password"]}
            view.setHtml(SBOT_HTML.replace("__CFG__", json.dumps(sb).replace("</", "<\\/")), QUrl("file:///"))
        else:
            css = (p.get("css") or "").strip()
            if css:  # custom CSS, injected into every frame of the page
                s = QWebEngineScript()
                s.setName("custom-css")
                s.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
                s.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
                s.setRunsOnSubFrames(True)
                s.setSourceCode("(()=>{const s=document.createElement('style');s.textContent=%s;"
                                "(document.head||document.documentElement).appendChild(s)})()" % json.dumps(css))
                page.scripts().insert(s)
            if isinstance(page, ChatPage):
                self.load_state[pid] = "loading BetterTTV…"
                self.load_emote_chat(page)
            elif p.get("url"):
                view.load(url)
        return view

    def teardown(self):
        for d in self.docks:  # remove old panels completely so restoreState can't find them
            self.removeDockWidget(d)
            d.hide()
            d.setParent(None)
            d.deleteLater()
        self.docks, self.panels = [], []

    def load_profile(self, pid, reset=False, page=None):
        self.teardown()
        self.pid = pid
        prof = self.current()
        self.pid = prof["id"]
        self.setWindowTitle(f"{APP_TITLE} – {prof['name']}")
        sb_on = self.cfg["streamerbot"]["enabled"]
        self.panels = [p for p in prof["panels"] if p["type"] in PANEL_TYPES and (p["type"] != "streamerbot" or sb_on)]
        self.page_nums = sorted({p.get("page", 1) for p in self.panels}) or [1]
        pg = page if page in self.page_nums else self.page if self.page in self.page_nums else self.page_nums[0]
        for p in self.panels:
            dock = QDockWidget(p["title"], self)
            dock.setObjectName(p["id"])  # required for saveState()
            dock.setWidget(self.make_widget(p, prof))
            self.apply_zoom(dock.widget(), p)
            self.docks.append(dock)
        for n in self.page_nums:  # default layout, per page: first panel left, the rest stacked on the right
            ds = self.page_docks(n)
            if not ds:
                continue
            self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, ds[0])
            if ds[1:]:
                self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, ds[1])
                for a, b in zip(ds[1:], ds[2:]):
                    self.splitDockWidget(a, b, Qt.Orientation.Vertical)
        self.apply_lock()
        if reset:
            for n in self.page_nums:
                self.settings.remove(self.state_key(n))
        log(f"profile “{prof['name']}” loaded ({len(self.panels)} panels)")
        self.show_page(pg)

    def page_docks(self, n):
        return [d for d, p in zip(self.docks, self.panels) if p.get("page", 1) == n]

    def state_key(self, n=None):
        return f"{self.pid}/p{self.page if n is None else n}/state"

    def show_page(self, n):
        self.page = n
        for d, p in zip(self.docks, self.panels):
            d.setVisible(p.get("page", 1) == n)
        state = self.settings.value(self.state_key())
        if state:
            self.restoreState(state)
            for d, p in zip(self.docks, self.panels):  # never show another page's panels
                if p.get("page", 1) != n:
                    d.hide()
        else:
            ds = self.page_docks(n)
            if len(ds) > 1:
                self.resizeDocks(ds[:2], [900, 700], Qt.Orientation.Horizontal)
                if len(ds) > 2:
                    self.resizeDocks(ds[1:], [300] * (len(ds) - 1), Qt.Orientation.Vertical)
        i = self.page_nums.index(n)
        name = self.current()["name"]
        self.page_label.setText(f"{name}  ·  page {i + 1}/{len(self.page_nums)}" if len(self.page_nums) > 1 else name)

    def switch(self, pid):
        if pid != self.pid:
            self.save_layout()
            self.page = 1
            self.load_profile(pid)

    def switch_page(self, delta):
        if len(self.page_nums) > 1:
            self.save_layout()
            self.show_page(self.page_nums[(self.page_nums.index(self.page) + delta) % len(self.page_nums)])

    def switch_profile_rel(self, delta):
        ids = [p["id"] for p in self.cfg["profiles"]]
        self.switch(ids[(ids.index(self.pid) + delta) % len(ids)])

    def save_layout(self):
        self.settings.setValue(self.state_key(), self.saveState())
        self.settings.setValue("last", self.pid)

    def reload_panels(self):
        self.save_layout()
        self.load_profile(self.pid)

    def reset_layout(self):
        self.load_profile(self.pid, reset=True)

    def add_profile(self):
        name, ok = QInputDialog.getText(self, "Add profile", "Profile name:")
        if ok and name.strip():
            self.save_layout()
            p = {"id": uid(), "name": name.strip(), "panels": []}
            self.cfg["profiles"].append(p)
            save_config(self.cfg)
            self.page = 1
            self.load_profile(p["id"])

    def rename_profile(self):
        name, ok = QInputDialog.getText(self, "Rename profile", "New name:", text=self.current()["name"])
        if ok and name.strip():
            self.current()["name"] = name.strip()
            save_config(self.cfg)
            self.setWindowTitle(f"{APP_TITLE} – {name.strip()}")
            self.show_page(self.page)

    def copy_layout(self, src, new):
        for n in range(1, 10):
            st = self.settings.value(f"{src}/p{n}/state")
            if st:
                self.settings.setValue(f"{new}/p{n}/state", st)

    def duplicate_profile(self):
        self.save_layout()
        src = self.current()
        name, ok = QInputDialog.getText(self, "Duplicate profile", "Name of the new profile:", text=f"{src['name']} copy")
        if ok and name.strip():
            p = {"id": uid(), "name": name.strip(), "panels": json.loads(json.dumps(src["panels"]))}
            self.cfg["profiles"].append(p)
            save_config(self.cfg)
            self.copy_layout(src["id"], p["id"])
            self.page = 1
            self.load_profile(p["id"])

    def remove_profile(self):
        if len(self.cfg["profiles"]) < 2:
            QMessageBox.information(self, "Remove profile", "At least one profile must remain.")
            return
        if QMessageBox.question(self, "Remove profile", f"Remove profile “{self.current()['name']}”?") \
                == QMessageBox.StandardButton.Yes:
            self.cfg["profiles"].remove(self.current())
            save_config(self.cfg)
            self.page = 1
            self.load_profile(self.cfg["profiles"][0]["id"])

    def open_settings(self):
        if self.cfg.get("toggle_mode") == "plasma":
            self.run_plasma_toggle(restore=True)
        if self.ghost:
            self.toggle_ghost()
        self.save_layout()
        dlg = SettingsDialog(self.cfg, self)
        while dlg.exec():
            cfg = dlg.result()
            if cfg["toggle_mode"] == "plasma":
                try:
                    self.plasma.ensure_available()
                except PlasmaUnavailable as error:
                    QMessageBox.warning(dlg, "Plasma mode unavailable", str(error))
                    continue
            self.cfg = cfg
            save_config(self.cfg)
            for new, src in dlg.duplicates:
                if any(p["id"] == new for p in self.cfg["profiles"]):
                    self.copy_layout(src, new)
            self.load_profile(self.pid)
            break

    # ---- export / import (panels, arrangement, sizes, zoom) -------------------------
    def export_profiles(self):
        self.save_layout()
        profs = self.cfg["profiles"]
        dlg = PickDialog("Export profiles", "Exports the panels of the chosen profiles together with their saved layout "
                         "(arrangement, sizes, pages) and zoom levels. Web page URLs are exported as they are, so remove "
                         "any session IDs or tokens from them before sharing the file. OBS and Streamer.bot passwords "
                         "are never exported.", [p["name"] for p in profs], self)
        if not dlg.exec():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export profiles", f"{APP}-profiles.json", "JSON (*.json)")
        if not path:
            return
        out = {"format": 1, "app": APP, "version": VERSION, "zoom": self.zoom, "profiles": []}
        for i in dlg.picked():
            p = profs[i]
            layouts = {}
            for n in sorted({q.get("page", 1) for q in p["panels"]}):
                st = self.settings.value(f"{p['id']}/p{n}/state")
                if st:
                    layouts[str(n)] = base64.b64encode(to_bytes(st)).decode()
            out["profiles"].append({**public_profile(p), "layouts": layouts})
        write_private_json(path, out)
        log(f"exported {len(out['profiles'])} profile(s) to {path}")
        self.statusBar().showMessage(f"Exported {len(out['profiles'])} profile(s)", 4000)

    def import_profiles(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import profiles", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path) as f:
                data = json.load(f)
            incoming = validate_profile_import(data)
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(self, "Import profiles", f"Could not import profiles:\n{exc}")
            return
        dlg = PickDialog("Import profiles", "Choose the profiles to import.", [p["name"] for p in incoming], self)
        if not dlg.exec():
            return
        self.save_layout()
        last = None
        for i in dlg.picked():
            pr = incoming[i]
            layouts = pr.pop("layouts", {})
            pr["panels"] = [p for p in pr["panels"] if p.get("type") in PANEL_TYPES]
            for p in pr["panels"]:
                p.setdefault("id", uid())
            existing = next((e for e in self.cfg["profiles"] if e["id"] == pr.get("id")), None)
            if existing:
                ans = QMessageBox.question(self, "Import profiles", f"“{pr['name']}” already exists (as “{existing['name']}”).\n\n"
                                           "Yes: replace it, including its layout.\nNo: import it as a new copy (default layout).",
                                           QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel)
                if ans == QMessageBox.StandardButton.Cancel:
                    continue
                if ans == QMessageBox.StandardButton.Yes:
                    for n in range(1, 10):
                        self.settings.remove(f"{existing['id']}/p{n}/state")
                    self.cfg["profiles"][self.cfg["profiles"].index(existing)] = pr
                else:
                    pr["id"] = uid()
                    for p in pr["panels"]:
                        p["id"] = uid()
                    layouts = {}
                    self.cfg["profiles"].append(pr)
            else:
                pr.setdefault("id", uid())
                self.cfg["profiles"].append(pr)
            for n, b64 in layouts.items():
                self.settings.setValue(f"{pr['id']}/p{n}/state", QByteArray(base64.b64decode(b64)))
            last = pr["id"]
        if last:
            save_config(self.cfg)
            if isinstance(data.get("zoom"), int):
                self.set_zoom(data["zoom"])
            log(f"imported profiles from {path}")
            self.page = 1
            self.load_profile(last)

    # ---- zoom / lock -------------------------------------------------------
    def apply_zoom(self, w, p):
        z = self.zoom / 100 * p.get("zoom", 100) / 100  # global zoom x per-panel zoom
        if isinstance(w, QWebEngineView):
            w.setZoomFactor(z)
        else:
            f = QFont(w.font())
            f.setPointSizeF(self.base_pt * z)
            w.setFont(f)

    def set_zoom(self, z):
        self.zoom = z
        self.settings.setValue("zoom", z)
        for d, p in zip(self.docks, self.panels):
            self.apply_zoom(d.widget(), p)
        self.statusBar().showMessage(f"Zoom {z}%", 2000)

    def zoom_step(self, d):
        i = min(range(len(ZOOMS)), key=lambda k: abs(ZOOMS[k] - self.zoom))
        self.set_zoom(ZOOMS[max(0, min(len(ZOOMS) - 1, i + d))])

    def set_lock(self, on):
        self.locked = on
        self.settings.setValue("locked", "true" if on else "false")
        self.apply_lock()

    def apply_lock(self):
        F = QDockWidget.DockWidgetFeature
        feat = F.NoDockWidgetFeatures if self.locked else F.DockWidgetClosable | F.DockWidgetMovable | F.DockWidgetFloatable
        for d in self.docks:
            d.setFeatures(feat)

    # ---- hotkey commands -----------------------------------------------------
    def enable_portal_shortcuts(self, enabled):
        self.cfg['portal_shortcuts'] = enabled
        save_config(self.cfg)
        self.shortcuts.set_enabled(enabled)

    def create_launcher(self):
        """Install an optional per-user desktop entry matching the portal app ID."""
        appimage = os.environ.get('APPIMAGE')
        args = [appimage] if appimage else ([sys.executable] if getattr(sys, 'frozen', False)
                                          else [sys.executable, os.path.abspath(__file__)])
        # Desktop Exec syntax is not shell syntax. Quote each argument and
        # escape literal field codes and reserved characters independently.
        def quote(arg):
            arg = arg.replace('%', '%%')
            for char in ('\\', '"', '`', '$'):
                arg = arg.replace(char, '\\' + char)
            # Desktop-entry string escaping is a separate outer layer.
            return '"' + arg.replace('\\', '\\\\') + '"'
        data_home = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
        directory = os.path.join(data_home, 'applications')
        path = os.path.join(directory, APP_ID + '.desktop')
        # The AppImage's mount is temporary, so install a persistent icon copy.
        installed_icon = os.path.join(data_home, APP, 'waydock.png')
        icon = installed_icon if os.path.isfile(ICON_PATH) else 'camera-video'
        icon_value = icon.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r')
        content = ('[Desktop Entry]\nType=Application\nName=Waydock\n'
                   'Comment=Companion window for OBS Studio on Wayland\n'
                   'Exec=' + ' '.join(quote(a) for a in args) + '\nIcon=' + icon_value + '\n'
                   'Terminal=false\nCategories=AudioVideo;\n')
        box = QMessageBox(self)
        box.setWindowTitle('Create start menu entry')
        box.setText(f'Create or replace {path}?\nThis gives the desktop portal a launcher matching Waydock’s app ID.')
        box.setDetailedText(content)
        box.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Save:
            return
        try:
            if os.path.isfile(ICON_PATH):
                import shutil
                os.makedirs(os.path.dirname(installed_icon), exist_ok=True)
                shutil.copyfile(ICON_PATH, installed_icon)
            os.makedirs(directory, exist_ok=True)
            with open(path, 'w') as f:
                f.write(content)
            self.shortcuts.restart()
            self.statusBar().showMessage('Start menu entry created', 5000)
        except OSError as exc:
            QMessageBox.warning(self, 'Create start menu entry', str(exc))

    def launcher_path(self):
        directories = [os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')]
        directories += (os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':')
        return next((path for directory in directories
                     if os.path.isfile(path := os.path.join(directory, 'applications', APP_ID + '.desktop'))), None)

    def dispatch_command(self, cmd):
        if cmd in COMMANDS.values() or cmd == 'show':
            log(f'command: {cmd}')
        {"toggle": self.toggle_ghost, "show": self.show_window, "next-page": lambda: self.switch_page(1), "prev-page": lambda: self.switch_page(-1),
         "next-profile": lambda: self.switch_profile_rel(1), "prev-profile": lambda: self.switch_profile_rel(-1)
         }.get(cmd, lambda: None)()

    def _on_ctl(self):
        sock = self.server.nextPendingConnection()
        sock.waitForReadyRead(200)
        cmd = bytes(sock.readAll().data()).decode(errors="ignore").strip()
        self.dispatch_command(cmd)
        sock.disconnectFromServer()

    def show_window(self):
        if self.cfg.get("toggle_mode") == "plasma":
            self.run_plasma_toggle(restore=True)
        if self.ghost:
            self.toggle_ghost()
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_ghost(self):
        if self.cfg.get("toggle_mode") == "plasma":
            self.run_plasma_toggle()
            return
        self.ghost = not self.ghost
        if self.ghost:  # the main window plus any panels that were floated out of it
            self.ghosted = [self] + [d for d in self.findChildren(QDockWidget) if d.isFloating() and d.isVisible()]
            if GHOST_STUB:
                self.stub.show_minimized()  # first, so the taskbar entry never disappears
            for w in self.ghosted:
                w.hide()
        else:
            self.stub.hide()
            for w in self.ghosted:
                # Showing a Wayland surface can otherwise request activation
                # and take focus away from a fullscreen game. Do not raise it
                # here; explicitly launching Waydock still uses show_window().
                attribute = Qt.WidgetAttribute.WA_ShowWithoutActivating
                previous = w.testAttribute(attribute)
                w.setAttribute(attribute, True)
                try:
                    w.show()
                finally:
                    w.setAttribute(attribute, previous)

    def run_plasma_toggle(self, restore=False):
        try:
            self.plasma.run(restore=restore)
        except (PlasmaUnavailable, OSError) as error:
            log(str(error))
            self.statusBar().showMessage(str(error), 15000)

    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry())
        self.save_layout()
        super().closeEvent(e)
        self.stub.hide()
        QApplication.quit()  # needed because hiding the window must not end the program


def main():
    if _send("show"):  # already running: bring that window forward instead of opening a second Waydock
        print("Waydock is already running.", file=sys.stderr)
        sys.exit(0)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # hotkey-hiding the window must not quit the app
    app.setApplicationName(APP)  # makes browser-profile/cache folders ~/.local/share/waydock, ~/.cache/waydock
    app.setDesktopFileName(APP_ID)
    icon = QIcon(ICON_PATH)
    if icon.isNull():
        icon = QIcon.fromTheme("camera-video")
    if icon.isNull():
        pm = QPixmap(64, 64)
        pm.fill(QColor("#9147ff"))
        icon = QIcon(pm)
    app.setWindowIcon(icon)
    first_run = not os.path.exists(CONFIG)
    cfg = load_config()
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    pid = next((p["id"] for p in cfg["profiles"] if args and p["name"] == args[0]),
               QSettings(APP, "layout").value("last"))
    win = Dashboard(cfg, pid, reset="--reset" in sys.argv, first_run=first_run)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
