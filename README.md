# GamePi43 Desktop Controller (X11 required) - Maps GamePi43 buttons to mouse, keyboard, and system controls on Raspberry Pi OS

Maps the [Waveshare GamePi43](https://www.waveshare.com/wiki/GamePi43)
game controller buttons to mouse and keyboard actions on Raspberry Pi OS,
turning the D-pad into a cursor and the face buttons into click/scroll
controls.

## Disclaimer

This project is provided "as is", without warranty of any kind, express or
implied, including but not limited to the warranties of merchantability,
fitness for a purpose, and non-infringement. The author assumes no
liability for any damage to your hardware, data loss, or any other
consequences resulting from the use of this software. You are responsible
for ensuring your hardware is compatible and that you follow the
installation instructions at your own risk.

## Use Case

The GamePi43 is an enclosure for the Raspberry Pi 3B+/4B with a
built-in game controller. Out of the box, the buttons are exposed as a
joystick device via the `mk_arcade_joystick_rpi` kernel module, which is
useless for general desktop navigation.

This script bypasses that module entirely and reads the GPIO pins directly,
mapping each button to a mouse or keyboard action via `xdotool`. This lets
you use the GamePi43 as a full desktop input device:

- **D-pad** → move the mouse cursor (diagonals supported)
- **A** → left click (hold to drag / select text)
- **B** → right click (hold to drag)
- **X** → scroll down (hold to scroll continuously)
- **Y** → scroll up (hold to scroll continuously)
- **L** → zoom in
- **R** → zoom out
- **HK** → modifier (enables arrow keys [D-pad], Enter [A], Esc [B], horizontal scroll [X/Y], speed [L/R])
- **Start** → Super key
- **Select** → toggle on-screen keyboard (Onboard)

## Requirements

- Raspberry Pi 3B+ or 4B
- Waveshare GamePi43
- Raspberry Pi OS (64-bit or 32-bit) running **X11** (not Wayland)
- Python 3 with `RPi.GPIO`

## Installation

### 1. Install dependencies

```bash
sudo apt update && sudo apt install -y python3-rpi.gpio xdotool onboard dbus
```

### 2. Ensure you're on X11

`xdotool` is X11-only. If you're on Wayland (the default on newer Raspberry
Pi OS releases), switch to X11:

```bash
sudo raspi-config
```

Navigate to **Advanced Options → Wayland → X11 Openbox window manager
with X11 backend**, then reboot.

Verify:

```bash
echo $XDG_SESSION_TYPE
# Should print: x11
```

### 3. Blacklist the joystick kernel module

The `mk_arcade_joystick_rpi` module claims the same GPIO pins and will
interfere:

```bash
echo "blacklist mk_arcade_joystick_rpi" | sudo tee /etc/modprobe.d/blacklist-mk_arcade.conf
sudo update-initramfs -u
sudo reboot
```

### 4. Save the script

Create `~/gamepi43_controls.py`:

