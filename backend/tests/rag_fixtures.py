"""A small regulation, built in memory.

The real instruments are 16 and 160 pages of Arabic and take seconds to parse;
these tests are about what happens *after* extraction, so they start from an
already-extracted document. The two real files are exercised separately, in
:mod:`tests.test_rag_documents`, where the extraction itself is the subject.
"""

from __future__ import annotations

from app.rag.parsing.pdf import Extraction, Line, Page


def page(number: int, lines: list[str]) -> Page:
    return Page(
        number=number,
        lines=tuple(
            Line(
                text=text,
                page_number=number,
                top=float(index * 12),
                bottom=float(index * 12 + 10),
                x0=0.0,
                x1=400.0,
                size=10.0,
                direction="rtl",
            )
            for index, text in enumerate(lines)
        ),
        width=600.0,
        height=800.0,
    )


def extraction(pages: list[list[str]]) -> Extraction:
    result = Extraction()
    result.pages = [page(number, lines) for number, lines in enumerate(pages, start=1)]
    return result


#: A three-article Arabic instrument with the shapes that matter: a chapter, an
#: article short enough to stay whole, one long enough to be split, numbered
#: paragraphs, a lettered subparagraph and a cross-reference.
ARABIC_REGULATION = [
    [
        "لائحة تجريبية",
        "الفصل الأول: أحكام تمهيدية",
        "المادة الأولى: التعريفات",
        "يقصد بالألفاظ الآتية المعاني المبينة أمامها ما لم يقتض السياق خلاف ذلك.",
        "المادة الثانية: التسجيل الإلزامي",
        "1. على كل شخص تجاوزت توريداته حد التسجيل الإلزامي أن يتقدم بطلب التسجيل خلال ثلاثين (30) يوماً.",
        "2. تحدد الهيئة النموذج المعد لذلك وفقاً لأحكام المادة الأولى من هذه اللائحة.",
    ],
    [
        "الفصل الثاني: الفواتير",
        "المادة الثالثة: الفواتير الضريبية",
        "1. على كل شخص خاضع للضريبة أن يصدر فاتورة ضريبية عن كل توريد خاضع للضريبة يقوم به، "
        + "وتتضمن الفاتورة الضريبية التفاصيل المنصوص عليها في هذه المادة على الأقل، "
        + ("ويجب الاحتفاظ بنسخة منها ضمن السجلات المحاسبية للشخص الخاضع للضريبة. " * 12),
        "2. يجب أن تحتوي الفاتورة الضريبية على البيانات الآتية:",
        "أ) تاريخ إصدار الفاتورة ورقمها التسلسلي.",
        "ب) اسم وعنوان كل من المورد والعميل ورقم التعريف الضريبي للمورد.",
        "3. يجوز إصدار فاتورة ضريبية مبسطة عن التوريدات التي تقل قيمتها عن ألف (1000) ريال، "
        + ("وذلك وفقاً للشروط والضوابط التي تحددها الهيئة في هذا الشأن. " * 14),
    ],
]

#: The same instrument after an amendment: Article 3 gains a fourth paragraph.
ARABIC_REGULATION_AMENDED = [
    ARABIC_REGULATION[0],
    ARABIC_REGULATION[1] + ["4. تسري أحكام هذه المادة على الفواتير الإلكترونية."],
]
