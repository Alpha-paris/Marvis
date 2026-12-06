"""Test double for Argos: en/fr/ar with a tiny phrasebook."""
PHRASES = {("en", "fr"): {"hello.": "Bonjour.", "where is the nearest train station, please?": "Où est la gare la plus proche, s'il vous plaît ?"},
           ("fr", "en"): {"bonjour tout le monde": "Hello everyone"}}

class _T:
    def __init__(self, a, b): self.from_lang, self.to_lang = a, b
    def translate(self, text):
        return PHRASES.get((self.from_lang.code, self.to_lang.code), {}).get(text.lower(), f"[{self.to_lang.code}] {text}")

class _L:
    def __init__(self, code, name): self.code, self.name, self.translations_from = code, name, []
    def get_translation(self, other):
        return next((t for t in self.translations_from if t.to_lang is other), None)

def get_installed_languages():
    langs = [_L("en", "English"), _L("fr", "French"), _L("ar", "Arabic")]
    for a in langs:
        a.translations_from = [_T(a, b) for b in langs if b is not a]
    return langs
