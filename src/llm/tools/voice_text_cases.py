"""Expected results of tts_text.normalize_speech (run directly, or through voice_test.py)."""
CASES = [
    ("(sighs) Fine... whatever, Trip.", "Ugh... Fine... whatever, Trip."),
    ("*laughs* Oh my GOD, that's -- that's *really* funny!", "Ha ha ha! Oh my god, that's, that's really funny!"),
    ("I just--", "I just-"),
    ("What?--", "What?-"),
    ("No (I mean, honestly) it's OK.", "No, I mean, honestly, it's OK."),
    ("[coldly] Get OUT.", "Get out."),
    ("You (turning to Trip) never listen!!! EVER?!", "You... never listen! Ever?!"),
    ("“Well—I don’t know…” \U0001f600", "Well, I don't know..."),
    ("Trip: (clears throat) So... how about that TV -- you like it?", "Ahem, So... how about that TV, you like it?"),
    ("...", ""), ("(beat)", ""), ("*rolls her eyes* Wonderful.", "Wonderful."),
    ("Nooooooo, w-w-w-what?", "Nooo, w-what?"),
    ("I hate it (sobbing). I do.", "I hate it... I do."),
    ("(laughs nervously) It's nothing.", "Ha ha ha! It's nothing."),
    ("We're (as you know) married.", "We're, as you know, married."),
    ("<sigh> Okay", "Ugh... Okay."),
]


def check():
    from facadellm.tts_text import normalize_speech
    bad = [(a, b, normalize_speech(a)) for a, b in CASES if normalize_speech(a) != b]
    for a, b, c in bad:
        print("  text: %r\n    want %r\n    got  %r" % (a, b, c))
    return len(CASES) - len(bad), len(CASES)


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    print("text cases: %d/%d" % check())
