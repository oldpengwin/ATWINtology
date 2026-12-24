"""Compose the three read/write services around one config and database."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import Config, load_config
from .lexicon import LexiconService
from .retrieval import RetrievalService
from .semantics_gate import load_semantics
from .taxonomy import TaxonomyService
from .translate import TranslationService


@dataclass
class Runtime:
    config: Config
    service: LexiconService
    retrieval: RetrievalService
    translation: TranslationService
    semantics: Any
    taxonomy: Any

    def close(self) -> None:
        self.service.db.close()


def build_runtime(config: Config | None = None) -> Runtime:
    resolved = config or load_config()
    from .workspace import prepare_workspace

    prepare_workspace(resolved)
    service = LexiconService(resolved)
    retrieval = RetrievalService(service)
    taxonomy = TaxonomyService(service, retrieval)
    translation = TranslationService(service, retrieval)
    semantics = load_semantics(resolved, service.db)
    return Runtime(resolved, service, retrieval, translation, semantics, taxonomy)
