"""Mistral engines (PROJ-6): live recognition, translation and speech synthesis (EU address)."""

from audio_translator.engines.mistral.recognition import make_mistral_recognition
from audio_translator.engines.mistral.synthesis import make_mistral_synthesis
from audio_translator.engines.mistral.translation import make_mistral_translation

__all__ = ["make_mistral_recognition", "make_mistral_synthesis", "make_mistral_translation"]
