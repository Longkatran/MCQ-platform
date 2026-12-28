from mcqapp.ui.practice import split_explanation


def test_splits_book_explanation_per_option():
    exp = ("A. Quantitative risk analysis derives the probability.\nB. Arisk scenario analysis includes several methods.\n"
           "C. A qualitative analysis uses low, medium and high. :\nD. Probabilistic risk assessments are applied to complex technology\n"
           "(e.g., nuclear plants, airplanes). They rely on a method.")
    intro, parts = split_explanation(exp, ["A", "B", "C", "D"])
    assert intro == ""
    assert parts["A"].startswith("Quantitative")
    assert parts["C"].endswith("high.")
    assert parts["D"].endswith("They rely on a method.") and "nuclear plants" in parts["D"]


def test_plain_explanation_is_left_alone():
    assert split_explanation("Because controls must be risk-based.", ["A", "B"]) == ("", {})
    assert split_explanation("", ["A"]) == ("", {})


def test_stray_dots_from_scans_are_tidied():
    _, parts = split_explanation("A. Belongs to the BU, not the board. .\nB. Right because x.", ["A", "B"])
    assert parts["A"] == "Belongs to the BU, not the board."
