# The Typist’s Cat

A typing cat for your Linux desktop. Watch it type along, see your most-used words, and get spelling suggestions as you write. Your typing history stays on your computer.

The project was previously called Typefreq. Installation commands, services, and data paths still use `typefreq` so existing installs can upgrade in place.

The public Cloudflare Pages site is the main web UI. When the local desktop service is running, the page reads `http://127.0.0.1:8788` from the user's browser by default and displays the user's local analytics. Users can change the local service port on the web page. When the service is not detected, the same page shows setup guidance.

The data still stays on the user's machine. The local service binds to `127.0.0.1` by default and only allows configured public origins to read its API.

## Install

### With web2local

If [web2local](https://web2local-bridge.lue-app.com/) is running, open the public
site and use **Install with web2local**. The page detects web2local, adds the
current site origin to web2local's graylist, then calls web2local's `/deploy`
with a generated installer script. web2local shows the script filename, SHA-256,
destination, and `bash` command before it writes and runs anything.

The web2local installer downloads the source package, extracts app files to:

```text
~/.local/lib/typefreq
```

and runs `install.sh` with the selected local service port and the page's origin.
Because web2local commands do not have terminal stdin, this path does not try to
request a sudo password. If Ubuntu packages or `input` group membership still
need first-time setup, use the configured terminal installer below once.

### Terminal installer

Download the configured installer from the public site, then run it:

```bash
bash typefreq-install-8788.sh
```

The configured installer downloads the package to
`~/.local/lib/typefreq` and passes the selected port and the current
public site origin to `install.sh`, so the local service allows the deployed
Cloudflare page to read it.

You can also download the source package directly, extract it, and run the installer:

```bash
tar -xf typefreq-latest.tar
cd typefreq
./install.sh 8788
```

Or clone the repo:

```bash
git clone https://github.com/LueApp/typefreq.git
cd typefreq
./install.sh
```

The installer creates a Python virtual environment, installs dependencies, writes a systemd user service, enables autostart, and starts the app when your session has permission to read keyboard input.

On Ubuntu, the installer also attempts to install the common apt dependencies and add your user to the `input` group. If that group permission is added during installation, sign out and back in once so the desktop session receives the new permission.

## Linux Requirements

The typing service needs access to `/dev/input/event*`, so your user must be in the `input` group. The installer handles this on Ubuntu when possible. It also installs or checks for:

```bash
sudo apt install python3-venv python3-dev python3-tk xdotool libnotify-bin python3-gi gir1.2-atspi-2.0
```

`xdotool`, `libnotify-bin`, and AT-SPI bindings are helpful for better typo toast positioning and fallback notifications.

## Use

After installation, open:

```text
https://typefreq.lue-app.com
```

From the dashboard you can:

- View today's words, unique words, typos, and events.
- Compare top words by day, week, month, year, or all time.
- Review recent typos.
- Add custom words so names and domain terms are not flagged.
- Pause and resume tracking.

If the public page cannot connect, it will show the install and troubleshooting guide. The local fallback dashboard remains available at:

```text
http://127.0.0.1:8788
```

### Desktop cat

The installer starts **The Typist’s Cat** in an active graphical session and enables it
for future desktop logins. You can reopen it from the applications menu. To turn
off login startup, run `systemctl --user disable --now typefreq-cat-live.service`.
The cat uses the recorded physical key to strike a US QWERTY keyboard. Left-side keys use the
left paw on screen, and right-side keys, Space, arrows, and the number pad use
the right paw. A single key shows its name above the paw. When presses
overlap, the full combination appears below the keyboard, including keys
played by the same paw and combinations such as Ctrl + right click.
Held keys stay highlighted. Each released keycap and its floating name
finish their own fade as you type the next letter. Pressing the same key
again refreshes its label in place. The mouse has two separate buttons. A left
click lights its left half gold, and a right click lights its right half
green. The paw lands on the corresponding button. Holding both lights
both halves. The cat also gestures in the scroll direction.
For live animation, turn on
recording under **Input recorder** in the dashboard. The cat rests while recording is off.
The little monitor beside the keyboard displays the tracker's current word
as you type and backspace. After a space or punctuation, the word stays
readable for a moment and fades. As the next word starts, the previous one
appears as a dim second line until its fade finishes.
Deleting the word or entering a secure-input context clears it immediately.
Right-click the cat and toggle **Show word screen** to hide or show it.

![Desktop cat typing “hello” on its miniature screen](docs/desktop-cat-word-screen.png)

Drag it to another spot or right-click it to see its status and close it.
The keyboard and mouse animation was inspired by [Clack-Clack](https://github.com/Chingyim/Clack-Clack).

To use personal artwork, place a square transparent PNG at
`~/.local/share/typefreq-cat/skin.png` and reopen the cat. The viewer honors
`XDG_DATA_HOME` when set. The four equal quadrants contain the open-eyed
portrait, the matching blink portrait, one downward-pointing foreleg with
a paw, and a curled tail, in reading order. The same skin works for live
input and replay. Pass `--skin /path/to/sheet.png` to try a particular sheet.

For a second look, place a comic sprite sheet named `comic.png` beside
`skin.png`. Right-click the cat and open **Cat style** to choose **Portrait**
or **Comic**. The change takes effect immediately and carries over to the
next launch.

Each personal skin can use an expression sheet in the same directory:
`comic.expressions.png` for Comic or `skin.expressions.png` for Portrait.
It contains six transparent heads in three columns.
The top row is focused, surprised, and curious. The bottom row is side-eye,
wink, and yawn. The viewer aligns each drawing to the skin's existing head.
Typing, shortcuts, and mouse input trigger reactions. During idle time the
cat occasionally winks, glances to the side, and yawns. Use **Preview face**
in the proportions editor to see each expression.

The installed personal skins use `skin.motion.png` and `comic.motion.png`
for intermediate eye, mouth, and blink drawings. Typing reactions settle
quickly, and yawns take longer to open and close. Live input, replay, and the
face preview use the same timing. Each expression animates the features
inside the resting head, preserving its ear tips, cheek outline, and chin.
New motion sheets register the eye sockets, nose, and upper lip to the
resting face. The pupils can look sideways, the lids can close, and the
lower jaw can open around those anchors. The last column contains the
registered full expressions used by the editor and desktop viewer.
Skins with only the expression sheet use
an eased dissolve. To rebuild a motion sheet, run
`scripts/bake-face-motion.py SKIN.png LANDMARKS.json` with Python, PyQt6,
Pillow, NumPy, and OpenCV available in the artwork build environment. Use
`--ink-whiskers` for the four separate ink whiskers in the personal Comic sheet.

Right-click a personal cat and choose **Adjust proportions…**. Drag the
**Head size** and **Body size** sliders or enter exact percentages. Use
**Preview pose** to check how the paws land while typing or clicking.
The head scales around its neck joint. The body setting controls the
shoulders, chest and paw attachment points. A larger head can cover more chest.
**Head width / height** adjusts the shape around the same joint. Above 100% the
head gets wider and shorter. Below 100% it gets narrower and taller.
**Head–body spacing** moves the head vertically in logical pixels. Positive
values lift it, negative values lower it, and zero uses the artwork's neck joint.
**Save** applies the values to this sheet for live input and future replays.
**Copy values** copies the size and shape percentages and `head_spacing_px` as JSON.
**Cancel** discards the draft. **Reset to defaults** previews the original fit for
the selected skin.

A fresh install opens the bundled golden Comic cat with its word screen visible.
Its head size is 114%, body size is 110%, head width / height is 115%, and
head–body spacing is −2 px. The release includes its six expressions and blink.
Your own `comic.png` in the personal artwork directory takes precedence over
the bundled drawing. Saved proportions continue to apply to their own sheet.

For artwork with a distinctive jawline, an optional sibling file such as
`comic.neck.json` can trace it. Its `seam` is a list of `[x, y]` points
from the left shoulder, along the underside of the chin, to the right
shoulder. Coordinates run from 0 to 1 across the trimmed portrait. An
optional `outline` color suits inked art. Other sheets use a soft curved seam.

From the application installation directory, you can also follow live input,
replay the current in-memory buffer, or play an exported JSON file offline:

```bash
./venv/bin/python -m typefreq.companion
./venv/bin/python -m typefreq.companion --recent
./venv/bin/python -m typefreq.companion --replay ~/Downloads/typefreq-input-debug.json --speed 2
```

Replay starts at the first gesture and preserves the recorded pauses. Right-click
the cat and choose **Replay from start** to watch it again. The labels identify
physical keys, including during IME input. Mouse
position changes follow the coordinates attached to clicks and scrolls in the
recording. Use `--port` for a service on another local port. The viewer needs
PyQt6 (`python3-pyqt6` on Ubuntu) and a graphical desktop.

## Service Commands

```bash
systemctl --user status typefreq.service
systemctl --user restart typefreq.service
journalctl --user -u typefreq -f
```

## Configure

Runtime settings are environment variables read by `typefreq/config.py`.

Common options:

- `TYPEFREQ_HOST` and `TYPEFREQ_PORT` control the local dashboard bind address.
- `TYPEFREQ_LANG` chooses the spell-check language.
- `TYPEFREQ_DATA` and `TYPEFREQ_DB` choose where local analytics data is stored.
- `TYPEFREQ_OVERLAY_POSITION` controls where typo toasts appear.

For migration from the old `keyfreq` name, legacy `KEYFREQ_*` variables are still honored when the matching `TYPEFREQ_*` variable is not set. If `~/.local/share/keyfreq` already exists and the new data directory does not, the app keeps using the existing data directory and database.

The default dashboard bind is `127.0.0.1`, so private typing data is not exposed to the network.

To use a non-default port:

```bash
./install.sh 8799
```

Then set the same port in the public web page's "Local port" field and click Apply.

## Public Web UI And CORS

The public page talks to the local service from the user's browser. The service therefore sends CORS and Private Network Access headers for a restricted origin list.

Defaults include:

- `https://typefreq.lue-app.com`
- `https://typists-cat.lue-app.com` (planned public hostname)
- `https://keyfreq.lue-app.com`
- `http://localhost:4321`
- `http://127.0.0.1:4321`
- `http://localhost:4325`
- `http://127.0.0.1:4325`

Configure with:

- `TYPEFREQ_PUBLIC_SITE=https://your-domain.example`
- `TYPEFREQ_ALLOWED_ORIGINS=https://your-domain.example,http://localhost:4321`

## Deploy The Public Website

This repo also contains an Astro site configured for Cloudflare Workers Assets.

Cloudflare settings:

- Worker name: `typefreq`
- Production domain: `typefreq.lue-app.com`
- Optional migration alias: `keyfreq.lue-app.com`
- Node version: `20` or newer
- Optional environment variable: `SITE_URL=https://typefreq.lue-app.com`

When moving the custom domain to `typists-cat.lue-app.com`, set the Cloudflare
build variable `SITE_URL=https://typists-cat.lue-app.com` and rebuild for the
new canonical and social-sharing URLs. Keep the previous hostname accessible
during the transition so existing users can reinstall the updated service.

Local commands:

```bash
npm install
npm run dev
npm run build
npm run preview
npm run deploy
```

`npm run build` generates `public/downloads/typefreq-latest.tar` before Astro builds the site, so the public page can serve the tool download directly. `npm run deploy` publishes the built site with Wrangler. The generated public site tries to connect to the user's local typing service first; if that connection fails, it renders the setup guide.
