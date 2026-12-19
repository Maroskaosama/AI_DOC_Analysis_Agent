from pathlib import Path

from common.config import effective_prompt_version

_DIR = Path(__file__).parent


def load(name: str, version: str | None = None) -> str:
    v = version or effective_prompt_version()
    return (_DIR / v / f"{name}.md").read_text()


def render(name: str, **values: str) -> str:
    # str.replace instead of str.format so JSON braces in prompts need no escaping
    text = load(name)
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text
