"""Demo regulatory corpus.

**This is not the law.** These passages are written for the demonstration so the
retrieval pipeline has something to retrieve. They are deliberately generic and
carry no real article numbers, because inventing a citation is worse than having
none - an auditor could rely on it.

Before any real use, replace this with the ingested KSA VAT Law, its Implementing
Regulations and the relevant ZATCA guidance, and the corpus name below with the
real source and version.
"""

CORPUS_NAME = "Demo corpus - illustrative only, not the law"

#: Stated rather than left blank, because a citation without a version cannot
#: be checked - the law is amended, and a passage retrieved today may not be
#: the passage the reader finds. This corpus has no legal version, and saying
#: so is the honest value: it is a demonstration, and it says that too.
CORPUS_VERSION = "demo (no legal version)"

#: Which text was retrieved. Both the Arabic and English texts of the real law
#: are authoritative and can be read differently, so the language is part of
#: the citation rather than an incidental property of the file.
CORPUS_LANGUAGE = "en"

DEMO_PASSAGES: tuple[dict[str, str], ...] = (
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Zero-rating of exports",
        "tags": "zero rated export evidence taxable supplies",
        "text": "A supply of goods dispatched outside the territory may qualify for zero-rating where "
        "the supplier holds evidence that the goods left the territory within the prescribed "
        "period. Without that evidence the supply is treated as taxable at the standard rate.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Exempt supplies",
        "tags": "exempt financial services taxable supplies",
        "text": "Certain supplies are exempt, and input tax attributable to them is not recoverable. "
        "A supply carrying no VAT is not exempt merely because no VAT was charged; the "
        "exemption must follow from the nature of the supply.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Deduction of input tax",
        "tags": "input tax deduction non-deductible blocked expenses entertainment",
        "text": "Input tax is deductible where the purchase is used for making taxable supplies and is "
        "supported by a valid tax invoice. Input tax on entertainment, hospitality and similar "
        "expenditure is generally not deductible.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Reverse charge and imports",
        "tags": "reverse charge import customs input tax",
        "text": "Where a taxable person receives a supply from outside the territory, the recipient "
        "accounts for the tax. Import VAT settled at customs is claimed as input tax subject "
        "to the ordinary deduction conditions. Neither appears as VAT charged on a supplier "
        "invoice line.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Time of supply",
        "tags": "tax point time of supply period allocation timing",
        "text": "The tax point is generally the earliest of the date of supply, the date of the tax "
        "invoice, or the date of payment. An invoice date alone does not establish the period "
        "in which a supply must be reported.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Correction of errors",
        "tags": "correction amended return adjustment prior period",
        "text": "An error below the prescribed threshold may be corrected in the next return. An error "
        "above it generally requires an amended return for the period concerned.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Tax invoices and records",
        "tags": "tax invoice record keeping duplicate claim credit note",
        "text": "A taxable person must issue a tax invoice for each taxable supply and retain records "
        "sufficient to verify the returns filed. A credit note is required to adjust a supply "
        "previously invoiced.",
    },
    {
        "document": "Illustrative VAT principles (demo)",
        "article": "Output tax on taxable supplies",
        "tags": "output vat standard rate taxable supplies tax rate",
        "text": "Output tax is due on the value of taxable supplies at the applicable rate. The value "
        "is the consideration excluding the tax itself.",
    },
)
