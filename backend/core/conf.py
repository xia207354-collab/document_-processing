#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

from functools import lru_cache

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from .path_conf import EnvFilePath


class Settings(BaseSettings):
    """Global Settings."""

    model_config = SettingsConfigDict(
        env_file=str(EnvFilePath),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    OPENAI_KEY: str
    OPENAI_BASE_URL: str
    MINERU_API_TOKEN: str
    Mineru_BASE_URL_Extract_Task: str
    Mineru_BASE_URL_File_Urls_Batch: str


@lru_cache
def get_settings() -> Settings:
    return Settings()


try:
    settings = get_settings()
except ValidationError as exc:
    required_fields = (
        "OPENAI_KEY",
        "OPENAI_BASE_URL",
        "MINERU_API_TOKEN",
        "Mineru_BASE_URL_Extract_Task",
        "Mineru_BASE_URL_File_Urls_Batch",
    )
    raise RuntimeError(
        "Failed to load settings from "
        f"'{EnvFilePath}'. Put an external .env file next to the exe "
        f"and make sure these keys exist: {', '.join(required_fields)}."
    ) from exc
