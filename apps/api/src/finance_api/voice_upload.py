"""Stream the two multipart fields into bounded memory without spooling audio to disk."""

from __future__ import annotations

import asyncio
import logging

from fastapi import Request
from python_multipart import MultipartParser
from python_multipart.exceptions import FormParserError
from python_multipart.multipart import parse_options_header

from finance_core.errors import ValidationFailedError
from finance_core.speech import (
    MAX_AUDIO_BYTES,
    SPEECH_LANGUAGES,
    SpeechInputLanguage,
    audio_too_large,
)

_MAX_BODY_BYTES = MAX_AUDIO_BYTES + 4096
_UPLOAD_TIMEOUT_SECONDS = 15
_LANGUAGES = {choice.encode(): code for choice, code in SPEECH_LANGUAGES.items()}
_PARSER_LOGGER = logging.Logger("voice_multipart")
_PARSER_LOGGER.disabled = True  # Parser warnings can include bytes from a malformed request.


def _invalid_form() -> ValidationFailedError:
    return ValidationFailedError("Send one recording and select its language.", code="voice_audio")


class _VoiceForm:
    """Collect exactly one audio part and one language field."""

    def __init__(self) -> None:
        self.parts: dict[bytes, bytearray] = {}
        self.mime = b""
        self.ended = False
        self._field = b""
        self._header_name = bytearray()
        self._header_value = bytearray()
        self._headers: dict[bytes, bytes] = {}

    def _part_begin(self) -> None:
        self._headers.clear()

    def _header_field(self, data: bytes, start: int, end: int) -> None:
        self._header_name.extend(data[start:end])

    def _header_data(self, data: bytes, start: int, end: int) -> None:
        self._header_value.extend(data[start:end])

    def _header_end(self) -> None:
        name = bytes(self._header_name).lower()
        if name in self._headers:
            raise _invalid_form()
        self._headers[name] = bytes(self._header_value)
        self._header_name.clear()
        self._header_value.clear()

    def _headers_finished(self) -> None:
        disposition, params = parse_options_header(self._headers.get(b"content-disposition"))
        field = params.get(b"name", b"")
        if (
            disposition != b"form-data"
            or field not in (b"audio", b"language")
            or field in self.parts
        ):
            raise _invalid_form()
        self._field = field
        self.parts[field] = bytearray()
        if field == b"audio":
            self.mime, _ = parse_options_header(self._headers.get(b"content-type"))
            self.mime = self.mime.lower()

    def _part_data(self, data: bytes, start: int, end: int) -> None:
        value = self.parts[self._field]
        length = len(value) + end - start
        if self._field == b"audio" and length > MAX_AUDIO_BYTES:
            raise audio_too_large()
        if self._field == b"language" and length > 16:
            raise _invalid_form()
        value.extend(memoryview(data)[start:end])

    def _end(self) -> None:
        self.ended = True

    def parser(self, boundary: bytes) -> MultipartParser:
        parser = MultipartParser(
            boundary,
            callbacks={
                "on_part_begin": self._part_begin,
                "on_header_field": self._header_field,
                "on_header_value": self._header_data,
                "on_header_end": self._header_end,
                "on_headers_finished": self._headers_finished,
                "on_part_data": self._part_data,
                "on_end": self._end,
            },
            max_header_count=4,
            max_header_size=512,
        )
        parser.logger = _PARSER_LOGGER
        return parser


async def read_voice_upload(request: Request) -> tuple[bytes, bytes, SpeechInputLanguage]:
    content_type, params = parse_options_header(request.headers.get("content-type"))
    boundary = params.get(b"boundary")
    if content_type.lower() != b"multipart/form-data" or not boundary:
        raise _invalid_form()
    # Enforce the same limit for clients without Content-Length and for chunked uploads.
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise _invalid_form() from None
    if length > _MAX_BODY_BYTES:
        raise audio_too_large()

    form = _VoiceForm()
    received = 0
    try:
        parser = form.parser(boundary)
        async with asyncio.timeout(_UPLOAD_TIMEOUT_SECONDS):
            async for chunk in request.stream():
                received += len(chunk)
                if received > _MAX_BODY_BYTES:
                    raise audio_too_large()
                if chunk:
                    parser.write(chunk)
    except (FormParserError, TimeoutError):
        raise _invalid_form() from None
    audio = form.parts.get(b"audio")
    language = _LANGUAGES.get(bytes(form.parts.get(b"language", b"")))
    if not form.ended or not audio or language is None:
        raise _invalid_form()
    return bytes(audio), form.mime, language
