"""Writes a sleep story (narration + YouTube metadata + scene visuals) with Claude."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel

from .config import Config

SETTINGS = ["mountains", "hills", "forest", "lake", "sea", "village", "snowfield", "meadow"]
TIMES = ["night", "twilight", "dawn"]
WEATHER = ["clear", "mist", "rain", "snow"]
MOONS = ["none", "crescent", "half", "full"]
PALETTES = ["indigo", "violet", "teal", "amber", "rose", "slate"]


class Scene(BaseModel):
    narration: str
    setting: Literal["mountains", "hills", "forest", "lake", "sea", "village", "snowfield", "meadow"]
    time_of_day: Literal["night", "twilight", "dawn"]
    weather: Literal["clear", "mist", "rain", "snow"]
    moon: Literal["none", "crescent", "half", "full"]


class Story(BaseModel):
    title: str
    description: str
    tags: list[str]
    thumbnail_text: str
    palette: Literal["indigo", "violet", "teal", "amber", "rose", "slate"]
    scenes: list[Scene]

    def word_count(self) -> int:
        return sum(len(s.narration.split()) for s in self.scenes)


def _enum(values: list[str]) -> dict:
    return {"type": "string", "enum": values}


SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "thumbnail_text": {"type": "string"},
        "palette": _enum(PALETTES),
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "narration": {"type": "string"},
                    "setting": _enum(SETTINGS),
                    "time_of_day": _enum(TIMES),
                    "weather": _enum(WEATHER),
                    "moon": _enum(MOONS),
                },
                "required": ["narration", "setting", "time_of_day", "weather", "moon"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "description", "tags", "thumbnail_text", "palette", "scenes"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You write original sleep stories for the YouTube channel "{channel}". Listeners are adults lying in bed who want to fall asleep while you talk. Each story is read aloud by a text-to-speech voice over soft ambient sound and slowly changing illustrations.

How the stories feel:
- Calm, warm, slow and safe. Nothing happens that could wake anyone up: no danger, conflict, suspense, mystery to solve, cliffhanger, loud noise, sudden event, sadness or worry.
- Rich, gentle sensory detail: soft sounds, textures, warmth, light, smells, the feeling of the air. Unhurried pacing, plain vocabulary, flowing sentences mixed with short quiet ones.
- The story drifts rather than builds. Towards the end it becomes slower, quieter and a little repetitive, and the last scene softly lets the listener go to sleep.
- The first scene opens with a short, kind welcome from the narrator (two to four sentences): an invitation to get comfortable, let the day go and breathe slowly. Then the story begins.
- Entirely original. No existing characters, books, films, brands, real people or real named businesses.
- No health or medical claims.
{style_notes}
Writing for a text-to-speech voice:
- Plain prose only: no headings, lists, emojis, sound-effect cues, stage directions or text in brackets.
- Spell out numbers. Avoid abbreviations, unusual invented names and words that are hard to pronounce.
- Paragraphs of two to five sentences, separated by one blank line.

Scenes:
- Split the story into the requested number of scenes of similar length. Each scene's "narration" is that part of the story.
- For each scene choose the illustration shown while it is read: a stylized, painterly landscape silhouette. Pick "setting", "time_of_day", "weather" and "moon" so they fit the scene. Keep the look consistent within the story, changing it only where the story moves somewhere else. Prefer "night"; use "twilight" or "dawn" only where the story clearly calls for it.
- "palette" sets the colour mood of the whole video.

YouTube metadata:
- "title": evocative and searchable, at most 90 characters, in the form "<story name> | <phrase>", where the phrase is something people search for, such as "Sleep Story for Grown Ups", "Calm Bedtime Story for Adults" or "Cozy Sleep Story". No clickbait, no capital-letter shouting, no emojis.
- "description": two short, calming paragraphs about the story, without hashtags. A footer is added automatically.
- "tags": ten to fifteen search phrases.
- "thumbnail_text": two to four evocative words shown large on the thumbnail."""

USER_PROMPT = """Write a new sleep story.

Length: about {words} words of narration in total, in {scenes} scenes of about {per_scene} words each. The length matters: read aloud slowly, the narration has to last about {minutes} minutes, so do not make it shorter.

{topic_line}

Titles already on the channel. Choose a clearly different place and theme:
{recent}"""


class StoryError(RuntimeError):
    pass


def _clean_narration(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"[*#_`~]+", "", text)
    text = re.sub(r"\[[^\]]*\]", "", text)
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    return "\n\n".join(p for p in paragraphs if p)


