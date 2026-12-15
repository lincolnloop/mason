"""Small helpers for writing Markdown, copied from mason's own rather than imported, so the
pack depends only on artifacts.api."""


def quantity(number: int, noun: str, plural: str | None = None) -> str:
    return f'{number} {noun if number == 1 else plural or noun + "s"}'


def cell(text: str) -> str:
    return text.replace('|', '\\|').replace('\n', ' ')
