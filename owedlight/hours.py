"""Hours as squares: yellow for light, black for a power cut."""

from datetime import date

from . import words

BOX = {"L": "lit", "D": "cut", "U": "asked", "?": "blind", " ": "later"}


def fit(hours, width=24):
    """Clock-change days have 23 or 25 hours. The picture is always 24 wide."""
    return (hours + " " * width)[:width]


def runs(hours):
    out = []
    for c in hours:
        if out and out[-1][1] == c:
            out[-1][0] += 1
        else:
            out.append([1, c])
    return out


def boxes(hours):
    return "".join(f'<i class="{BOX[c]}"></i>' for c in hours)


def field(total, dark, cols):
    """`total` squares in rows of `cols`, with the last `dark` of them dark."""
    rows = -(-total // cols)
    parts = {"lit": "", "cut": ""}
    for n in range(total):
        parts["cut" if n >= total - dark else "lit"] += f"M{n % cols * 10} {n // cols * 10}h8v8h-8z"
    return (f'<svg class="field" viewBox="0 0 {cols * 10 - 2} {rows * 10 - 2}" aria-hidden="true">'
            f'<path class="lit" d="{parts["lit"]}"/><path class="cut" d="{parts["cut"]}"/></svg>')


def short_day(iso, lang="en"):
    d = date.fromisoformat(iso)
    return f"{d.day} {words.MONTHS[lang].split()[d.month - 1]}"
