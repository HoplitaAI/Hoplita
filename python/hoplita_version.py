
GENERATION = 1
BUILD = "20261229-0153"


def label():
    return f"Gen {GENERATION} · {BUILD}"


def long_label():
    return f"HOPLITA {label()}"


def info():
    return {"gen": GENERATION, "date": BUILD,
            "label": label(), "long": long_label()}
