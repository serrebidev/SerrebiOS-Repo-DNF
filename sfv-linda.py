"""Start Street Fighter V Access inside Proton. The Python that the mod carries runs this, in Windows.

With a game's command it starts the mod and then the game, as the mod's own start_with_game.pyw does. The mod itself
stays as it is. Only two parts of it do not work in Proton and are replaced here: its speech library does not find
Linda, although NVDA's own library does, and it cannot take pictures of the screen, which only Alt+S needs.
"""
import ctypes
import subprocess
import sys
from pathlib import Path

MOD = Path(__file__).resolve().parent
GAME = sys.argv[1:]


class Linda:
    name = "Linda"

    def __init__(self):
        self.library = ctypes.WinDLL(str(MOD / "nvdaControllerClient64.dll"))
        self.library.nvdaController_speakText.argtypes = self.library.nvdaController_brailleMessage.argtypes = [ctypes.c_wchar_p]
        if self.library.nvdaController_testIfRunning():
            raise OSError("Linda is not running")

    def speak(self, text, interrupt):
        text = text.replace("\0", "")
        if interrupt:
            self.library.nvdaController_cancelSpeech()
        self.library.nvdaController_speakText(text)
        self.library.nvdaController_brailleMessage(text)

    def silence(self):
        self.library.nvdaController_cancelSpeech()


class NoCapture:
    def frame(self, *_, **_more):
        return None

    def close(self):
        pass


if GAME:
    logs = MOD / "snapshots"
    logs.mkdir(exist_ok=True)
    with open(logs / "console-log.txt", "wb") as log:
        subprocess.Popen([sys.executable, "-E", "-s", __file__], cwd=MOD, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    # Proton translates only the first path of a command.
    sys.exit(subprocess.call(["Z:" + GAME[0].replace("/", "\\"), *GAME[1:]]))

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
from sfv_access import app, speech  # noqa: E402

prism = speech.PrismVoice


def voice():
    try:
        return Linda()
    except (OSError, AttributeError) as problem:
        print(problem)
        return prism()


speech.PrismVoice = voice
app.Capture = NoCapture
sys.argv[1:] = ["--with-game"]
app.main()
