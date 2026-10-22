"""English voice contract: no translation calls or additional inference."""
import unicodedata


def is_cjk(character):
    code = ord(character)
    return (0x2E80 <= code <= 0x33FF or 0x3400 <= code <= 0x9FFF
            or 0xF900 <= code <= 0xFAFF or 0xFE30 <= code <= 0xFE4F
            or 0x20000 <= code <= 0x323AF)


def english_request(value):
    """Remove unwanted framework characters from the actual provider payload."""
    if isinstance(value, str):
        return "".join(c for c in value if not is_cjk(c))
    if isinstance(value, list):
        return [english_request(item) for item in value]
    if isinstance(value, dict):
        return {english_request(key): english_request(item) for key, item in value.items()}
    return value


def non_english_script(text):
    return any(is_cjk(c) or (c.isalpha() and "LATIN" not in unicodedata.name(c, "")) for c in text)
