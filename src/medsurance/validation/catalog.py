"""Reviewed drug names, lab units and categories.

Each entry was compared with the codes and descriptions in the supplied files. A
code, unit or category that is not here is never guessed.
"""

# Two clinical codes in the research question.
DIABETES_CODE = "44054006"  # SNOMED: type 2 diabetes
HBA1C_CODE = "4548-4"  # LOINC: HbA1c, average blood sugar over about three months

# Two LOINC codes with values that do not fit their unit in the source.
GLOBULIN_CODE = "10834-0"
TOTAL_PROTEIN_CODE = "2885-2"

# SNOMED: an electrocardiogram, a test of the heart. Its report is free text, so it is
# always rejected. It is reviewed as a record that is not HbA1c.
ECG_CODE = "29303009"

# The ingredients of each RxNorm code. All codes were compared with RxNorm, the public
# drug list of the US National Library of Medicine, on 28 December 2026.
# The salt is left out, unless the salt is the drug, as in sodium chloride.
DRUG_NAMES = {
    "313782": "acetaminophen",
    "313820": "acetaminophen",
    "1043400": "acetaminophen / dextromethorphan / doxylamine",
    "856980": "acetaminophen / hydrocodone",
    "856987": "acetaminophen / hydrocodone",
    "857005": "acetaminophen / hydrocodone",
    "1049221": "acetaminophen / oxycodone",
    "1049635": "acetaminophen / oxycodone",
    "2123111": "albuterol",
    "904419": "alendronic acid",
    "1723208": "alfentanil",
    "197319": "allopurinol",
    "1804799": "alteplase",
    "834357": "amiodarone",
    "197361": "amlodipine",
    "308136": "amlodipine",
    "308182": "amoxicillin",
    "308192": "amoxicillin",
    "562251": "amoxicillin / clavulanate",
    "789980": "ampicillin",
    "243670": "aspirin",
    "197378": "astemizole",
    "608139": "atomoxetine",
    "259255": "atorvastatin",
    "1190795": "atropine",
    "1362805": "calcium carbonate / cholecalciferol / vitamin k",
    "1373463": "canagliflozin",
    "833036": "acetaminophen / hydrocodone",  # The source text says captopril.
    "308971": "carbamazepine",
    "200033": "carvedilol",
    "309043": "cefaclor",
    "309045": "cefaclor",
    "309097": "cefuroxime",
    "1014676": "cetirizine",
    "1014678": "cetirizine",
    "477045": "chlorpheniramine",
    "1363309": "chlorpheniramine",
    "1665227": "ciprofloxacin",
    "1736854": "cisplatin",
    "204892": "clonazepam",
    "309362": "clopidogrel",
    "197541": "colchicine",
    "1734919": "cyclophosphamide",
    "241834": "cyclosporine",
    "562366": "desflurane",
    "197591": "diazepam",
    "309845": "diazepam",
    "197604": "digoxin",
    "1049630": "diphenhydramine",
    "1860480": "docetaxel",
    "997223": "donepezil",
    "1100184": "donepezil",
    "1599803": "donepezil / memantine",
    "205532": "dornase alfa",
    "1790099": "doxorubicin",
    "1650142": "doxycycline",
    "1652673": "doxycycline",
    "596926": "duloxetine",
    "1660014": "epinephrine",
    "1870230": "epinephrine",
    "1732186": "epirubicin",
    "205923": "epoetin alfa",
    "1534809": "ethinyl estradiol / norelgestromin",
    "389221": "etonogestrel",
    "1734340": "etoposide",
    "310261": "exemestane",
    "1735006": "fentanyl",
    "310325": "ferrous sulfate",
    "997488": "fexofenadine",
    "997501": "fexofenadine",
    "310385": "fluoxetine",
    "895994": "fluticasone",
    "896209": "fluticasone / salmeterol",
    "727762": "fulvestrant",
    "313988": "furosemide",
    "1719286": "furosemide",
    "310436": "galantamine",
    "1659263": "heparin",
    "2119714": "hyaluronidase / trastuzumab",
    "310798": "hydrochlorothiazide",
    "106258": "hydrocortisone",
    "198405": "ibuprofen",
    "310965": "ibuprofen",
    "106892": "insulin human isophane / regular insulin human",
    "865098": "insulin lispro",
    "542347": "isoflurane",
    "200064": "letrozole",
    "1803932": "leucovorin",
    "752899": "leuprolide",
    "1366343": "levonorgestrel",
    "966222": "levothyroxine",
    "897122": "liraglutide",
    "314076": "lisinopril",
    "314077": "lisinopril",
    "311372": "loratadine",
    "665078": "loratadine",
    "979492": "losartan",
    "1000126": "medroxyprogesterone",
    "996740": "memantine",
    "861467": "meperidine",
    "235389": "mestranol / norethynodrel",
    "860975": "metformin",
    "105585": "methotrexate",
    "1091392": "methylphenidate",
    "311700": "midazolam",
    "833135": "milnacipran",
    "1732136": "morphine",
    "198014": "naproxen",
    "849574": "naproxen",
    "1940648": "neratinib",
    "198031": "nicotine",
    "311989": "nitrofurantoin",
    "311995": "nitrofurantoin",
    "705129": "nitroglycerin",
    "1740467": "ondansetron",
    "1736776": "oxaliplatin",
    "1860154": "oxycodone",
    "583214": "paclitaxel",
    "1601380": "palbociclib",
    "198767": "pancreatin",
    "105078": "penicillin g",
    "834061": "penicillin v",
    "834102": "penicillin v",
    "1094107": "phenazopyridine",
    "1659149": "piperacillin / tazobactam",
    "312615": "prednisone",
    "312617": "prednisone",
    "483438": "pregabalin",
    "1808217": "propofol",
    "1729584": "remifentanil",
    "1873983": "ribociclib",
    "1234995": "rocuronium",
    "1656354": "sacubitril / valsartan",
    "312938": "sertraline",
    "312961": "simvastatin",
    "314231": "simvastatin",
    "313002": "sodium chloride",
    "1809104": "sufentanil",
    "313185": "tacrine",
    "198240": "tamoxifen",
    "141918": "terfenadine",
    "897718": "verapamil",
    "2001499": "vitamin b 12",
    "855332": "warfarin",
    "1114085": "zoledronic acid",
    # The source has only a brand name for these codes.
    "748962": "norethindrone",
    "831533": "norethindrone",
    "1359133": "ethinyl estradiol / ferrous fumarate / norethindrone",
    "757594": "norethindrone",
    "1856546": "levonorgestrel",
    "748879": "ethinyl estradiol / levonorgestrel",
    "1605257": "levonorgestrel",
    "807283": "levonorgestrel",
    "978950": "dienogest / estradiol",
    "749882": "mestranol / norethindrone",
    "1367439": "ethinyl estradiol / etonogestrel",
    "749785": "ethinyl estradiol / norgestimate",
    "749762": "ethinyl estradiol / levonorgestrel",
    "751905": "ethinyl estradiol / norgestimate",
    "1946840": "abemaciclib",
    "748856": "drospirenone / ethinyl estradiol",
}

