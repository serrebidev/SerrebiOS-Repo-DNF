#!/usr/bin/python3
"""Run Fenrir while a text console is in front, and give it sound there.

The desktop keeps the keyboard to itself: Fenrir starts when someone switches to a text
console and stops when they leave. Sound goes to the person logged in on that console. At a
login prompt nobody's sound server can use the card, so speech goes straight to it.
"""
import fcntl
import os
import re
import select
import shutil
import subprocess
import sys
import time

RUN = "/run/fenrir"
KDGETMODE, KD_TEXT = 0x4B3B, 0


def text_console(number):
    """Whether a login prompt or someone's login is on this console, and not a desktop."""
    if not (os.path.isdir(f"/sys/fs/cgroup/system.slice/system-getty.slice/getty@tty{number}.service") or person(number)):
        return False
    try:
        tty = os.open(f"/dev/tty{number}", os.O_RDONLY | os.O_NOCTTY)
    except OSError:
        return False
    try:
        return int.from_bytes(fcntl.ioctl(tty, KDGETMODE, bytes(4)), sys.byteorder) == KD_TEXT
    finally:
        os.close(tty)


def loginctl(*arguments):
    return subprocess.run(["loginctl", *arguments], capture_output=True, text=True).stdout


def person(number):
    """The user ID logged in on this console, or None."""
    session = loginctl("show-seat", "seat0", "--value", "-p", "ActiveSession").strip()
    if not session:
        return None
    found = dict(line.split("=", 1) for line in loginctl("show-session", session, "-p", "VTNr", "-p", "User", "-p", "Class").splitlines())
    return found["User"] if found.get("VTNr") == str(number) and found.get("Class") == "user" else None


def card(pcm):
    """ALSA's name of the first output that is not a screen, from the text of /proc/asound/pcm."""
    outputs = [(int(one[1]), int(one[2]), one[0]) for line in pcm.splitlines()
               if "playback" in line and (one := re.match(r"(\d+)-(\d+):.*", line))]
    outputs.sort(key=lambda one: ("HDMI" in one[2] or "DisplayPort" in one[2], one[:2]))
    if not outputs:
        return "default"
    number, device, _ = outputs[0]
    return f"sysdefault:{number}" if device == 0 else f"plughw:{number},{device}"


def target(number):
    """Where speech goes now: a sound server's socket, or a sound card."""
    user = person(number)
    if user and os.path.exists(socket := f"/run/user/{user}/pulse/native"):
        return socket
    try:
        with open("/proc/asound/pcm") as file:
            return card(file.read())
    except FileNotFoundError:  # no sound card yet
        return "default"


def start(output):
    """Start a Speech Dispatcher that plays there, and Fenrir when it answers."""
    shutil.rmtree(f"{RUN}/config", ignore_errors=True)
    shutil.copytree("/etc/speech-dispatcher", f"{RUN}/config")
    server = output.startswith("/")
    with open(f"{RUN}/config/speechd.conf", "a") as file:
        file.write('\nAudioOutputMethod "pulse"\n' if server else f'\nAudioOutputMethod "alsa"\nAudioALSADevice "{output}"\n')
    socket = f"{RUN}/speechd.sock"
    if os.path.exists(socket):
        os.unlink(socket)
    env = {**os.environ, "SPEECHD_ADDRESS": f"unix_socket:{socket}", "PULSE_SERVER": f"unix:{output if server else '/nonexistent'}"}
    speaker = subprocess.Popen(["speech-dispatcher", "-s", "-t", "0", "-c", "unix_socket", "-S", socket, "-P", f"{RUN}/speechd.pid",
                                "-C", f"{RUN}/config", "-L", RUN], env=env)
    while not os.path.exists(socket):
        if speaker.poll() is not None:
            sys.exit("Speech Dispatcher did not start")
        time.sleep(.05)
    return speaker, subprocess.Popen(["/opt/fenrir/fenrir", "-f"], env=env)


def stop(*processes):
    for process in processes:
        process.terminate()
    for process in processes:
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def read_console(number, active):
    """Read this console until another one is in front."""
    output = target(number)
    speaker, fenrir = start(output)
    sessions = None
    while active() == number and text_console(number):
        if fenrir.poll() is not None or speaker.poll() is not None:
            stop(fenrir, speaker)
            if fenrir.returncode:
                sys.exit("Fenrir or Speech Dispatcher stopped")
            # Someone quit Fenrir. It comes back with the next switch to a console.
            while active() == number:
                time.sleep(.5)
            return
        # A login or logout moves the sound.
        now = os.stat("/run/systemd/sessions").st_mtime_ns
        if now != sessions:
            sessions = now
            new = target(number)
            if new != output:
                output = new
                stop(fenrir, speaker)
                speaker, fenrir = start(output)
        time.sleep(.1)
    stop(fenrir, speaker)


def main():
    with open("/sys/class/tty/tty0/active") as file:
        def active():
            file.seek(0)
            return int(file.read().strip().removeprefix("tty"))

        # The kernel wakes this up when another console comes to the front.
        switched = select.poll()
        switched.register(file, select.POLLPRI | select.POLLERR)
        while True:
            number = active()
            # A login prompt can come a moment after its console does.
            for _ in range(20):
                if active() != number or text_console(number):
                    break
                time.sleep(.1)
            if text_console(number):
                read_console(number, active)
            elif active() == number:
                switched.poll()


if __name__ == "__main__":
    main()
