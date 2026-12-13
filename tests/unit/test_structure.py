from reglens.ingest.structure import clean_line, count_articles, split_articles

EURLEX = """\
| 27.12.2022   | EN   | Official Journal of the European Union   | L 333/1   |
|--------------|------|------------------------------------------|-----------|

REGULATION (EU) 2022/2554

Having regard to the opinion of the European Central Bank [(1)](#ntr1-L_2022333EN.01000101-E0001),

| (1)   | In the digital age, ICT supports complex systems.   |
|-------|-----------------------------------------------------|

| (2)   | Financial entities depend on ICT.   |
|-------|-------------------------------------|

HAVE ADOPTED THIS REGULATION:

CHAPTER I

General provisions

Article 1

Subject matter

1. This Regulation lays down uniform requirements.

| (a)   | requirements applicable to financial entities;   |
|-------|--------------------------------------------------|

Section I

Key principles

Article 2

1. Without prejudice to paragraphs 3 and 4, this Regulation applies to the entities.

2. Article 5 of Regulation (EU) No 600/2014 shall apply.

Article 3

Entry into force

This Regulation shall enter into force on the twentieth day.

Done at Strasbourg, 14 December 2022.

For the European Parliament

[(1)](#ntc1-L_2022333EN.01000101-E0001) OJ C 343, 26.8.2021, p. 1.

ANNEX I

List of providers

Provider A.
"""

BCEAO = """\
<!-- image -->

## Le Gouverneur

- Vu le Traité de l'UMOA ;

## DECIDE

I.\\_\\_\\_ \\_

## TITRE PRELIMINAIRE : DISPOSITIONS GENERALES

## Article premier : Objet

La présente Instruction a pour objet de préciser les modalités.

## TITRE 11 : MODALITES DE MISE EN OEUVRE

## Chapitre premier : Exigences relatives aux clients

## Article 2 : Définitions

Aux fins de la présente Instruction, on entend par :

1. Banque : une personne morale ;
- a. dans le cas d'une société ;

## Article 31 : Entrée en vigueur

La présente Instruction entre en vigueur à sa date de signature.

Fait à Dakar, le
"""


def _by_label(segments):
    return {s.article: s for s in segments}


def test_clean_line_tables_and_notes():
    assert clean_line("|-------|------|") == ""
    assert clean_line("| (a)   | requirements;   |") == "(a) requirements;"
    assert clean_line("the Bank [(1)](#ntr1-x),") == "the Bank ,"
    assert clean_line("[(1)](#ntc1-x) OJ C 343") == ""
    assert clean_line("<!-- image -->") == ""
    assert clean_line("- a. dans le cas") == "a. dans le cas"
    assert clean_line("## Le Gouverneur") == "Le Gouverneur"


def test_eurlex_articles_titles_chapters():
    segs = _by_label(split_articles(EURLEX))
    assert count_articles(list(segs.values())) == 3
    a1 = segs["Art. 1"]
    assert a1.title == "Subject matter"
    assert a1.chapter == "CHAPTER I — General provisions"
    assert a1.paragraphs == (
        "1. This Regulation lays down uniform requirements.",
        "(a) requirements applicable to financial entities;",
    )


def test_section_title_does_not_leak_into_previous_article():
    segs = _by_label(split_articles(EURLEX))
    assert "Key principles" not in segs["Art. 1"].text
    assert "Section I" not in segs["Art. 1"].text


def test_article_without_title_and_inline_reference():
    a2 = _by_label(split_articles(EURLEX))["Art. 2"]
    assert a2.title is None
    # "Article 5 of Regulation ..." in the body is a reference, not a heading.
    assert "Article 5 of Regulation" in a2.text


def test_recitals_and_preamble():
    segs = _by_label(split_articles(EURLEX))
    assert segs["Recital 1"].text == "In the digital age, ICT supports complex systems."
    assert segs["Recital 2"].text == "Financial entities depend on ICT."
    assert "HAVE ADOPTED" not in segs["Recital 2"].text
    assert "Having regard" in segs["Preamble"].text


def test_signature_kept_footnotes_dropped_annex_split():
    segs = _by_label(split_articles(EURLEX))
    a3 = segs["Art. 3"]
    assert a3.paragraphs[-1] == "Done at Strasbourg, 14 December 2022."
    assert "For the European Parliament" not in a3.text
    assert "OJ C 343" not in a3.text
    annex = segs["Annex I"]
    assert annex.title == "List of providers"
    assert annex.text == "Provider A."


def test_bceao_inline_titles_and_divisions():
    segs = _by_label(split_articles(BCEAO))
    assert count_articles(list(segs.values())) == 3
    assert segs["Art. 1"].title == "Objet"
    assert segs["Art. 1"].chapter == "TITRE PRELIMINAIRE — DISPOSITIONS GENERALES"
    assert segs["Art. 2"].title == "Définitions"
    # Chapter overrides title in the current label; OCR "11" is read as "II".
    assert segs["Art. 2"].chapter == "CHAPITRE PREMIER — Exigences relatives aux clients"
    assert "a. dans le cas d'une société ;" in segs["Art. 2"].paragraphs
    assert "DECIDE" not in segs["Preamble"].text
    assert "_" not in segs["Preamble"].text


def test_bceao_ocr_roman_numeral():
    from reglens.ingest.structure import _division_label

    assert _division_label("TITRE", "11") == "TITRE II"
    assert _division_label("TITRE", "Ill") == "TITRE III"


# --- Internal documents: sections -------------------------------------------------
from reglens.ingest.structure import split_sections  # noqa: E402

POLICY_MD = """\
SYNTHETIC DOCUMENT - demo only.

# ICT Third-Party Risk Policy

## 1. Purpose

This policy sets the rules for ICT providers.

## 2. Exit plans

### 2.1 Critical providers

Every critical provider has a tested exit plan.

- Reviewed every year.

## Notes

First note.

## Notes

Second note.
"""


def test_split_sections_uses_headings_as_labels():
    segs = split_sections(POLICY_MD)
    assert [s.article for s in segs] == [
        "Introduction",
        "1. Purpose",
        "2.1 Critical providers",
        "Notes",
        "Notes (2)",
    ]
    assert segs[0].paragraphs == ("SYNTHETIC DOCUMENT - demo only.",)
    assert segs[1].chapter == "ICT Third-Party Risk Policy"
    assert segs[2].chapter == "2. Exit plans"
    assert segs[2].paragraphs == (
        "Every critical provider has a tested exit plan.",
        "Reviewed every year.",
    )


def test_split_sections_without_headings_is_one_segment():
    assert [s.article for s in split_sections("Just text.\n\nMore.")] == ["Introduction"]