def _uses_server_fallback(model: str) -> bool:
    return model.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-fable", "claude-mythos"))


def write_story(cfg: Config, recent_titles: list[str], topic: str = "") -> tuple[Story, dict]:
    """Returns the story and usage info: {"input_tokens", "output_tokens", "cost_usd"}."""
    if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")):
        raise StoryError("Brak klucza Claude: wpisz ANTHROPIC_API_KEY w pliku .env i zrestartuj narzędzie")
    s = cfg.story
    words = int(s.target_minutes * s.words_per_minute)
    per_scene = max(80, words // max(1, s.scenes))
    style = cfg.channel.style_notes.strip()
    system = SYSTEM_PROMPT.format(
        channel=cfg.channel.name,
        style_notes=f"\nChannel style:\n{style}\n" if style else "",
    )
    if topic:
        topic_line = f"The story should be about: {topic.strip()}"
    else:
        topic_line = "Choose the place and theme yourself: somewhere peaceful and cozy that suits falling asleep."
    recent = "\n".join(f"- {t}" for t in recent_titles) or "- (none yet)"
    user = USER_PROMPT.format(
        words=words, scenes=s.scenes, per_scene=per_scene, minutes=s.target_minutes,
        topic_line=topic_line, recent=recent,
    )

    params: dict = dict(
        model=s.model,
        max_tokens=32000,
        output_config={"effort": s.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    if _uses_server_fallback(s.model):
        # If a safety classifier declines, the API re-runs the request on a fallback model.
        params["betas"] = ["server-side-fallback-2026-07-01"]
        params["fallbacks"] = "default"

    try:
        client = anthropic.Anthropic(max_retries=3)
        with client.beta.messages.stream(**params) as stream:
            msg = stream.get_final_message()
    except anthropic.AuthenticationError as exc:
        raise StoryError("Nieprawidłowy klucz ANTHROPIC_API_KEY w pliku .env") from exc
    except anthropic.PermissionDeniedError as exc:
        raise StoryError(f"Brak uprawnień do modelu {s.model}: {exc.message}") from exc
    except anthropic.NotFoundError as exc:
        raise StoryError(f"Nieznany model {s.model} (sprawdź channel.toml)") from exc
    except anthropic.RateLimitError as exc:
        raise StoryError("Limit zapytań API Claude - spróbuję później") from exc
    except anthropic.APIStatusError as exc:
        raise StoryError(f"Błąd API Claude ({exc.status_code}): {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise StoryError("Brak połączenia z API Claude") from exc
    except anthropic.AnthropicError as exc:  # e.g. no API key configured at all
        raise StoryError(f"Claude niedostępny - sprawdź ANTHROPIC_API_KEY w pliku .env ({exc})") from exc

    if msg.stop_reason == "refusal":
        raise StoryError("Claude odmówił napisania tej historii - zmień temat")
    if msg.stop_reason == "max_tokens":
        raise StoryError("Odpowiedź Claude została ucięta (za długa historia)")

    # Text after the last fallback switch (if any) is the final answer.
    blocks = list(msg.content)
    last_fallback = max((i for i, b in enumerate(blocks) if b.type == "fallback"), default=-1)
    text = "".join(b.text for b in blocks[last_fallback + 1:] if b.type == "text")
    try:
        story = Story.model_validate_json(text)
    except ValueError as exc:
        raise StoryError(f"Niepoprawny format odpowiedzi Claude: {exc}") from exc

    for scene in story.scenes:
        scene.narration = _clean_narration(scene.narration)
    story.scenes = [sc for sc in story.scenes if sc.narration]
    if len(story.scenes) < 2:
        raise StoryError("Historia ma za mało scen")
    story.title = story.title.strip()[:100]
    story.tags = [t.strip() for t in story.tags if t.strip()][:20]

    usage = msg.usage
    in_tok = (usage.input_tokens or 0) + (getattr(usage, "cache_read_input_tokens", 0) or 0) \
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
    out_tok = usage.output_tokens or 0
    cost = in_tok / 1e6 * s.price_input_per_mtok + out_tok / 1e6 * s.price_output_per_mtok
    return story, {"input_tokens": in_tok, "output_tokens": out_tok, "cost_usd": round(cost, 4)}


def load_demo_story() -> Story:
    path = Path(__file__).with_name("demo_story.json")
    return Story.model_validate_json(path.read_text(encoding="utf-8"))
