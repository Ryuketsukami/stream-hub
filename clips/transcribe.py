"""Speech to text with word times: `program.mp4` in, `transcript.json` out."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import ctranslate2
import numpy
from faster_whisper import WhisperModel

from hub import paths
from hub.session import Session

from . import media

TRANSCRIPT = "transcript.json"
GPU_MODEL = "large-v3-turbo"
SAMPLE_RATE = 16000


def model_dir() -> Path:
    return paths.data_dir() / "cache" / "whisper"


def cpu_model(language: str) -> str:
    return "small.en" if language == "en" else "small"


def _find_nvidia_libraries() -> None:
    """Make the NVIDIA libraries installed by the `clips-gpu` extra loadable.

    They arrive as Python packages under `nvidia/`, where the system loader does not look.
    """
    import ctypes
    import importlib.util
    import os

    spec = importlib.util.find_spec("nvidia")
    if spec is None or not spec.submodule_search_locations:
        return
    for root in map(Path, spec.submodule_search_locations):
        if os.name == "nt":
            for folder in root.glob("*/bin"):
                os.add_dll_directory(str(folder))
                os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"
        else:
            for library in sorted(root.glob("*/lib/lib*.so.*")):
                try:
                    ctypes.CDLL(str(library), mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass


def _on_gpu(name: str) -> WhisperModel | None:
    """The model on the graphics card, or None when CUDA does not work here. One second of silence proves it."""
    try:
        _find_nvidia_libraries()
        if ctranslate2.get_cuda_device_count() == 0:
            return None
        model = WhisperModel(name, device="cuda", compute_type="float16", download_root=str(model_dir()))
        segments, _ = model.transcribe(numpy.zeros(SAMPLE_RATE, dtype=numpy.float32), language="en")
        list(segments)
        return model
    except Exception as problem:  # a missing CUDA library shows up as several unrelated error types
        print(f"the graphics card cannot run whisper ({problem}); using the processor", file=sys.stderr)
        return None


def load_model(settings: dict[str, Any]) -> tuple[WhisperModel, str, str]:
    """The model, its name and the device it runs on."""
    wanted, device = settings["whisper_model"], settings["whisper_device"]
    if device not in ("auto", "cuda", "cpu"):
        raise ValueError(f"[clips] whisper_device is {device!r}; expected auto, cuda or cpu")
    if device != "cpu":
        name = wanted or GPU_MODEL
        model = _on_gpu(name)
        if model is not None:
            return model, name, "cuda"
    name = wanted or cpu_model(settings["language"])
    return WhisperModel(name, device="cpu", compute_type="int8", download_root=str(model_dir())), name, "cpu"


def audio(recording: Path) -> numpy.ndarray:
    """The sound of a recording as whisper wants it: one channel, 16 kHz, floats. Decoded by ffmpeg."""
    raw = media.ffmpeg(["-i", str(recording), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"])
    return numpy.frombuffer(raw, dtype="<f4")


def transcribe(session: Session, settings: dict[str, Any]) -> dict[str, Any]:
    recording = media.program(session)
    model, name, device = load_model(settings)
    found, _ = model.transcribe(audio(recording), language=settings["language"], word_timestamps=True, vad_filter=True)
    segments = [
        {
            "start": round(segment.start, 3),
            "end": round(segment.end, 3),
            "text": segment.text.strip(),
            "words": [
                {"start": round(word.start, 3), "end": round(word.end, 3), "word": word.word.strip()}
                for word in segment.words or []
            ],
        }
        for segment in found
    ]
    transcript = {"language": settings["language"], "model": name, "device": device, "segments": segments}
    (session.folder / TRANSCRIPT).write_text(json.dumps(transcript, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return transcript


def load(session: Session) -> dict[str, Any] | None:
    path = session.folder / TRANSCRIPT
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def words(transcript: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every word of the transcript in order, each with `start`, `end` and `word`."""
    return [word for segment in (transcript or {}).get("segments", []) for word in segment["words"]]


@dataclass(frozen=True)
class Sentence:
    start: float
    end: float
    text: str


def sentences(words: list[dict[str, Any]]) -> list[Sentence]:
    """The words grouped into sentences. A sentence ends at a word that ends with . ? or !"""
    found: list[Sentence] = []
    group: list[dict[str, Any]] = []
    for position, word in enumerate(words):
        group.append(word)
        if word["word"].rstrip("\"')").endswith((".", "?", "!")) or position == len(words) - 1:
            found.append(Sentence(group[0]["start"], group[-1]["end"], " ".join(w["word"] for w in group)))
            group = []
    return found
