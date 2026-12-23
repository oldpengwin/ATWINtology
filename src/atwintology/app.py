"""Compose the three read/write services around one config and database."""

from __future__ import annotations

from dataclasses import dataclass

from .config import Config, load_config
from .lexicon import LexiconService
from .retrieval import RetrievalService
from .translate import TranslationService


@dataclass
class Runtime:
    config: Config
    service: LexiconService
    retrieval: RetrievalService
    translation: TranslationService

    def close(self) -> None:
        self.service.db.close()


def build_runtime(config: Config | None = None) -> Runtime:
    resolved = config or load_config()
    service = LexiconService(resolved)
    retrieval = RetrievalService(service)
    translation = TranslationService(service, retrieval)
    return Runtime(resolved, service, retrieval, translation)