```python
#!/usr/bin/env python3
"""
GamePi43 Desktop Controller for Raspberry Pi OS
Maps GamePi43 GPIO buttons to mouse navigation, keyboard, and system controls.
"""
import RPi.GPIO as GPIO
import subprocess
import time

# ─── GPIO pin definitions (BCM) ───
DPAD_UP    = 4
DPAD_DOWN  = 17
DPAD_LEFT  = 27
DPAD_RIGHT = 22
BTN_A      = 25   # Left click / hold to drag (HK+A = Enter)
BTN_B      = 24   # Right click / hold to drag (HK+B = Esc)
BTN_X      = 15   # Scroll down (HK+X = scroll left)
BTN_Y      = 18   # Scroll up (HK+Y = scroll right)
BTN_HK     = 2    # Modifier (arrows, Enter, Esc, h-scroll, speed)
BTN_START  = 10   # Super key
BTN_SELECT = 9    # Toggle on-screen keyboard (Onboard)
BTN_L      = 14   # Zoom in (HK+L = speed up)
BTN_R      = 23   # Zoom out (HK+R = speed down)

# ─── Cursor speed presets (pixels per ~16 ms tick) ───
SPEEDS = [2, 4, 6, 10, 15]
speed_idx = 0

# ─── Debounce (seconds) ───
DEBOUNCE = 0.05
TICK = 1 / 60  # 60 Hz polling

# ─── Scroll repeat interval (seconds between scrolls while held) ───
SCROLL_INTERVAL = 0.15

# ─── Onboard (D-Bus) ───
DBUS_TOGGLE = [
    'dbus-send', '--print-reply',
    '--dest=org.onboard.Onboard',
    '/org/onboard/Onboard/Keyboard',
    'org.onboard.Onboard.Keyboard.ToggleVisible'
]
DBUS_HIDE = [
    'dbus-send', '--print-reply',
    '--dest=org.onboard.Onboard',
    '/org/onboard/Onboard/Keyboard',
    'org.onboard.Onboard.Keyboard.Hide'
]

onboard_proc = None
arrow_held = {'up': False, 'down': False, 'left': False, 'right': False}

def xdotool(*args):
    subprocess.run(
        ['xdotool'] + [str(a) for a in args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

def start_onboard():
    """Launch Onboard (starts visible; we immediately hide it)."""
    global onboard_proc
    onboard_proc = subprocess.Popen(
        ['onboard'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.0)
    subprocess.run(DBUS_HIDE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def toggle_onboard():
    """Toggle Onboard visibility via D-Bus."""
    subprocess.run(DBUS_TOGGLE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def stop_onboard():
    """Cleanly stop Onboard."""
    global onboard_proc
    if onboard_proc is not None and onboard_proc.poll() is None:
        onboard_proc.terminate()
        onboard_proc.wait()
        onboard_proc = None

def release_arrows():
    """Release any held arrow keys."""
    keysyms = {'up': 'Up', 'down': 'Down', 'left': 'Left', 'right': 'Right'}
    for direction in arrow_held:
        if arrow_held[direction]:
            xdotool('keyup', keysyms[direction])
            arrow_held[direction] = False

def main():
    global speed_idx

    GPIO.setmode(GPIO.BCM)
    pins = [DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT,
            BTN_A, BTN_B, BTN_X, BTN_Y, BTN_HK, BTN_START, BTN_SELECT,
            BTN_L, BTN_R]

    for pin in pins:
        GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)

    # Start Onboard in background (hidden)
    start_onboard()

    prev = {pin: GPIO.input(pin) for pin in pins}
    last = {pin: 0.0 for pin in pins}
    a_held = False
    b_held = False
    x_held = False
    y_held = False
    x_last_scroll = 0.0
    y_last_scroll = 0.0

    print(f"GamePi43 Desktop Controller running. Speed: {SPEEDS[speed_idx]} px/tick")
    print("Ctrl+C to stop.")

    try:
        while True:
            t = time.time()

            hk_held = GPIO.input(BTN_HK) == 0

            # ── D-pad: cursor movement OR arrow keys (when HK held) ──
            if hk_held:
                keymap = {
                    'up':    (GPIO.input(DPAD_UP) == 0,    'Up'),
                    'down':  (GPIO.input(DPAD_DOWN) == 0,  'Down'),
                    'left':  (GPIO.input(DPAD_LEFT) == 0,  'Left'),
                    'right': (GPIO.input(DPAD_RIGHT) == 0, 'Right'),
                }
                for direction, (pressed, keysym) in keymap.items():
                    if pressed and not arrow_held[direction]:
                        xdotool('keydown', keysym)
                        arrow_held[direction] = True
                    elif not pressed and arrow_held[direction]:
                        xdotool('keyup', keysym)
                        arrow_held[direction] = False
            else:
                release_arrows()
                dx, dy = 0, 0
                if GPIO.input(DPAD_UP) == 0:    dy -= SPEEDS[speed_idx]
                if GPIO.input(DPAD_DOWN) == 0:  dy += SPEEDS[speed_idx]
                if GPIO.input(DPAD_LEFT) == 0:  dx -= SPEEDS[speed_idx]
                if GPIO.input(DPAD_RIGHT) == 0: dx += SPEEDS[speed_idx]
                if dx or dy:
                    xdotool('mousemove_relative', '--', dx, dy)

            # ── A: left click/drag (normal) or Enter (HK held) ──
            if hk_held:
                if GPIO.input(BTN_A) == 0 and prev[BTN_A] == 1 and t - last[BTN_A] > DEBOUNCE:
                    xdotool('key', 'Return')
                    last[BTN_A] = t
            else:
                if GPIO.input(BTN_A) == 0 and prev[BTN_A] == 1 and not a_held and t - last[BTN_A] > DEBOUNCE:
                    xdotool('mousedown', '1')
                    a_held = True
                    last[BTN_A] = t
                if GPIO.input(BTN_A) == 1 and a_held:
                    xdotool('mouseup', '1')
                    a_held = False
                    last[BTN_A] = t

            # ── B: right click/drag (normal) or Esc (HK held) ──
            if hk_held:
                if GPIO.input(BTN_B) == 0 and prev[BTN_B] == 1 and t - last[BTN_B] > DEBOUNCE:
                    xdotool('key', 'Escape')
                    last[BTN_B] = t
            else:
                if GPIO.input(BTN_B) == 0 and prev[BTN_B] == 1 and not b_held and t - last[BTN_B] > DEBOUNCE:
                    xdotool('mousedown', '3')
                    b_held = True
                    last[BTN_B] = t
                if GPIO.input(BTN_B) == 1 and b_held:
                    xdotool('mouseup', '3')
                    b_held = False
                    last[BTN_B] = t

            # ── X: scroll down (normal) or scroll left (HK held) ──
            if hk_held:
                if GPIO.input(BTN_X) == 0 and prev[BTN_X] == 1 and t - last[BTN_X] > DEBOUNCE:
                    x_held = True
                    last[BTN_X] = t
                    x_last_scroll = t
                    xdotool('click', '7')
                if GPIO.input(BTN_X) == 1 and x_held:
                    x_held = False
                if x_held and t - x_last_scroll >= SCROLL_INTERVAL:
                    xdotool('click', '7')
                    x_last_scroll = t
            else:
                if GPIO.input(BTN_X) == 0 and prev[BTN_X] == 1 and t - last[BTN_X] > DEBOUNCE:
                    x_held = True
                    last[BTN_X] = t
                    x_last_scroll = t
                    xdotool('click', '5')
                if GPIO.input(BTN_X) == 1 and x_held:
                    x_held = False
                if x_held and t - x_last_scroll >= SCROLL_INTERVAL:
                    xdotool('click', '5')
                    x_last_scroll = t

            # ── Y: scroll up (normal) or scroll right (HK held) ──
            if hk_held:
                if GPIO.input(BTN_Y) == 0 and prev[BTN_Y] == 1 and t - last[BTN_Y] > DEBOUNCE:
                    y_held = True
                    last[BTN_Y] = t
                    y_last_scroll = t
                    xdotool('click', '6')
                if GPIO.input(BTN_Y) == 1 and y_held:
                    y_held = False
                if y_held and t - y_last_scroll >= SCROLL_INTERVAL:
                    xdotool('click', '6')
                    y_last_scroll = t
            else:
                if GPIO.input(BTN_Y) == 0 and prev[BTN_Y] == 1 and t - last[BTN_Y] > DEBOUNCE:
                    y_held = True
                    last[BTN_Y] = t
                    y_last_scroll = t
                    xdotool('click', '4')
                if GPIO.input(BTN_Y) == 1 and y_held:
                    y_held = False
                if y_held and t - y_last_scroll >= SCROLL_INTERVAL:
                    xdotool('click', '4')
                    y_last_scroll = t

            # ── HK: modifier (no standalone action) ──

            # ── START → Super key ──
            if GPIO.input(BTN_START) == 0 and prev[BTN_START] == 1 and t - last[BTN_START] > DEBOUNCE:
                xdotool('key', 'super')
                last[BTN_START] = t

            # ── SELECT → toggle Onboard ──
            if GPIO.input(BTN_SELECT) == 0 and prev[BTN_SELECT] == 1 and t - last[BTN_SELECT] > DEBOUNCE:
                toggle_onboard()
                last[BTN_SELECT] = t

            # ── L/R: zoom (normal) or speed (HK held) ──
            if hk_held:
                if GPIO.input(BTN_L) == 0 and prev[BTN_L] == 1 and t - last[BTN_L] > DEBOUNCE:
                    speed_idx = min(speed_idx + 1, len(SPEEDS) - 1)
                    last[BTN_L] = t
                    print(f"Speed: {SPEEDS[speed_idx]}")
                if GPIO.input(BTN_R) == 0 and prev[BTN_R] == 1 and t - last[BTN_R] > DEBOUNCE:
                    speed_idx = max(speed_idx - 1, 0)
                    last[BTN_R] = t
                    print(f"Speed: {SPEEDS[speed_idx]}")
            else:
                if GPIO.input(BTN_L) == 0 and prev[BTN_L] == 1 and t - last[BTN_L] > DEBOUNCE:
                    xdotool('key', 'ctrl+plus')
                    last[BTN_L] = t
                if GPIO.input(BTN_R) == 0 and prev[BTN_R] == 1 and t - last[BTN_R] > DEBOUNCE:
                    xdotool('key', 'ctrl+minus')
                    last[BTN_R] = t

            for pin in pins:
                prev[pin] = GPIO.input(pin)

            time.sleep(TICK)

    except KeyboardInterrupt:
        if a_held: xdotool('mouseup', '1')
        if b_held: xdotool('mouseup', '3')
    finally:
        release_arrows()
        stop_onboard()
        GPIO.cleanup()

if __name__ == '__main__':
    main()
```

