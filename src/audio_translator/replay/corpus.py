"""Sentence pairs for the generated long test talk (German, natural English translation).

The fake translation works word by word (``replay/long-talk/wordlist-de-en.yaml``), the
reference translation is the natural sentence: BLEU and chrF with fake engines are stable
but not maximal (AK-36).
"""

from __future__ import annotations

PAIRS: tuple[tuple[str, str], ...] = (
    (
        "Willkommen zu unserem Vortrag über Sprache und Technik.",
        "Welcome to our talk about language and technology.",
    ),
    (
        "Heute zeige ich Ihnen, wie die Übersetzung live funktioniert.",
        "Today I will show you how live translation works.",
    ),
    (
        "Zuerst sprechen wir über die Ziele des Projekts.",
        "First we talk about the goals of the project.",
    ),
    (
        "Das System hört zu und übersetzt jeden Satz sofort.",
        "The system listens and translates every sentence immediately.",
    ),
    (
        "Die Zuhörer wählen ihre Sprache auf dem Telefon.",
        "The listeners choose their language on the phone.",
    ),
    (
        "Eine kurze Verzögerung ist normal, aber sie darf nicht wachsen.",
        "A short delay is normal, but it must not grow.",
    ),
    ("Wir messen die Verzögerung in jeder Minute.", "We measure the delay in every minute."),
    (
        "Danach prüfen wir die Qualität der Übersetzung.",
        "After that we check the quality of the translation.",
    ),
    (
        "Viele Menschen im Saal sprechen eine andere Sprache.",
        "Many people in the hall speak a different language.",
    ),
    (
        "Deshalb brauchen wir eine schnelle und gute Lösung.",
        "That is why we need a fast and good solution.",
    ),
    (
        "Die Technik muss auch bei langen Vorträgen stabil bleiben.",
        "The technology must stay stable even during long talks.",
    ),
    (
        "Am Ende des Tages zählt nur, was die Zuhörer verstehen.",
        "At the end of the day, only what the listeners understand counts.",
    ),
    ("Ich danke dem Team für die viele Arbeit.", "I thank the team for all the work."),
    ("Haben Sie Fragen zu diesem Thema?", "Do you have questions about this topic?"),
    ("Dann machen wir jetzt eine kurze Pause.", "Then we will take a short break now."),
    ("Die Ergebnisse waren besser als erwartet.", "The results were better than expected."),
    (
        "Im nächsten Jahr wollen wir weitere Sprachen anbieten.",
        "Next year we want to offer more languages.",
    ),
    (
        "Das Mikrofon steht hier vorne auf der Bühne.",
        "The microphone is here at the front of the stage.",
    ),
    ("Bitte sprechen Sie langsam und deutlich.", "Please speak slowly and clearly."),
    (
        "Jeder Satz wird einzeln übersetzt und dann gesprochen.",
        "Each sentence is translated separately and then spoken.",
    ),
    (
        "So bleibt der Abstand zum Sprecher klein.",
        "This keeps the distance to the speaker small.",
    ),
    ("Wir haben viel gelernt und noch mehr vor.", "We have learned a lot and plan even more."),
    ("Vielen Dank für Ihre Aufmerksamkeit.", "Thank you very much for your attention."),
    ("Gibt es noch eine letzte Frage?", "Is there one last question?"),
)
