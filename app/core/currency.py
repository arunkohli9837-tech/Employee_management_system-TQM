"""
Shared Indian Rupee (INR / ₹) formatting utilities for Employee Management System.

Provides consistent, exact-Decimal formatting using Indian digit grouping:
- 45000    -> ₹45,000.00
- 125000   -> ₹1,25,000.00
- 1250000  -> ₹12,50,000.00
- -45000   -> -₹45,000.00
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Union

INR_SYMBOL = "₹"


def _quantize_amount(amount: Union[int, float, str, Decimal], decimals: int = 2) -> Decimal:
    """Convert numeric input to quantized Decimal without float drift."""
    try:
        dec = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid monetary value: '{amount}'.") from exc

    if not dec.is_finite():
        raise ValueError(f"Non-finite monetary value: '{amount}'.")

    quant = Decimal("1") if decimals <= 0 else Decimal("1." + ("0" * decimals))
    return dec.quantize(quant, rounding=ROUND_HALF_UP)


def format_indian_number(
    amount: Union[int, float, str, Decimal],
    decimals: int = 2,
) -> str:
    """
    Format a numeric amount using the Indian numbering system (xx,xx,xxx.xx).

    Examples:
        45000   -> "45,000.00"
        125000  -> "1,25,000.00"
        1250000 -> "12,50,000.00"
    """
    dec = _quantize_amount(amount, decimals=decimals)
    sign = "-" if dec < 0 else ""
    abs_dec = -dec if dec < 0 else dec

    fixed = f"{abs_dec:f}"
    if "." in fixed:
        int_part, frac_part = fixed.split(".", 1)
    else:
        int_part, frac_part = fixed, ""

    if len(int_part) <= 3:
        grouped = int_part
    else:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        pairs = []
        while len(rest) > 2:
            pairs.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            pairs.append(rest)
        pairs.reverse()
        grouped = ",".join(pairs) + "," + last3

    if decimals > 0:
        return f"{sign}{grouped}.{frac_part[:decimals].ljust(decimals, '0')}"
    return f"{sign}{grouped}"


def format_inr(
    amount: Union[int, float, str, Decimal],
    decimals: int = 2,
    include_symbol: bool = True,
) -> str:
    """
    Format a monetary amount in Indian Rupees (₹) using Indian comma grouping.

    Examples:
        45000   -> "₹45,000.00"
        125000  -> "₹1,25,000.00"
        1250000 -> "₹12,50,000.00"
    """
    formatted_num = format_indian_number(amount, decimals=decimals)
    if not include_symbol:
        return formatted_num
    if formatted_num.startswith("-"):
        return f"-{INR_SYMBOL}{formatted_num[1:]}"
    return f"{INR_SYMBOL}{formatted_num}"