### 5. Make it start on boot

Create a systemd service:

```bash
sudo nano /etc/systemd/system/gamepi43-controls.service
```

Paste (replace `youruser` and `/home/youruser` with your actual username
and home path):

```ini
[Unit]
Description=GamePi43 Desktop Controller
After=graphical.target

[Service]
Type=simple
User=youruser
Environment=DISPLAY=:0
Environment=XAUTHORITY=/home/youruser/.Xauthority
ExecStart=/usr/bin/python3 /home/youruser/gamepi43_controls.py
Restart=on-failure
RestartSec=2

[Install]
WantedBy=graphical.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable gamepi43-controls
sudo systemctl start gamepi43-controls
```

Check status:

```bash
systemctl status gamepi43-controls
```

## Manual Run (for testing)

```bash
sudo DISPLAY=:0 XAUTHORITY=/home/youruser/.Xauthority python3 ~/gamepi43_controls.py
```

## Button Reference

| Button | GPIO (BCM) | Normal Action | HK + Action |
|--------|-----------|---------------|-------------|
| D-pad Up | 4 | Move cursor up | Arrow up |
| D-pad Down | 17 | Move cursor down | Arrow down |
| D-pad Left | 27 | Move cursor left | Arrow left |
| D-pad Right | 22 | Move cursor right | Arrow right |
| A (south) | 25 | Left click / hold to drag | Enter |
| B (east) | 24 | Right click / hold to drag | Esc |
| X (west) | 15 | Scroll down / hold to scroll | Scroll left |
| Y (north) | 18 | Scroll up / hold to scroll | Scroll right |
| L | 14 | Zoom in | Speed up |
| R | 23 | Zoom out | Speed down |
| HK (blue) | 2 | *(modifier)* | — |
| Start (purple) | 10 | Super key | — |
| Select (green) | 9 | Toggle on-screen keyboard (Onboard) | — |

