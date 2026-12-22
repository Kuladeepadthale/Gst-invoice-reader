"""GSTIN rules: format, state code and the check digit (15th character)."""
import re

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z][A-Z][0-9A-Z]$")
FIND = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z][A-Z][0-9A-Z]\b")

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other Territory", "99": "Centre Jurisdiction",
}
_NAME_TO_CODE = {name.lower(): code for code, name in STATES.items()}


def check_char(first14):
    total = 0
    for i, ch in enumerate(first14):
        product = CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return CHARS[(36 - total % 36) % 36]


def validate(gstin):
    """Return None if the GSTIN looks valid, else the reason it is not."""
    if not gstin:
        return "missing"
    g = gstin.strip().upper()
    if not PATTERN.match(g):
        return "wrong format (must be 15 characters: state code, PAN, entity number, Z, check digit)"
    if g[:2] not in STATES:
        return f"unknown state code {g[:2]}"
    if check_char(g[:14]) != g[14]:
        return "check digit does not match: likely a typing or reading error"
    return None


def make(state_code, pan, entity="1"):
    """Build a GSTIN with the correct check digit (used for sample data)."""
    first14 = f"{state_code}{pan}{entity}Z"
    return first14 + check_char(first14)


def state_code(value):
    """'29', '29-Karnataka', 'Karnataka' -> '29'."""
    if not value:
        return None
    v = str(value).strip()
    m = re.match(r"^(\d{2})\b", v)
    if m:
        return m.group(1)
    return _NAME_TO_CODE.get(re.sub(r"[^a-z ]", "", v.lower()).strip())
