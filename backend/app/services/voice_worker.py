"""Run in the optional, separate Kokoro-ONNX Python environment.

This is a local subprocess, not an HTTP service. Inputs are a trusted job file
written by the backend; stdout is not used as a media transport.
"""
import json
import os
import sys
from pathlib import Path


def main():
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    # Deliberately keep speech generation off the GPU used by image/video models.
    os.environ["ONNX_PROVIDER"] = "CPUExecutionProvider"
    from kokoro_onnx import Kokoro
    import soundfile as sf

    kokoro = Kokoro(job["model"], job["voices"])
    for line in job["lines"]:
        samples, sample_rate = kokoro.create(
            line["text"], voice=line["voice"], speed=line["speed"], lang=line["lang"]
        )
        sf.write(line["output"], samples, sample_rate, subtype="PCM_16", format="WAV")


if __name__ == "__main__":
    main()
