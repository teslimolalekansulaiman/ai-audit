"""GASTAT economic activity catalogue.

GASTAT (General Authority for Statistics, KSA) classifies economic activity
using ISIC Rev. 4. This module is the single source of truth for the catalogue;
the frontend loads it from GET /api/activities rather than keeping its own copy.

Division 92 (gambling and betting) is intentionally absent: the activity is
prohibited in the Kingdom, so it never appears on a Saudi registration.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Activity:
    """One ISIC Rev. 4 division, e.g. 46 - Wholesale trade."""

    code: str
    label: str
    section: str
    section_label: str


SECTIONS: dict[str, str] = {
    "A": "Agriculture, forestry and fishing",
    "B": "Mining and quarrying",
    "C": "Manufacturing",
    "D": "Electricity, gas, steam and air conditioning supply",
    "E": "Water supply; sewerage, waste management and remediation",
    "F": "Construction",
    "G": "Wholesale and retail trade; repair of motor vehicles and motorcycles",
    "H": "Transportation and storage",
    "I": "Accommodation and food service activities",
    "J": "Information and communication",
    "K": "Financial and insurance activities",
    "L": "Real estate activities",
    "M": "Professional, scientific and technical activities",
    "N": "Administrative and support service activities",
    "O": "Public administration and defence; compulsory social security",
    "P": "Education",
    "Q": "Human health and social work activities",
    "R": "Arts, entertainment and recreation",
    "S": "Other service activities",
    "T": "Activities of households as employers",
    "U": "Activities of extraterritorial organizations and bodies",
}

ACTIVITIES: tuple[Activity, ...] = (
    Activity(
        "01",
        "Crop and animal production, hunting and related service activities",
        "A",
        "Agriculture, forestry and fishing",
    ),
    Activity("02", "Forestry and logging", "A", "Agriculture, forestry and fishing"),
    Activity("03", "Fishing and aquaculture", "A", "Agriculture, forestry and fishing"),
    Activity("05", "Mining of coal and lignite", "B", "Mining and quarrying"),
    Activity("06", "Extraction of crude petroleum and natural gas", "B", "Mining and quarrying"),
    Activity("07", "Mining of metal ores", "B", "Mining and quarrying"),
    Activity("08", "Other mining and quarrying", "B", "Mining and quarrying"),
    Activity("09", "Mining support service activities", "B", "Mining and quarrying"),
    Activity("10", "Manufacture of food products", "C", "Manufacturing"),
    Activity("11", "Manufacture of beverages", "C", "Manufacturing"),
    Activity("12", "Manufacture of tobacco products", "C", "Manufacturing"),
    Activity("13", "Manufacture of textiles", "C", "Manufacturing"),
    Activity("14", "Manufacture of wearing apparel", "C", "Manufacturing"),
    Activity("15", "Manufacture of leather and related products", "C", "Manufacturing"),
    Activity("16", "Manufacture of wood and products of wood and cork", "C", "Manufacturing"),
    Activity("17", "Manufacture of paper and paper products", "C", "Manufacturing"),
    Activity("18", "Printing and reproduction of recorded media", "C", "Manufacturing"),
    Activity("19", "Manufacture of coke and refined petroleum products", "C", "Manufacturing"),
    Activity("20", "Manufacture of chemicals and chemical products", "C", "Manufacturing"),
    Activity("21", "Manufacture of basic pharmaceutical products and preparations", "C", "Manufacturing"),
    Activity("22", "Manufacture of rubber and plastics products", "C", "Manufacturing"),
    Activity("23", "Manufacture of other non-metallic mineral products", "C", "Manufacturing"),
    Activity("24", "Manufacture of basic metals", "C", "Manufacturing"),
    Activity(
        "25", "Manufacture of fabricated metal products, except machinery and equipment", "C", "Manufacturing"
    ),
    Activity("26", "Manufacture of computer, electronic and optical products", "C", "Manufacturing"),
    Activity("27", "Manufacture of electrical equipment", "C", "Manufacturing"),
    Activity("28", "Manufacture of machinery and equipment n.e.c.", "C", "Manufacturing"),
    Activity("29", "Manufacture of motor vehicles, trailers and semi-trailers", "C", "Manufacturing"),
    Activity("30", "Manufacture of other transport equipment", "C", "Manufacturing"),
    Activity("31", "Manufacture of furniture", "C", "Manufacturing"),
    Activity("32", "Other manufacturing", "C", "Manufacturing"),
    Activity("33", "Repair and installation of machinery and equipment", "C", "Manufacturing"),
    Activity(
        "35",
        "Electricity, gas, steam and air conditioning supply",
        "D",
        "Electricity, gas, steam and air conditioning supply",
    ),
    Activity(
        "36",
        "Water collection, treatment and supply",
        "E",
        "Water supply; sewerage, waste management and remediation",
    ),
    Activity("37", "Sewerage", "E", "Water supply; sewerage, waste management and remediation"),
    Activity(
        "38",
        "Waste collection, treatment and disposal activities; materials recovery",
        "E",
        "Water supply; sewerage, waste management and remediation",
    ),
    Activity(
        "39",
        "Remediation activities and other waste management services",
        "E",
        "Water supply; sewerage, waste management and remediation",
    ),
    Activity("41", "Construction of buildings", "F", "Construction"),
    Activity("42", "Civil engineering", "F", "Construction"),
    Activity("43", "Specialized construction activities", "F", "Construction"),
    Activity(
        "45",
        "Wholesale and retail trade and repair of motor vehicles and motorcycles",
        "G",
        "Wholesale and retail trade; repair of motor vehicles and motorcycles",
    ),
    Activity(
        "46",
        "Wholesale trade, except of motor vehicles and motorcycles",
        "G",
        "Wholesale and retail trade; repair of motor vehicles and motorcycles",
    ),
    Activity(
        "47",
        "Retail trade, except of motor vehicles and motorcycles",
        "G",
        "Wholesale and retail trade; repair of motor vehicles and motorcycles",
    ),
    Activity("49", "Land transport and transport via pipelines", "H", "Transportation and storage"),
    Activity("50", "Water transport", "H", "Transportation and storage"),
    Activity("51", "Air transport", "H", "Transportation and storage"),
    Activity(
        "52", "Warehousing and support activities for transportation", "H", "Transportation and storage"
    ),
    Activity("53", "Postal and courier activities", "H", "Transportation and storage"),
    Activity("55", "Accommodation", "I", "Accommodation and food service activities"),
    Activity("56", "Food and beverage service activities", "I", "Accommodation and food service activities"),
    Activity("58", "Publishing activities", "J", "Information and communication"),
    Activity(
        "59",
        "Motion picture, video, television programme production and sound recording",
        "J",
        "Information and communication",
    ),
    Activity("60", "Programming and broadcasting activities", "J", "Information and communication"),
    Activity("61", "Telecommunications", "J", "Information and communication"),
    Activity(
        "62", "Computer programming, consultancy and related activities", "J", "Information and communication"
    ),
    Activity("63", "Information service activities", "J", "Information and communication"),
    Activity(
        "64",
        "Financial service activities, except insurance and pension funding",
        "K",
        "Financial and insurance activities",
    ),
    Activity(
        "65",
        "Insurance, reinsurance and pension funding, except compulsory social security",
        "K",
        "Financial and insurance activities",
    ),
    Activity(
        "66",
        "Activities auxiliary to financial service and insurance activities",
        "K",
        "Financial and insurance activities",
    ),
    Activity("68", "Real estate activities", "L", "Real estate activities"),
    Activity(
        "69", "Legal and accounting activities", "M", "Professional, scientific and technical activities"
    ),
    Activity(
        "70",
        "Activities of head offices; management consultancy activities",
        "M",
        "Professional, scientific and technical activities",
    ),
    Activity(
        "71",
        "Architectural and engineering activities; technical testing and analysis",
        "M",
        "Professional, scientific and technical activities",
    ),
    Activity(
        "72", "Scientific research and development", "M", "Professional, scientific and technical activities"
    ),
    Activity(
        "73", "Advertising and market research", "M", "Professional, scientific and technical activities"
    ),
    Activity(
        "74",
        "Other professional, scientific and technical activities",
        "M",
        "Professional, scientific and technical activities",
    ),
    Activity("75", "Veterinary activities", "M", "Professional, scientific and technical activities"),
    Activity("77", "Rental and leasing activities", "N", "Administrative and support service activities"),
    Activity("78", "Employment activities", "N", "Administrative and support service activities"),
    Activity(
        "79",
        "Travel agency, tour operator and reservation service activities",
        "N",
        "Administrative and support service activities",
    ),
    Activity(
        "80", "Security and investigation activities", "N", "Administrative and support service activities"
    ),
    Activity(
        "81",
        "Services to buildings and landscape activities",
        "N",
        "Administrative and support service activities",
    ),
    Activity(
        "82",
        "Office administrative, office support and other business support activities",
        "N",
        "Administrative and support service activities",
    ),
    Activity(
        "84",
        "Public administration and defence; compulsory social security",
        "O",
        "Public administration and defence; compulsory social security",
    ),
    Activity("85", "Education", "P", "Education"),
    Activity("86", "Human health activities", "Q", "Human health and social work activities"),
    Activity("87", "Residential care activities", "Q", "Human health and social work activities"),
    Activity(
        "88", "Social work activities without accommodation", "Q", "Human health and social work activities"
    ),
    Activity("90", "Creative, arts and entertainment activities", "R", "Arts, entertainment and recreation"),
    Activity(
        "91",
        "Libraries, archives, museums and other cultural activities",
        "R",
        "Arts, entertainment and recreation",
    ),
    Activity(
        "93",
        "Sports activities and amusement and recreation activities",
        "R",
        "Arts, entertainment and recreation",
    ),
    Activity("94", "Activities of membership organizations", "S", "Other service activities"),
    Activity("95", "Repair of computers and personal and household goods", "S", "Other service activities"),
    Activity("96", "Other personal service activities", "S", "Other service activities"),
    Activity(
        "97",
        "Activities of households as employers of domestic personnel",
        "T",
        "Activities of households as employers",
    ),
    Activity(
        "98",
        "Undifferentiated goods- and services-producing activities of households for own use",
        "T",
        "Activities of households as employers",
    ),
    Activity(
        "99",
        "Activities of extraterritorial organizations and bodies",
        "U",
        "Activities of extraterritorial organizations and bodies",
    ),
)

ACTIVITIES_BY_CODE: dict[str, Activity] = {a.code: a for a in ACTIVITIES}


def is_valid_code(code: str) -> bool:
    """True when the code is a division in the GASTAT catalogue."""
    return code in ACTIVITIES_BY_CODE


def unknown_codes(codes: list[str]) -> list[str]:
    """Returns the subset of codes that are not in the catalogue."""
    return [code for code in codes if code not in ACTIVITIES_BY_CODE]


def activity_label(code: str) -> str:
    """Renders an activity as ``46 - Wholesale trade...``, falling back to the code."""
    activity = ACTIVITIES_BY_CODE.get(code)
    return f"{activity.code} - {activity.label}" if activity else code
