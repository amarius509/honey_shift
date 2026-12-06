"""HoneyAI - capcane adaptive după trenduri (rulează local; AI = Ollama, fallback Faker).

Regula de aur: modelul AI scrie doar ȘABLOANE cu locuri goale ({NAME}, {PASSWORD}, ...).
Valorile false le pune codul nostru (fakedata.py), iar validator.py respinge orice conținut
cu date reale sau cu cod executabil. Deci un model „nebun” nu poate introduce date reale.
"""
