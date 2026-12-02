"""Write engine/not-slips.txt: the English words that the engine's typing-slip correction must leave alone.

The engine reads a small vocabulary (arrival words such as "front entrance", kinds of place such as "hotel", and "left",
"right", "lane", "light", "curb"...) and the names of big places. A word that is one slip away from one of them
("frnt", "znoe", "cubr", "Lxor") is read as that word, unless it is a real word itself: "the hostel" is not the hotel,
"the stoop" is not a stop, "pairs" is not Paris. This tool lists those real words.

Source of the words: <data root>/data/wordlists/word-list-4.1.0/words.txt, the file of the npm package word-list 4.1.0
(MIT; "npm pack word-list@4.1.0"). The word list itself is not part of this repository. Run after tools/build_places.py:
    ECE191_DATA_ROOT=... python sim/tools/build_not_slips.py
"""
import difflib, os, sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM))
from engine import places                                                        # noqa: E402
from engine.runtime_paths import ROOT                                            # noqa: E402

WORDS = ROOT / "data/wordlists/word-list-4.1.0/words.txt"


def main():
    words = [w for w in WORDS.read_text(encoding="utf-8").split() if w.isalpha() and len(w) >= 4]
    places.NOT_SLIPS = frozenset()                       # judge every word from scratch
    places._vocabulary.cache_clear()
    vocabulary, _ = places._vocabulary()
    by_letter = {}
    for v in vocabulary:
        by_letter.setdefault(v[0], []).append(v)
    names = places.index()["by_core"]
    near_word, near_name = set(), set()
    for w in words:
        if w not in vocabulary and any(places.close(w, v) for v in by_letter.get(w[0], ())):
            near_word.add(w)
        if w not in names and places.slip_of_name(w):
            near_name.add(w)
    out = sorted(near_word | near_name)
    (SIM / "engine/not-slips.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(words)} words read; {len(near_word)} beside a word the engine reads, {len(near_name)} beside a place name; "
          f"{len(out)} written")


if __name__ == "__main__":
    main()
