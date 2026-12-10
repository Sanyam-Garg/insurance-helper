import re
import unicodedata

_CHAR_REPLACEMENTS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u200b": "",
        "\ufeff": "",
    }
)

_WHITESPACE_RE = re.compile(r"\s+")
_HYPHEN_WRAP_RE = re.compile(r"([a-z])-\s+([a-z])")
_DIGIT_MASK_RE = re.compile(r"\d+")


def normalize_text(text: str) -> str:
    """Normalize ligatures (NFKC), smart punctuation, and whitespace."""
    if not text:
        return ""
    cleaned = unicodedata.normalize("NFKC", text).translate(_CHAR_REPLACEMENTS)
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def normalize_for_quote_match(text: str) -> str:
    """Normalize text for verbatim quote matching, healing soft line-break hyphens."""
    cleaned = normalize_text(text)
    return _HYPHEN_WRAP_RE.sub(r"\1\2", cleaned)


def mask_digits(text: str) -> str:
    """Mask numbers for detecting repeating headers/footers like 'Page 1 of 31'."""
    return _DIGIT_MASK_RE.sub("#", normalize_text(text)).lower()
