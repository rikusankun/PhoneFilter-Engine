#!/usr/bin/env python3
"""Phone line type detection using phonenumbers library.

Detects: mobile, landline, voip, fixed_voip, toll_free, premium_rate, shared_cost, personal_number, pager, uan, unknown
Maps to our scoring categories: mobile, landline, voip, unknown
"""

import phonenumbers
from phonenumbers import PhoneNumberType


# Mapping from phonenumbers types to our simplified categories
TYPE_MAPPING = {
    PhoneNumberType.MOBILE: "mobile",
    PhoneNumberType.FIXED_LINE: "landline",
    PhoneNumberType.FIXED_LINE_OR_MOBILE: "landline",  # conservative
    PhoneNumberType.VOIP: "voip",
    PhoneNumberType.TOLL_FREE: "voip",
    PhoneNumberType.PREMIUM_RATE: "voip",
    PhoneNumberType.SHARED_COST: "voip",
    PhoneNumberType.PERSONAL_NUMBER: "voip",
    PhoneNumberType.PAGER: "voip",
    PhoneNumberType.UAN: "voip",
    PhoneNumberType.UNKNOWN: "unknown",
}


def detect_line_type(phone: str, region: str = "US") -> str:
    """Detect line type for a phone number.

    Args:
        phone: Phone number string (digits only, e.g., "15551234567")
        region: Country code for parsing (default "US")

    Returns:
        One of: "mobile", "landline", "voip", "unknown"
    """
    if not phone or not phone.isdigit():
        return "unknown"

    try:
        # Parse with US region (NANP numbers)
        parsed = phonenumbers.parse(phone, region)
        if not phonenumbers.is_valid_number(parsed):
            return "unknown"

        num_type = phonenumbers.number_type(parsed)
        return TYPE_MAPPING.get(num_type, "unknown")
    except Exception:
        return "unknown"


def detect_line_type_batch(phones: list[str], region: str = "US") -> dict[str, str]:
    """Detect line types for a batch of phone numbers.

    Args:
        phones: List of phone number strings
        region: Country code for parsing

    Returns:
        Dict mapping phone -> line_type
    """
    results = {}
    for phone in phones:
        results[phone] = detect_line_type(phone, region)
    return results


if __name__ == "__main__":
    # Quick test
    test_numbers = [
        "15551234567",  # US mobile format
        "12125551234",  # NYC landline
        "18005551234",  # toll-free
    ]
    for n in test_numbers:
        print(f"{n}: {detect_line_type(n)}")