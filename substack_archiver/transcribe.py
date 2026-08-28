from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from substack_archiver.config import Config

log = logging.getLogger(__name__)

_model = None
_dll_dirs_ready = False
_TURBO_FALLBACKS = (
    "large-v3-turbo",
    "deepdml/faster-whisper-large-v3-turbo-ct2",
    "large-v3",
)


def _add_cuda_dll_dirs() -> None:
    """Make pip-installed CUDA 12 DLLs (cublas64_12.dll, etc.) visible on Windows."""
    global _dll_dirs_ready
    if _dll_dirs_ready or sys.platform != "win32":
        return
    roots: list[Path] = [Path(sys.prefix)]
    site_packages = Path(sys.prefix) / "Lib" / "site-packages"
    if site_packages.is_dir():
        roots.append(site_packages)
    added: list[str] = []
    for root in roots:
        nvidia = root / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in nvidia.glob("*/bin"):
            if not bin_dir.is_dir():
                continue
            path = str(bin_dir.resolve())
            try:
                os.add_dll_directory(path)
            except (FileNotFoundError, OSError):
                continue
            os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
            added.append(path)
    if added:
        log.info("Added %d CUDA DLL directories to PATH", len(added))
    _dll_dirs_ready = True


def _candidate_models(requested: str) -> list[str]:
    names = [requested]
    if requested == "large-v3-turbo":
        names.extend(_TURBO_FALLBACKS[1:])
    elif requested not in _TURBO_FALLBACKS:
        names.append("large-v3")
    seen: set[str] = set()
    ordered: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def _load_model(cfg: Config, *, force_cpu: bool = False):
    global _model
    if _model is not None:
        return _model

    _add_cuda_dll_dirs()
    from faster_whisper import WhisperModel

    last_error: Exception | None = None
    if not force_cpu:
        for name in _candidate_models(cfg.WHISPER_MODEL):
            try:
                log.info(
                    "Loading Whisper model %s on cuda (compute_type=%s)",
                    name,
                    cfg.COMPUTE_TYPE,
                )
                _model = WhisperModel(name, device="cuda", compute_type=cfg.COMPUTE_TYPE)
                log.info("Whisper model loaded on CUDA")
                return _model
            except Exception as exc:  # model id or CUDA init can fail
                last_error = exc
                log.warning("Could not load %s on CUDA: %s", name, exc)

    try:
        log.warning(
            "CUDA load failed; falling back to CPU (int8). This is impractically slow "
            "for a large backlog."
        )
        _model = WhisperModel(
            _candidate_models(cfg.WHISPER_MODEL)[-1],
            device="cpu",
            compute_type="int8",
        )
        log.info("Whisper model loaded on CPU")
        return _model
    except Exception as exc:
        raise RuntimeError(
            "Failed to load a faster-whisper model on CUDA or CPU. "
            "Install a CUDA runtime or try --whisper-model large-v3."
        ) from (exc if last_error is None else last_error)


def transcribe(audio_path: Path, cfg: Config) -> Path | None:
    dest = cfg.transcripts_dir / f"{audio_path.stem}.txt"
    if dest.exists():
        log.info("  transcript: skip (exists) %s", dest.name)
        return dest

    model = _load_model(cfg)
    log.info("  transcript: transcribing %s", audio_path.name)
    try:
        segments, info = model.transcribe(
            str(audio_path),
            vad_filter=True,
            language=cfg.LANGUAGE,
        )
    except RuntimeError as exc:
        if "cublas" not in str(exc).lower() and "cuda" not in str(exc).lower():
            raise
        log.warning("CUDA encode failed (%s); reloading model on CPU", exc)
        global _model
        _model = None
        model = _load_model(cfg, force_cpu=True)
        segments, info = model.transcribe(
            str(audio_path),
            vad_filter=True,
            language=cfg.LANGUAGE,
        )
    detected = getattr(info, "language", None)
    if detected:
        log.info("  transcript: language=%s", detected)

    lines: list[str] = []
    for segment in segments:
        text = (segment.text or "").strip()
        if text:
            lines.append(text)
    dest.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    log.info("  transcript: wrote %s", dest.name)
    return dest