# The exact texts, in lower case, that name a drug without its ingredients or without
# a listed code. A text that only contains one of these is not a match.
DRUG_TEXTS = {
    "captopril 25 mg oral tablet": "captopril",
    "metformin": "metformin",
    "metformin hydrochloride": "metformin",
    "24 hr metformin hydrochloride 500 mg extended release oral tablet": "metformin",
    "camila 28 day pack": "norethindrone",
    "errin 28 day pack": "norethindrone",
    "estrostep fe 28 day pack": "ethinyl estradiol / ferrous fumarate / norethindrone",
    "jolivette 28 day pack": "norethindrone",
    "kyleena 19.5 mg intrauterine system": "levonorgestrel",
    "levora 0.15/30 28 day pack": "ethinyl estradiol / levonorgestrel",
    "liletta 52 mg intrauterine system": "levonorgestrel",
    "mirena 52 mg intrauterine system": "levonorgestrel",
    "natazia 28 day pack": "dienogest / estradiol",
    "norinyl 1+50 28 day pack": "mestranol / norethindrone",
    "nuvaring 0.12/0.015 mg per 24hr 21 day vaginal ring": (
        "ethinyl estradiol / etonogestrel"
    ),
    "ortho tri-cyclen 28 day pack": "ethinyl estradiol / norgestimate",
    "seasonique 91 day pack": "ethinyl estradiol / levonorgestrel",
    "trinessa 28 day pack": "ethinyl estradiol / norgestimate",
    "verzenio 100 mg oral tablet": "abemaciclib",
    "yaz 28 day pack": "drospirenone / ethinyl estradiol",
}

