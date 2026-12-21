# Waydock

A companion window for OBS Studio on Wayland (not affiliated with the OBS Project): web pages (Twitch dashboard popouts,
chat docks, …), live OBS stats and audio/output status, a Streamer.bot event history and a to-do list, all in one
window. It exists because OBS's custom browser docks don't work on Wayland (yet). Panels are dockable, resizable,
tabbable and floatable.

**Disclaimers:**

- The entire project is "vibecoded". I did broadly go over the code to check it doesn't do anything malicious (I know basic Python)
- These disclaimers are the only handwritten lines in the repo
- At some point in the future (when custom browser docks work correctly in OBS under Wayland) this project should become obsolete, so I don't plan to put too much effort into this once it works properly on various distros.
- **There are no built releases and there won't be any**. I know that it is annoying to build stuff yourself but I'd have to bundle a lot of licenses and make sure that I'm correctly following all of them if I provided an AppImage. Check the "[Building an AppImage for yourself](#building-an-appimage-for-yourself)" section

[GitHub](https://github.com/Skytis/waydock) · [Releases](https://github.com/Skytis/waydock/releases) ·
[Report an issue](https://github.com/Skytis/waydock/issues)

Every panel is a real browser view rather than an iframe, so sites that refuse to be embedded (like the Twitch
dashboard) work. Built with Python + Qt WebEngine (PySide6); tested on Wayland.

> **Wayland only (X11 untested):** Waydock is built for Wayland, where OBS's custom browser docks don't work. On X11 OBS
> supports custom browser docks natively, so Waydock isn't needed there and has not been tested under X11.

## Requirements

- x86_64 Linux running a Wayland session. Developed and tested on KDE Plasma.
- Python 3.10–3.15 with `venv` support and an internet connection for setup.
- For an AppImage, you'll also need Bash, `curl` and `binutils`.

## Getting started

[Build your own AppImage](#building-an-appimage-for-yourself) with one terminal command, then double-click it
to launch Waydock. You can also [run from source](#run-from-source). Settings opens on first run so you can
configure your panels and connections.

To use OBS stats, enable OBS's WebSocket server and enter its connection details in Waydock (see [OBS](#obs)).
For global hotkeys, use Waydock's shortcut configuration (see [Hotkeys](#hotkeys)).

## Concepts

- **Profiles**: e.g. one per channel. Each has its own panels and saved layout. Switch via the *Profiles* menu.
- **Pages**: a profile's panels can be split over several pages (set the *Page* number per panel in Settings),
  for small screens. Pages only show up when a profile uses more than one.
- **Panel types**: *Web page* (URL, browser session, custom CSS), *OBS stats & audio*, *To-do list*,
  *Streamer.bot event history* (optional, see below).
- **Copy / paste / duplicate**: in Settings, *Copy* and *Paste* move a panel from one profile to another;
  *Duplicate* (Settings, or *Profiles → Duplicate current profile…*) creates a new profile with all panels of the source,
  including its saved layout.
- **Zoom**: global zoom in the *View* menu, plus a zoom level per panel in Settings (the two multiply).

Everything is configured in **Settings → Settings…** (it opens on first run). Config lives in
`~/.config/waydock/config.json` (plain text, mode 600; it contains the OBS / Streamer.bot passwords).
Hover over any field in Settings for an explanation, or open **Help → Help…** (F1) for the full list.

### Hiding the dashboard

Waydock can sit over another window on a second monitor—for example, a browser or video. The hide/show toggle lets
you uncover that window, then bring the dashboard back with the same hotkey while your game is running on the main
monitor. This avoids having to Alt+Tab out of the game just to reveal what's behind Waydock.

Assign the **Hide / show Waydock** global hotkey as described under [Hotkeys](#hotkeys). The toggle is also available
through **File → Hide / show dashboard**. Choose its behavior in
**Settings → Settings… → Dashboard toggle → Toggle mode**:

| Mode | What it does |
|---|---|
| **Hide window (default)** | Hides the dashboard and its visible floating panels. Toggling again shows them. A minimized placeholder keeps a taskbar entry available while hidden. |
| **Minimize / restore (KDE Plasma)** | Asks Plasma's window manager, KWin, to minimize and restore Waydock's windows as a group, including floating panels. Keeps the real taskbar entries and restores the windows without requesting focus, so the game can remain active. Clicking Waydock afterward allows normal keyboard interaction. Requires Plasma 6. |

On Plasma, **Hide window** can take focus when the dashboard reappears, so **Minimize / restore** is recommended for
this use case. Alternatively, a KDE window rule with **Accept focus → Force → No** prevents Waydock from taking
keyboard focus, but also prevents typing into chat, settings and other fields. Disable that rule when using
Minimize / restore if you want normal keyboard interaction. Other desktops use Hide window; focus behavior depends
on the desktop's window manager and focus policy.

## Settings reference

Panel fields (Settings, right column):

| Field | Meaning |
|---|---|
| **Title** | Name in the panel's title bar. Only visual, anything goes. |
| **Type** | Web page, OBS stats & audio, To-do list, or Streamer.bot event history (if enabled). |
| **Page** | Which page of the profile the panel is on (1–9). Only one page is shown at a time; cycle with View → Next/Previous page or the hotkey commands. |
| **Zoom** | Zoom of this panel in %. Multiplied with the global zoom from the View menu. |
| **URL** | Web page only: the address to load. This has to be a valid address. |
| **Browser session** | Web page only: the name of a browser session (cookies and logins). Panels with the **same** session name share logins; different names are completely separate, e.g. one per Twitch account. Any name works; default is "default". |
| **Third-party emotes** | Web page only. Shows BetterTTV, FrankerFaceZ, and 7TV emotes in supported live chat popouts where available. Off by default. |
| **Custom CSS** | Web page only: CSS applied to the page after loading, e.g. to hide elements. |
| **Items** | To-do list only: one item per line. |

Also in Settings: the OBS connection (WebSocket URL, password, the audio inputs and outputs to show), the colors of the
OBS stats, the Streamer.bot integration, the profiles list, and the [dashboard toggle mode](#hiding-the-dashboard).
Hover over any of them for details.

### Twitch and YouTube chat emotes

Open your live chat as a popout. Copy its address into a **Web page** panel, enable **Third-party emotes**, and save.
Waydock recognizes these HTTPS addresses, including their query strings:

- Twitch channel chat at `www.twitch.tv/popout/CHANNEL/chat`.
- Twitch Creator Dashboard chat at `dashboard.twitch.tv/popout/u/CHANNEL/stream-manager/chat`.
- YouTube Live Chat at `www.youtube.com/live_chat?v=VIDEO_ID` or `studio.youtube.com/live_chat?v=VIDEO_ID`.
  Copy the address again when the stream gets a new video ID.

BetterTTV, FrankerFaceZ, and 7TV emotes have been tested on Twitch. Third-party emotes on YouTube are untested.

Waydock downloads BetterTTV the first time it opens an enabled chat panel after launch. Emote availability depends on
the platform and channel. BetterTTV can also supply its built-in Twitch Tab completion. If the download fails, ordinary chat opens.
Use **File → Reload all panels** (F5) to retry.

## Arranging panels

Drag a panel's title bar to move it. If dragging doesn't do what you want (drop targets can be unreliable on Wayland),
use **View → Arrange panels → [panel title]**:

- **New column in left dock area** / **New column in right dock area** adds a column alongside the existing panels
  in that area. For example, adding a column in the right area gives you a third column beside the original left
  column and right-hand stack. Repeat with other panels to create more columns.
- **Move to left/right/top/bottom edge** adds the panel to that area's existing stack.
- **Relative to…** places the panel above, below, beside, or tabbed with another panel.

These commands also work when the selected panel is floating. A floating target for a relative placement is docked
first. Drag the splitters to adjust column widths; arrangements are saved with the profile and page.

## OBS

Enable *Tools → WebSocket Server Settings* in OBS and enter URL and password in Settings. **Fetch inputs and
outputs from OBS…** lists everything OBS knows (audio inputs, outputs such as stream / recording / virtual camera)
so you can tick what the panel should show. The stats panel colours dropped / missed / skipped frames, FPS and frame
render time yellow or red like OBS's own stats window. OBS doesn't expose its thresholds through its API, so the limits
are copied as defaults (frames: yellow above 1 %, red above 5 %) and can be changed in Settings → *OBS stat colors*.

Uptime uses a local elapsed-time clock from the observed stream start, for both regular and Enhanced Broadcasting
streams. This avoids [OBS's multitrack duration bug](https://github.com/obsproject/obs-websocket/issues/1234), which
can report several hours per actual hour. Keep an OBS panel connected before starting the stream for an observed start.
The clock survives panel reloads and profile switches within the running Waydock process.

If Waydock connects during an ongoing stream, uptime initially says **Measuring…**. After at least 10 seconds it
estimates the start from the rate at which OBS's duration advances, displaying **≈ HH:MM:SS**. The estimate refines
for a minute, then advances using local elapsed time. An exact historical start cannot be recovered through this
API for enhanced broadcasts; varying track rates, frame stalls or earlier reconnects can affect the estimate.

## Streamer.bot (optional)

> **Untested:** this integration has not been tested against a real Streamer.bot yet. It may not work or may show
> incomplete event details. Reports are welcome.

Tick *Enable Streamer.bot integration* in Settings and enable the WebSocket Server in Streamer.bot. A new panel type
"Streamer.bot event history" then appears: follows, cheers, subs, raids, redemptions, … newest first (the last 200 are
kept). Hover an entry for the raw data. When the integration is off, the panel type is hidden and nothing connects.

## Menus

File (hide/show, reload, quit) · Profiles (add / rename / remove / export / import / switch) · View (zoom, pages, arrange panels,
lock layout, reset layout) · Settings · Help (GitHub page, check for updates, diagnostics, About).

**Export / import** writes profiles to a JSON file including panels, saved layout (arrangement, sizes, pages) and zoom
levels. Web page URLs are exported as they are, so strip session IDs or tokens before sharing a file. Passwords are never exported.
Only documented profile and panel fields are exported. Config files and profile exports are written atomically with
owner-only permissions. Browser cookies and logins are stored separately by Qt, outside the project folder.
Review Diagnostics before posting it publicly: page console messages, file paths, and panel titles can contain personal information.

**Help → Check for updates** checks the latest public GitHub release. To update, quit Waydock and repeat
the [AppImage build](#building-an-appimage-for-yourself) or [source setup](#run-from-source) with the new ZIP.
Replace the old AppImage in the same location so your launcher still works. Your settings are stored separately.

## Hotkeys

Waydock registers five global actions through the **XDG GlobalShortcuts portal**: hide/show, next/previous page,
and next/previous profile. These work while another application has focus. Your desktop handles permission and key
assignment; Waydock does not choose key combinations for you.

Use **Settings → Configure global shortcuts…** to open the desktop configuration (requires portal version 2).
With older portals, configure the keys in your desktop's own shortcut settings; on KDE, look for Waydock under
System Settings → Shortcuts. **Settings → Re-register global shortcuts** retries if you cancelled registration or
the portal restarted. **Settings → Enable portal global shortcuts** turns registration on or off, with immediate
effect. **Help → Diagnostics** shows registration status, errors, and assigned keys supplied by the desktop.

This works across distributions whose desktop portal backend implements GlobalShortcuts. Installing
`xdg-desktop-portal` alone does not guarantee support; the compositor/desktop backend must support it too.
If unsupported, Waydock continues normally; see [Command-line control](#command-line-control) for a fallback.

Waydock registers its app ID (`org.waydock.Waydock`) with the host portal when supported. For a matching start menu entry,
use **Settings → Create start menu entry…** and review the proposed launcher. This installs `org.waydock.Waydock.desktop`
for your user, pointing to the script or AppImage you are currently running. Some desktops require this matching
launcher before accepting global shortcuts. Create it again after moving the app; registration retries after creation.

## Keeping Waydock on one monitor (recommended, KDE Plasma)

Wayland apps can't choose their own screen position. Without a window rule, Waydock may reopen on your **main monitor**
when you hide and show it with the toggle hotkey. On KDE Plasma, set up a rule: System Settings → Window Management →
Window Rules → Add New… → match the window title (substring) `Waydock` → add the property *Position* (or *Screen*) with
*Remember* (or *Force*). On other desktops you have to find your own workaround.

## License

Waydock is free software under the **GNU General Public License v3.0 or later** (see [LICENSE](LICENSE)).
Waydock releases contain source code. The following dependencies are installed separately and have their own licenses.

- [Python](https://docs.python.org/3/license.html) — PSF License and other included terms
- [PySide6 and Shiboken](https://pypi.org/project/PySide6/) — LGPLv3, GPLv2 or GPLv3
- [Qt](https://doc.qt.io/qt-6/licensing.html) — LGPLv3 or GPLv3, depending on the module
- [Qt WebEngine and Chromium](https://doc.qt.io/qtforpython-6/overviews/qtwebengine-licensing.html) — multiple licenses
- [Jeepney](https://pypi.org/project/jeepney/) — MIT

If you enable third-party emotes, Waydock downloads [BetterTTV](https://github.com/night/betterttv/blob/master/LICENSE)
directly from its provider.

## Building and Testing

### Building an AppImage for yourself

1. Download **Source code (zip)** from [Releases](https://github.com/Skytis/waydock/releases).
2. Extract the ZIP.
3. Run the build script from the extracted folder.

   ```sh
   bash packaging/build-appimage.sh
   ```

4. Move `Waydock-x86_64.AppImage` wherever you want to keep it and launch it.

For a start menu shortcut, open **Settings → Create start menu entry…** in Waydock after moving the file.
Once the moved AppImage works, you can delete the ZIP and the extracted source folder.

#### If you get stuck

- **No releases yet?** Use **Code → Download ZIP** on the [project page](https://github.com/Skytis/waydock).
- **Missing tools or a venv error?** Install the packages for your distribution, then retry step 3.
  - CachyOS / Arch Linux — `sudo pacman -S --needed python curl binutils`
  - Ubuntu / Debian — `sudo apt install python3 python3-venv curl binutils`
- **Can't find the script?** Check that the folder where you opened the terminal contains both `waydock.py`
  and the `packaging` folder.
- **Double-clicking doesn't work?** Open a terminal in the folder containing the AppImage and run
  `./Waydock-x86_64.AppImage`. If you see a FUSE error, try `./Waydock-x86_64.AppImage --appimage-extract-and-run`.

### Run from source

To skip the AppImage build, follow steps 1 and 2 above. Open a terminal in the extracted folder and run
these commands one at a time.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python waydock.py
```

Keep this folder. For future launches, run just the last command or use **Settings → Create start menu entry…**.

### Advanced build details

The build script creates an isolated `.build-venv/`, installs the requirements and PyInstaller, then packages
the result with appimagetool. To use Python 3.12 specifically, run
`PYTHON=python3.12 bash packaging/build-appimage.sh` in a fresh source folder.

Build on the computer where you'll use Waydock. The AppImage bundles Python, Qt and other libraries but
depends on the host's glibc. It may fail on an older distribution. The script is for personal builds.
Redistributing an AppImage requires checking the bundled components' licenses and providing the applicable
notices and source materials.

### Run tests

Use Python 3.11 or newer and follow the first two commands in [Run from source](#run-from-source).
Run the test suite from the same folder.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Tests cover enhanced and regular stream timing, a fake portal on a private D-Bus (requires `dbus-daemon`), and the
Qt browser panel against a fake OBS WebSocket server. Browser tests run offscreen; permission dialogs, key delivery,
and window focus behavior still need testing on a real Wayland desktop. Rebuild an AppImage to include source changes.

The application version is defined by `VERSION` near the top of `waydock.py`; About, Diagnostics, profile exports
and update checks use this value.

### Generated files

The build script recreates `build/`, `dist/` and `AppDir/`, and replaces `Waydock-x86_64.AppImage`. Those directories,
the AppImage, `waydock.spec` and Python `__pycache__/` directories can be removed when no longer needed.
`appimagetool` and `.build-venv/` can also be removed; the script recreates them. These files are ignored by Git.

Keep build customizations in `packaging/build-appimage.sh`. The build uses `packaging/waydock.png` for the
application and launcher icon.

### Command-line control

The AppImage and `waydock.py` accept the same arguments. An optional profile name selects that profile and
`--reset` restores the default layout. Fully quit Waydock before testing another version, since launching
a second copy brings the existing instance forward.

To control an already running instance, use one of these commands.

| Command | Effect |
|---|---|
| `--toggle` | toggle the dashboard using the selected toggle mode |
| `--next-page` / `--prev-page` | cycle the pages of the current profile |
| `--next-profile` / `--prev-profile` | cycle profiles |

Bind it as a *command* (in KDE: Custom Shortcuts → New → Global Shortcut → Command/URL), not as an application:
an application shortcut starts Waydock without arguments. Starting Waydock while it is already running just brings the
running window forward (or shows it again if it is hidden); it never opens a second one. If a hotkey command finds no
running Waydock, you get a desktop notification (needs `notify-send`).

Fastest alternative without starting Python: `sh -c 'echo toggle | socat - UNIX-CONNECT:$XDG_RUNTIME_DIR/waydock.sock'`
(`toggle`, `next-page`, `prev-page`, `next-profile`, `prev-profile`).
