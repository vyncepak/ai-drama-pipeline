"""4-layer anti-repetition guard against data/history.json:
  1) story premise/hook similarity (Jaccard token set)
  2) Pixabay video IDs never reused
  3) Pixabay audio IDs never reused
  4) Pollinations prompt hashes + (voice, rate, caption_style) combos never reused
"""
import hashlib
import re


def _tokens(s: str):
    return set(re.findall(r"[a-z0-9]+", (s or "").lower()))


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.strip().lower().encode()).hexdigest()[:16]


class UniquenessGuard:
    def __init__(self, history):
        self.history = history or []
        recent = self.history[-50:]
        self._recent_premises = [h.get("premise", "") for h in recent]
        self._recent_hooks = [h.get("hook", "") for h in recent]
        self._used_video_ids = {
            v for h in self.history for v in h.get("used_assets", {}).get("pixabay_video_ids", [])
        }
        self._used_audio_ids = {
            v for h in self.history for v in h.get("used_assets", {}).get("pixabay_audio_ids", [])
        }
        self._used_hashes = {
            v for h in self.history for v in h.get("used_assets", {}).get("pollinations_hashes", [])
        }
        self._used_styles = {
            v for h in self.history for v in h.get("used_assets", {}).get("style_combos", [])
        }

    def premise_ok(self, premise: str, hook: str = "") -> bool:
        for p in self._recent_premises:
            if p and _jaccard(premise, p) > 0.55:
                return False
        for h in self._recent_hooks:
            if h and hook and _jaccard(hook, h) > 0.60:
                return False
        return True

    def filter_video_ids(self, ids):
        return [i for i in ids if i not in self._used_video_ids]

    def filter_audio_ids(self, ids):
        return [i for i in ids if i not in self._used_audio_ids]

    def prompt_ok(self, prompt: str) -> bool:
        return prompt_hash(prompt) not in self._used_hashes

    def style_ok(self, voice: str, rate: str, caption_style: str) -> bool:
        key = f"{voice}|{rate}|{caption_style}"
        return key not in self._used_styles