import re


def normalize_text(text: str, max_length: int = 4000) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_length]