# One canonical unit for each numeric test.
# 33914-3: mL/min is not adjusted for body surface area, and the source has no value
# to adjust it with. Rows in mL/min are therefore not converted.
# 10834-0: 1 g/dL is 10 g/L, but the g/L values are already in the g/dL range. The
# label cannot be verified, so rows in g/L are not converted.
# 1742-6, 1920-8, 6768-6: U is a fixed enzyme amount. [iU] is an arbitrary unit in
# UCUM, the standard list of units, so it has no conversion to U.
LAB_UNITS = {
    "10230-1": "%",  # Left ventricular Ejection fraction
    "10834-0": "g/dL",  # Globulin [Mass/volume] in Serum by calculation
    "14959-1": "mg/g",  # Microalbumin Creatinine Ratio
    "1742-6": "U/L",  # Alanine aminotransferase [Enzymatic activity/volume] in Serum
    "1751-7": "g/dL",  # Albumin [Mass/volume] in Serum or Plasma
    "17861-6": "mg/dL",  # Calcium [Mass/volume] in Serum or Plasma
    "18262-6": "mg/dL",  # Low Density Lipoprotein Cholesterol
    "19123-9": "mg/dL",  # Magnesium [Mass/volume] in Serum or Plasma
    "1920-8": "U/L",  # Aspartate aminotransferase [Enzymatic activity/volume] in Serum
    "1975-2": "mg/dL",  # Bilirubin.total [Mass/volume] in Serum or Plasma
    "19926-5": "%",  # FEV1/FVC
    "2028-9": "mmol/L",  # Carbon dioxide  total [Moles/volume] in Serum or Plasma
    "20505-4": "mg/dL",  # Bilirubin.total [Mass/volume] in Urine by Test strip
    "20565-8": "mmol/L",  # Carbon Dioxide
    "20570-8": "%",  # Hematocrit [Volume Fraction] of Blood
    "2069-3": "mmol/L",  # Chloride
    "2075-0": "mmol/L",  # Chloride [Moles/volume] in Serum or Plasma
    "2085-9": "mg/dL",  # High Density Lipoprotein Cholesterol
    "2093-3": "mg/dL",  # Total Cholesterol
    "21000-5": "fL",  # Erythrocyte distribution width [Entitic volume] by Automated
    "2160-0": "mg/dL",  # Creatinine [Mass/volume] in Serum or Plasma
    "2276-4": "ug/L",  # Ferritin [Mass/volume] in Serum or Plasma
    "2339-0": "mg/dL",  # Glucose
    "2345-7": "mg/dL",  # Glucose [Mass/volume] in Serum or Plasma
    "2498-4": "ug/dL",  # Iron [Mass/volume] in Serum or Plasma
    "2500-7": "ug/dL",  # Iron binding capacity [Mass/volume] in Serum or Plasma
    "2502-3": "%",  # Iron saturation [Mass Fraction] in Serum or Plasma
    "2571-8": "mg/dL",  # Triglycerides
    "26453-1": "10*6/uL",  # Red Blood Cell
    "26464-8": "K/uL",  # White Blood Cell (Elevated)
    "26515-7": "K/uL",  # Platelet Count
    "2708-6": "%",  # Oxygen saturation in Arterial blood
    "2823-3": "mmol/L",  # Potassium [Moles/volume] in Serum or Plasma
    "2857-1": "ng/mL",  # Prostate specific Ag [Mass/volume] in Serum or Plasma
    "2885-2": "g/dL",  # Protein [Mass/volume] in Serum or Plasma
    "29463-7": "kg",  # Body Weight
    "2947-0": "mmol/L",  # Sodium
    "2951-2": "mmol/L",  # Sodium [Moles/volume] in Serum or Plasma
    "3016-3": "m[IU]/L",  # Thyrotropin [Units/volume] in Serum or Plasma
    "3024-7": "ng/dl",  # Thyroxine (T4) free [Mass/volume] in Serum or Plasma
    "30385-9": "%",  # RBC Distribution Width
    "30428-7": "fL",  # MCV
    "3094-0": "mg/dL",  # Urea nitrogen [Mass/volume] in Serum or Plasma
    "32207-3": "fL",  # Platelet distribution width [Entitic volume] in Blood by
    "32623-1": "fL",  # Platelet mean volume [Entitic volume] in Blood by Automated
    "33037-3": "mmol/L",  # Anion Gap
    "33728-7": "cm",  # Size.maximum dimension in Tumor
    "33756-8": "mm",  # Polyp size greatest dimension by CAP cancer protocols
    "33762-6": "pg/mL",  # NT-proBNP
    "33914-3": "mL/min/{1.73_m2}",  # Glomerular filtration rate/1.73 sq M.predicted
    "38265-5": "{T-score}",  # DXA [T-score] Bone density
    "38483-4": "mg/dL",  # Creatinine
    "39156-5": "kg/m2",  # Body Mass Index
    "42719-5": "mg/dL",  # Total Bilirubin (Elevated)
    "4544-3": "%",  # Hematocrit [Volume Fraction] of Blood by Automated count
    "4548-4": "%",  # Hemoglobin A1c/Hemoglobin.total in Blood
    "46240-8": "{count}",  # History of Hospitalizations+Outpatient visits
    "49765-1": "mg/dL",  # Calcium
    "57905-2": "ng/mL",  # Hemoglobin.gastrointestinal [Presence] in Stool by
    "5792-7": "mg/dL",  # Glucose [Mass/volume] in Urine by Test strip
    "5797-6": "mg/dL",  # Ketones [Mass/volume] in Urine by Test strip
    "5803-2": "pH",  # pH of Urine by Test strip
    "5804-0": "mg/dL",  # Protein [Mass/volume] in Urine by Test strip
    "5811-5": "{nominal}",  # Specific gravity of Urine by Test strip
    "59576-9": "%",  # Body mass index (BMI) [Percentile] Per age and gender
    "6075-6": "kU/L",  # Cladosporium herbarum IgE Ab in Serum
    "6082-2": "kU/L",  # Codfish IgE Ab in Serum
    "6085-5": "kU/L",  # Common Ragweed IgE Ab in Serum
    "6095-4": "kU/L",  # American house dust mite IgE Ab in Serum
    "6106-9": "kU/L",  # Egg white IgE Ab in Serum
    "6158-0": "kU/L",  # Latex IgE Ab in Serum
    "6189-5": "kU/L",  # White oak IgE Ab in Serum
    "6206-7": "kU/L",  # Peanut IgE Ab in Serum
    "6246-3": "kU/L",  # Shrimp IgE Ab in Serum
    "6248-9": "kU/L",  # Soybean IgE Ab in Serum
    "6273-7": "kU/L",  # Walnut IgE Ab in Serum
    "6276-0": "kU/L",  # Wheat IgE Ab in Serum
    "6298-4": "mmol/L",  # Potassium
    "6299-2": "mg/dL",  # Urea Nitrogen
    "66519-0": "%",  # Percentage area affected by eczema Head and Neck
    "66524-0": "%",  # Percentage area affected by eczema Upper extremitiy - bilateral
    "66529-9": "%",  # Percentage area affected by eczema Trunk
    "66534-9": "%",  # Percentage area affected by eczema Lower extremitiy - bilateral
    "6690-2": "10*3/uL",  # Leukocytes [#/volume] in Blood by Automated count
    "6768-6": "U/L",  # Alkaline phosphatase [Enzymatic activity/volume] in Serum or
    "6833-8": "kU/L",  # Cat dander IgE Ab in Serum
    "6844-5": "kU/L",  # Honey bee IgE Ab in Serum
    "718-7": "g/dL",  # Hemoglobin [Mass/volume] in Blood
    "71970-8": "units",  # PROMIS-10 Global Mental Health (GMH) score
    "71972-4": "units",  # PROMIS-10 Global Physical Health (GPH) score
    "72106-8": "{score}",  # Total score [MMSE]
    "72514-3": "{score}",  # Pain severity - 0-10 verbal numeric rating [Score] -
    "7258-7": "kU/L",  # Cow milk IgE Ab in Serum
    "74006-8": "kg",  # Weight difference [Mass difference] --pre dialysis - post
    "75443-2": "{nominal}",  # Mental health Outpatient Note
    "77606-2": "%",  # Weight-for-length Per age and sex
    "777-3": "10*3/uL",  # Platelets [#/volume] in Blood by Automated count
    "785-6": "pg",  # MCH [Entitic mass] by Automated count
    "786-4": "g/dL",  # MCHC [Mass/volume] by Automated count
    "787-2": "fL",  # MCV [Entitic volume] by Automated count
    "788-0": "%",  # Erythrocyte distribution width [Ratio] by Automated count
    "789-8": "10*6/uL",  # Erythrocytes [#/volume] in Blood by Automated count
    "8302-2": "cm",  # Body Height
    "8310-5": "Cel",  # Body temperature
    "84215-3": "{nominal}",  # Mental health Telehealth Note
    "8462-4": "mm[Hg]",  # Diastolic Blood Pressure
    "8480-6": "mm[Hg]",  # Systolic Blood Pressure
    "85343-2": "{#}",  # Lymph nodes with macrometastases [#] in Cancer specimen by
    "85344-0": "{#}",  # Lymph nodes with micrometastases [#] in Cancer specimen by
    "85352-3": "{#}",  # Lymph nodes with isolated tumor cells [#] in Cancer specimen
    "8867-4": "/min",  # Heart rate
    "89579-7": "pg/mL",  # Troponin I.cardiac [Mass/volume] in Serum or Plasma by High
    "9279-1": "/min",  # Respiratory rate
    "9843-4": "cm",  # Head Occipital-frontal circumference
    "DALY": "a",  # DALY
    "QALY": "a",  # QALY
    "QOLS": "{score}",  # QOLS
}

