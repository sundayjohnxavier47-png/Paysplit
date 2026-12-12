from decimal import Decimal, InvalidOperation


# display only: turns kobo (integer) into a readable naira string
def naira(kobo):
    return "₦{:,.2f}".format(kobo / 100)


# display only: plain number for pre-filling form inputs
def plain_naira(kobo):
    return "{:.2f}".format(kobo / 100)


# Decimal avoids float rounding errors; returns None if the text isn't a real number
def parse_decimal(text):
    try:
        number = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None