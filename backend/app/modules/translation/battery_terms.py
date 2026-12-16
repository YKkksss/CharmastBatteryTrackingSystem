import re


SAFETY_TITLES = {
    "da": "Batterisikkerhed",
    "de": "Batteriesicherheit",
    "en": "Battery safety",
    "hr": "Sigurnost baterije",
    "hu": "Akkumulátorbiztonság",
    "nl": "Batterijveiligheid",
    "pt": "Segurança da bateria",
    "zh-CN": "电池安全",
}

CAPACITY_TERMS = {
    "bg": ("номиналната мощност", "номиналният капацитет"),
    "de": ("Nenn kapazität", "Nennkapazität"),
    "el": ("ονομαστική ικανότητα", "ονομαστική χωρητικότητα"),
    "et": ("nimivõimsus", "nimimahtuvus"),
    "hr": ("ocijenjeni kapacitet", "nazivni kapacitet"),
    "lv": ("nominālā jauda", "nominālā ietilpība"),
    "mt": ("kapaċità rata", "kapaċità nominali"),
    "sl": ("ocenjena zmogljivost", "nazivna kapaciteta"),
}


def normalize_terms(source: str, target: str, original: str, translated: str) -> str:
    if source == "et" and target == "en" and re.search(r"\bnimimahtuvus\b", original, re.I):
        if not re.search(r"\b(?:nimivõimsus|nimipinge|võimsus|pinge)\b", original, re.I):
            return re.sub(r"\b([Bb]attery) rating\b", r"\1 rated capacity", translated, count=1)
    if source not in {"en", "zh-CN"}:
        return translated
    if original.strip().casefold() == SAFETY_TITLES[source].casefold() and target in SAFETY_TITLES:
        return original.replace(original.strip(), SAFETY_TITLES[target], 1)
    if target not in CAPACITY_TERMS:
        return translated
    if not re.search(r"\brated capacity\b|额定容量", original, re.I):
        return translated
    if re.search(r"\b(?:power|wattage|output)\b|功率|输出", original, re.I):
        return translated
    incorrect, correct = CAPACITY_TERMS[target]
    pattern = re.compile(rf"\b{re.escape(incorrect)}\b", re.I)
    match = pattern.search(translated)
    if not match or pattern.search(translated, match.end()):
        return translated
    if target == "bg" and match.start() != 0:
        return translated
    if match[0][0].isupper():
        correct = correct[:1].upper() + correct[1:]
    return translated[:match.start()] + correct + translated[match.end():]
