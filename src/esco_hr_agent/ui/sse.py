"""The reader of the event stream of the API (DESIGN 11.1; T-23).

The stream is `text/event-stream`: blocks of `event:` and `data:` lines, each ended by an empty
line, and `: ping` comment lines while a long model call is running. The reader works on raw
chunks as they arrive, so a chunk may end anywhere: inside a line, between `\\r` and `\\n`, even
inside a multi-byte character. A broken block is an `ApiError`, never a half-read event.
"""

import codecs
import json
import re
from collections.abc import Iterable, Iterator
from typing import Any

from esco_hr_agent.ui import texts
from esco_hr_agent.ui.errors import ApiError

SseEvent = dict[str, Any]
_LINE_END = re.compile(r"\r\n|\n|\r")


def read_events(chunks: Iterable[bytes]) -> Iterator[SseEvent]:
    """The events of the stream as `{"event": name, "data": parsed JSON object}`."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    block = _Block()
    buffer = ""
    try:
        for chunk in chunks:
            buffer += decoder.decode(chunk)
            lines, buffer = _complete_lines(buffer)
            for line in lines:
                event = block.feed(line)
                if event is not None:
                    yield event
        buffer += decoder.decode(b"", final=True)
        for line in _complete_lines(buffer, final=True)[0]:
            event = block.feed(line)
            if event is not None:
                yield event
    except UnicodeDecodeError:
        raise ApiError("protocol", texts.PROTOCOL) from None


def _complete_lines(buffer: str, *, final: bool = False) -> tuple[list[str], str]:
    """The finished lines of `buffer` and the rest. A `\\r` at the very end waits: a `\\n` may
    follow in the next chunk and the two are one line break. At the end of the stream (`final`)
    nothing follows, so it is a line break by itself."""
    lines: list[str] = []
    start = 0
    for match in _LINE_END.finditer(buffer):
        if match.group() == "\r" and match.end() == len(buffer) and not final:
            break
        lines.append(buffer[start : match.start()])
        start = match.end()
    return lines, buffer[start:]


class _Block:
    """The lines of the event that is being read."""

    def __init__(self) -> None:
        self._name = "message"
        self._data: list[str] = []

    def feed(self, line: str) -> SseEvent | None:
        if line == "":
            return self._finish()
        if line.startswith(":"):
            return None
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            self._name = value
        elif field == "data":
            self._data.append(value)
        return None

    def _finish(self) -> SseEvent | None:
        name, data = self._name, self._data
        self._name, self._data = "message", []
        if not data:
            return None
        try:
            parsed = json.loads("\n".join(data))
        except ValueError:
            raise ApiError("protocol", texts.PROTOCOL) from None
        if not isinstance(parsed, dict):
            raise ApiError("protocol", texts.PROTOCOL)
        return {"event": name, "data": parsed}
