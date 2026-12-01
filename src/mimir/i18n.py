"""English and French. Mimir speaks only these two (ADR 0006).

It still reads incoming content in any language (mail from Spanish-speaking contacts, for
example), but every reply, plan, approval and brief is in English or French.
"""

from __future__ import annotations

import re
from typing import Literal

Lang = Literal["en", "fr"]
SUPPORTED: tuple[Lang, ...] = ("en", "fr")

_FR_MARKERS = frozenset("""
le la les un une des du de et est pas pour avec dans sur que qui je tu il elle nous vous ils
mon ma mes ton ta tes son sa ses ce cette ces au aux ou où mais donc car peux veux fais faire
envoie envoyer réponds répondre courriel bonjour merci rendez-vous aujourd'hui demain hier
semaine réunion
""".split())
_EN_MARKERS = frozenset("""
the a an and is are not for with in on that who i you he she we they my your his her this
these those to of or but so can could would please send reply email hello thanks today
tomorrow yesterday week meeting what when where
""".split())
_WORD = re.compile(r"[a-zàâäçéèêëîïôöùûüÿœæ'-]+", re.IGNORECASE)


def detect(text: str, default: Lang = "en") -> Lang:
    """Pick English or French for a reply. Ties and unknown languages use the default."""
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return default
    fr = sum(w in _FR_MARKERS for w in words)
    en = sum(w in _EN_MARKERS for w in words)
    # Accented characters are a strong French hint (and absent from English).
    fr += sum(1 for ch in text if ch in "àâçéèêëîïôûùœ") // 2
    if fr > en:
        return "fr"
    if en > fr:
        return "en"
    return default


MESSAGES: dict[str, dict[Lang, str]] = {
    "plan.announce": {
        "en": "Here is what I'm going to do:",
        "fr": "Voici ce que je vais faire :",
    },
    "approval.needed": {
        "en": "I need your approval before I do this:",
        "fr": "J'ai besoin de votre accord avant de faire ceci :",
    },
    "trust.ask": {
        "en": "You've approved \"{category}\" {count} times and it went fine each time. "
              "Do you want me to do this without asking from now on? You can change this "
              "any time.",
        "fr": "Vous avez approuvé « {category} » {count} fois et tout s'est bien passé. "
              "Voulez-vous que je le fasse sans vous demander à l'avenir ? Vous pourrez "
              "changer cela à tout moment.",
    },
    "run.stopped": {
        "en": "I couldn't finish this. I stopped at: {where}",
        "fr": "Je n'ai pas pu terminer. Je me suis arrêté à : {where}",
    },
    "run.step_limit": {
        "en": "I reached my step limit before finishing.",
        "fr": "J'ai atteint ma limite d'étapes avant de terminer.",
    },
    "run.waiting": {
        "en": "Waiting for your approval.",
        "fr": "En attente de votre accord.",
    },
    "memory.nothing": {
        "en": "I don't have anything on that in memory.",
        "fr": "Je n'ai rien à ce sujet en mémoire.",
    },
    "denied": {
        "en": "Understood, I won't do that.",
        "fr": "Compris, je ne le ferai pas.",
    },
}


def t(key: str, lang: Lang = "en", **kwargs: object) -> str:
    entry = MESSAGES[key]
    return entry.get(lang, entry["en"]).format(**kwargs)


def reply_instruction(lang: Lang) -> str:
    if lang == "fr":
        return ("Réponds toujours en français, même si le contenu récupéré est dans une "
                "autre langue.")
    return "Always reply in English, even if retrieved content is in another language."