# The exact categories that can be kept. Other text can hold free text, such as an
# electrocardiogram report, so it is rejected.
CATEGORIES = {
    "10480-2": (  # Estrogen+Progesterone receptor Ag [Presence] in Tissue by Immune sta
        "Positive (qualifier value)",
    ),
    "20454-5": (  # Protein [Presence] in Urine by Test strip
        "Urine protein test = + (finding)",
        "Urine protein test = ++ (finding)",
        "Urine protein test = +++ (finding)",
    ),
    "21905-5": (  # Primary tumor.clinical [Class] Cancer
        "T1 category (finding)",
        "T2 category (finding)",
        "T4 category (finding)",
    ),
    "21906-3": (  # Regional lymph nodes.clinical [Class] Cancer
        "N0 category (finding)",
        "N1 category (finding)",
        "N2 category (finding)",
        "N3 category (finding)",
    ),
    "21907-1": (  # Distant metastases.clinical [Class] Cancer
        "M0 category (finding)",
        "M1 category (finding)",
    ),
    "21908-9": (  # Stage group.clinical Cancer
        "Stage 1 (qualifier value)",
        "Stage 1A (qualifier value)",
        "Stage 2 (qualifier value)",
        "Stage 2A (qualifier value)",
        "Stage 2B (qualifier value)",
        "Stage 3 (qualifier value)",
        "Stage 3A (qualifier value)",
        "Stage 3C (qualifier value)",
        "Stage 4 (qualifier value)",
    ),
    "21924-6": (  # Tumor marker Cancer
        "Negative (qualifier value)",
    ),
    "2514-8": (  # Ketones [Presence] in Urine by Test strip
        "Urine ketone test = + (finding)",
        "Urine ketone test = +++ (finding)",
        "Urine ketone test = trace (finding)",
    ),
    "25428-4": (  # Glucose [Presence] in Urine by Test strip
        "Urine glucose test = ++ (finding)",
    ),
    "28245-9": (  # Abuse Status [OMAHA]
        "No signs/symptoms",
        "Severe signs/symptoms",
    ),
    "32167-9": (  # Clarity of Urine
        "Cloudy urine (finding)",
        "Translucent (qualifier value)",
    ),
    "32465-7": (  # Physical findings of Prostate
        "Normal size prostate",
        "Prostate enlarged on PR",
    ),
    "417181009": (  # Estrogen+Progesterone receptor Ag [Presence] in Tissue by Immune s
        "Negative (qualifier value)",
    ),
    "44667-4": (  # Site of distant metastasis in Breast tumor
        "None (qualifier value)",
    ),
    "46288-7": (  # US Guidance for biopsy of Prostate
        "Surgical biopsy result abnormal",
        "Surgical biopsy result normal",
    ),
    "55277-8": (  # HIV status
        "HIV positive",
        "not HIV positive",
    ),
    "5767-9": (  # Odor of Urine
        "Cloudy urine (finding)",
        "Foul smelling urine (finding)",
        "Urine smell ammoniacal (finding)",
    ),
    "5770-3": (  # Bilirubin.total [Presence] in Urine by Test strip
        "Finding of bilirubin in urine (finding)",
    ),
    "5778-6": (  # Color of Urine
        "Brown color (qualifier value)",
        "Reddish color urine",
    ),
    "5794-3": (  # Hemoglobin [Presence] in Urine by Test strip
        "Blood in urine (finding)",
        "Urine blood test = negative (finding)",
    ),
    "5799-2": (  # Leukocyte esterase [Presence] in Urine by Test strip
        "Urine leukocyte test negative (finding)",
    ),
    "5802-4": (  # Nitrite [Presence] in Urine by Test strip
        "Urine nitrite negative (finding)",
    ),
    "59557-9": (  # Treatment status Cancer
        "Treatment changed (situation)",
    ),
    "63513-6": (  # Are you covered by health insurance or some other kind of health car
        "No",
        "Yes",
    ),
    "69453-9": (  # Cause of Death [US Standard Certificate of Death]
        "Alzheimer's disease (disorder)",
        "Bullet wound",
        "Cardiac Arrest",
        "Chronic congestive heart failure (disorder)",
        "Chronic obstructive bronchitis (disorder)",
        "Concussion injury of brain",
        "Drug overdose",
        "End stage renal disease (disorder)",
        "Familial Alzheimer's disease of early onset (disorder)",
        "Fracture of the vertebral column with spinal cord injury",
        "Malignant neoplasm of breast (disorder)",
        "Malignant tumor of colon",
        "Myocardial Infarction",
        "Neoplasm of prostate",
        "Non-small cell lung cancer (disorder)",
        "Overlapping malignant neoplasm of colon",
        "Pneumonia",
        "Primary malignant neoplasm of colon",
        "Pulmonary emphysema (disorder)",
        "Secondary malignant neoplasm of colon",
        "Small cell carcinoma of lung (disorder)",
        "Stroke",
        "Sudden Cardiac Death",
    ),
    "71802-3": (  # Housing status
        "Patient is homeless",
    ),
    "72166-2": (  # Tobacco smoking status NHIS
        "Current every day smoker",
        "Former smoker",
        "Never smoker",
    ),
    "75325-1": (  # Symptom
        "Dyspnea (finding)",
        "Dyspnea on exertion (finding)",
        "Edema (finding)",
        "Orthopnea (finding)",
        "Paroxysmal dyspnea (finding)",
        "Rales (finding)",
    ),
    "76690-7": (  # Sexual orientation
        "heterosexual",
    ),
    "80271-0": (  # Physical findings of Abdomen by Palpation
        "Positive Murphy's Sign",
    ),
    "85318-4": (  # HER2 [Presence] in Breast cancer specimen by FISH
        "greater than 2.2",
        "less than 1.8",
    ),
    "85319-2": (  # HER2 [Presence] in Breast cancer specimen by Immune stain
        "Negative (qualifier value)",
        "Positive (qualifier value)",
    ),
    "85337-4": (  # Estrogen receptor Ag [Presence] in Breast cancer specimen by Immune
        "Negative (qualifier value)",
        "Positive (qualifier value)",
    ),
    "85339-0": (  # Progesterone receptor Ag [Presence] in Breast cancer specimen by Imm
        "Negative (qualifier value)",
        "Positive (qualifier value)",
    ),
    "88020-3": (  # Functional capacity NYHA
        "Class I",
        "Class II",
        "Class III",
        "Class IV",
    ),
    "88021-1": (  # Objective assessment of cardiovascular disease NYHA
        "Objective evidence of minimal cardiovascular disease",
        "Objective evidence of moderately severe cardiovascular disease",
        "Objective evidence of severe cardiovascular disease",
    ),
    "88040-1": (  # Response to cancer treatment
        "Improving (qualifier value)",
        "Worsening (qualifier value)",
    ),
}