## Tuning

| Constant | Default | Description |
|----------|---------|-------------|
| `SPEEDS` | `[2, 4, 6, 10, 15]` | Cursor speed presets (px per 16 ms tick) |
| `SCROLL_INTERVAL` | `0.15` | Seconds between scroll steps while X/Y is held |
| `DEBOUNCE` | `0.05` | Minimum seconds between triggering the same button |
| `TICK` | `1/60` | Polling rate (60 Hz) |

## Onboard Configuration

Onboard is launched automatically by the script (hidden) and toggled
visible via D-Bus when Select is pressed. You can customize its layout,
position, and appearance via the Onboard GUI:

```bash
onboard --preferences
```

Common settings to adjust:

- **Layout** – choose or create a layout with a function key row
- **Position** – dock to bottom/top, set size
- **Opacity** – reduce for a less intrusive overlay

Your Onboard configuration is saved to `~/.config/onboard/` and persists
across restarts.

## Troubleshooting

### Buttons don't respond at all

**Most common cause: the Pi is not fully seated in the GamePi43.**

The GamePi43 has 4.7 kΩ pull-up resistors on each button line. If the
40-pin connector isn't making full contact, the pins float low and nothing
registers.

Diagnose with no buttons pressed:

```bash
sudo python3 -c "
import RPi.GPIO as GPIO
GPIO.setmode(GPIO.BCM)
pins = {'UP':4,'DOWN':17,'LEFT':27,'RIGHT':22,'A':25,'B':24,'X':15,'Y':18,'HK':2,'START':10,'SELECT':9}
for p in pins.values(): GPIO.setup(p, GPIO.IN, pull_up_down=GPIO.PUD_UP)
for name, p in pins.items():
    print(f'  {name:8s} = {GPIO.input(p)}')
"
```

