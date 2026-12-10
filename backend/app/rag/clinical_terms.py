from __future__ import annotations

import re

# Retrieval-side ONLY query expansion mapping everyday layperson words
# to clinical/insurance terms commonly used inside Indian health policy PDFs.
LAYPERSON_TO_CLINICAL_SYNONYMS: dict[str, list[str]] = {
    "kidney stone": ["calculus", "renal", "nephrolithiasis", "lithotripsy", "urology"],
    "kidney stones": ["calculus", "renal", "nephrolithiasis", "lithotripsy", "urology"],
    "gallstone": ["calculus", "cholecystectomy", "biliary", "gallbladder"],
    "gallstones": ["calculus", "cholecystectomy", "biliary", "gallbladder"],
    "gallbladder": ["cholecystectomy", "calculus", "biliary"],
    "prostate": ["benign prostatic hypertrophy", "BPH", "TURP"],
    "enlarged prostate": ["benign prostatic hypertrophy", "BPH", "TURP"],
    "piles": ["haemorrhoids", "hemorrhoids", "fissure", "fistula"],
    "fissure": ["fistula", "haemorrhoids", "anorectal"],
    "eye": ["cataract", "intraocular", "ophthalmic", "retina"],
    "vision": ["cataract", "ophthalmic", "lasik", "refractive"],
    "cataract": ["cataract", "intraocular", "lens", "specified disease"],
    "mri": ["investigation", "evaluation", "diagnostic", "radiology"],
    "ct scan": ["investigation", "evaluation", "diagnostic", "radiology"],
    "blood test": ["investigation", "evaluation", "diagnostic", "pathology"],
    "tests": ["investigation", "evaluation", "diagnostic"],
    "checkup": ["health check", "preventive", "investigation", "evaluation"],
    "check up": ["health check", "preventive", "investigation", "evaluation"],
    "heart": ["cardiac", "angioplasty", "stent", "bypass", "CABG", "ICCU", "inpatient care", "surgical appliances"],
    "stent": ["angioplasty", "cardiac", "coronary", "surgical appliances", "ICCU", "inpatient care", "day care"],
    "surgery": ["surgeon", "operation theatre", "surgical appliances", "inpatient care", "day care"],
    "operation": ["surgeon", "operation theatre", "surgical appliances", "inpatient care", "day care"],
    "implant": ["surgical appliances", "inpatient care", "surgeon"],
    "knee": ["osteoarthritis", "joint replacement", "arthroplasty", "orthopaedic"],
    "joint": ["osteoarthritis", "joint replacement", "arthroplasty"],
    "uterus": ["hysterectomy", "gynaecological", "fibroid"],
    "pregnancy": ["maternity", "obstetric", "caesarean", "delivery"],
    "delivery": ["maternity", "obstetric", "newborn"],
    "same day": ["day care", "daycare", "24 hours"],
    "overnight": ["inpatient", "hospitalization", "24 hours"],
    "outpatient": ["OPD", "outpatient", "consultation", "pharmacy"],
    "doctor visit": ["OPD", "outpatient", "consultation"],
    "room": ["room rent", "proportionate deduction", "ICU", "single private"],
    "private room": ["room rent", "proportionate deduction", "category"],
    "robot": ["robotic surgery", "modern treatment", "sub-limit"],
    "robotic": ["robotic surgery", "modern treatment", "50%"],
    "cancer": ["chemotherapy", "immunotherapy", "radiotherapy", "modern treatment"],
    "old disease": ["pre-existing disease", "PED", "waiting period"],
    "existing disease": ["pre-existing disease", "PED", "Excl01"],
    "diabetes": ["pre-existing disease", "PED", "endocrine"],
    "bp": ["hypertension", "pre-existing disease", "PED"],
    "blood pressure": ["hypertension", "pre-existing disease", "PED"],
    "gloves": ["consumables", "non-medical expenses", "Annexure"],
    "syringes": ["consumables", "non-medical expenses", "Annexure"],
    "supplies": ["consumables", "non-medical expenses"],
    "ayurveda": ["AYUSH", "homeopathy", "unani", "siddha"],
    "homeopathy": ["AYUSH", "alternative treatment"],
    "ambulance": ["emergency ground ambulance", "road ambulance"],
    "mental": ["mental illness", "psychiatric", "Mental Healthcare Act"],
    "depression": ["mental illness", "psychiatric"],
    "weight": ["obesity", "bariatric", "weight control", "Excl06"],
}


def expand_layperson_query(query: str) -> tuple[str, list[str]]:
    """Return an expanded search query and matched clinical keywords for retrieval only."""
    q_lower = query.lower()
    added_terms: list[str] = []
    seen: set[str] = set()

    for phrase, synonyms in LAYPERSON_TO_CLINICAL_SYNONYMS.items():
        if re.search(rf"\b{re.escape(phrase)}\b", q_lower):
            for syn in synonyms:
                key = syn.lower()
                if key not in seen and key not in q_lower:
                    seen.add(key)
                    added_terms.append(syn)

    if not added_terms:
        return query, []
    expanded = f"{query} ({' '.join(added_terms[:10])})"
    return expanded, added_terms[:10]
