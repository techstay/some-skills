"""Base transcriber interface."""

from abc import ABC, abstractmethod
from pathlib import Path


class BaseTranscriber(ABC):
    """Abstract base class for audio transcribers."""

    name: str = ""

    @abstractmethod
    def transcribe(
        self,
        audio_path: Path,
        language: str = "auto",
        timestamps: bool = False,
        **kwargs,
    ) -> str:
        """Transcribe an audio file and return the transcript text."""
