"""Light voice: Piper (local). The backup while the natural voice loads, and a main voice you can pick in Settings, Models."""
import os
from hommie.core import HERE, play_wav, pronounce, temp_wav

PRIORITY = 31
REQUIRES = ["piper"]
VOICE_FILE = "en_US-kristin-medium.onnx"

class Piper:
    def __init__(self):
        self.v = None

    def render(self, text):
        """Text -> path of a wav (the caller plays and deletes it). Piper renders about 2.5x faster than she talks, even
        on this laptop, so it is the light voice: the natural voice's backup, or her main voice when you pick it."""
        import wave
        if self.v is None:
            from piper import PiperVoice
            self.v = PiperVoice.load(os.path.join(HERE, "voices", VOICE_FILE))
        wav = temp_wav()
        with wave.open(wav, "wb") as w:
            self.v.synthesize_wav(pronounce(text), w)
        return wav

    def speak(self, text):
        play_wav(self.render(text))

def setup(ctx):
    if not os.path.exists(os.path.join(HERE, "voices", VOICE_FILE)):
        raise FileNotFoundError("voice file missing in voices/")
    ctx.provide("tts", Piper(), "piper", priority=50)