All pins should read `1`. If any read `0`, power off, remove the Pi,
inspect the connector for bent pins or debris, and reseat firmly.

This can recur after reboots if the Pi shifts in the slot. Consider adding
a small foam spacer or tightening the mounting screws.

### RuntimeWarning: A physical pull up resistor is fitted on this channel!

This is harmless. The GamePi43 has hardware pull-ups, so the software
PUD_UP is redundant. **Do not remove it** — on some boards the hardware
pull-ups alone are insufficient and the pins will float low without the
software pull-up.

### Cursor moves but clicks/keys don't register

You're likely on Wayland. xdotool is X11-only. Switch to X11 via
raspi-config (see Installation step 2).

### Script works manually but not via systemd

Make sure the service file has the correct User=, Environment=DISPLAY=:0,
and Environment=XAUTHORITY= lines. The XAUTHORITY path must point to
the actual file:

```bash
ls /home/youruser/.Xauthority
```

### Onboard doesn't appear when Select is pressed

Verify Onboard is running and registered on D-Bus:

```bash
dbus-send --print-reply --dest=org.onboard.Onboard \
  /org/onboard/Onboard/Keyboard \
  org.onboard.Onboard.Keyboard.ToggleVisible
```

If it fails, check that Onboard started successfully:

```bash
ps aux | grep onboard
```

The script waits ~1 s after launch for Onboard to register its D-Bus
service. If you're on a slow Pi, you may need to increase the `time.sleep(1.0)`
in `start_onboard()`.

### Arrow keys get stuck

If you Ctrl+C while holding a D-pad direction with HK pressed, the arrow
key may remain "held" in the X server. This is handled by the `finally`
block in the script, but if you ever encounter a stuck key, run:

```bash
xdotool keyup Up
xdotool keyup Down
xdotool keyup Left
xdotool keyup Right
```

### mk_arcade_joystick_rpi module conflict

If you haven't blacklisted it, the kernel module will claim the GPIO pins
and prevent userspace access:

```bash
lsmod | grep mk_arcade
```

If present:

```bash
sudo rmmod mk_arcade_joystick_rpi
echo "blacklist mk_arcade_joystick_rpi" | sudo tee /etc/modprobe.d/blacklist-mk_arcade.conf
sudo update-initramfs -u
sudo reboot
```

### Diagonals don't work

The stock GamePi43 D-pad is mechanically stiff and may not allow pressing
two directions simultaneously. The software supports diagonals, but the
hardware may not. Options:

- Gently flex/sand the D-pad cross to reduce friction
- Replace with a modern D-pad (many 3D-printed replacements exist)

### Cursor speed feels wrong

Edit the `SPEEDS` list in the script. Values are pixels per 16 ms tick
(60 Hz). Default: `[2, 4, 6, 10, 15]`. Use **HK + L** to speed up and
**HK + R** to slow down at runtime.

### Scroll speed feels wrong

Edit `SCROLL_INTERVAL` in the script. Lower = faster scrolling.
Default: `0.15` (≈ 6.7 scrolls/second). Try `0.1` for faster, `0.25`
for slower.

### Super key does nothing

Some desktop environments don't bind Super to anything by default. Test
manually:

```bash
DISPLAY=:0 XAUTHORITY=/home/youruser/.Xauthority xdotool key super
```

If the app menu opens, it works. If not, your desktop may need a Super key
binding configured.

## License

MIT

## Credits

GamePi43 Desktop Controller by Whale O'World, with assistance from [Brave Search AI](https://brave.com/search/).

