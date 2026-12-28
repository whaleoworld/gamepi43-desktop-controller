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
            # (No handler needed; hk_held is checked by other buttons)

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