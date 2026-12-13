"""The model gets classification clues without transaction numbers or payment handles."""

from finance_core.imports.categorise import category_text


def test_redaction_keeps_upi_purpose_and_removes_amounts_and_handles() -> None:
    text = category_text(
        "Acme", "UPI/627412345678/ACME/acme@icici/FOOD/INR500/₹1234.50CR/105.75 DR/ICIC0000385"
    )

    assert text == "Acme UPI ACME FOOD"


def test_local_brand_matches_respect_direction_and_specialized_services() -> None:
    from finance_core.imports.categorise import local_category

    assert local_category("UPI-RAPIDO-EXAMPLE", "expense") == "transport"
    assert local_category("UPI/uberindia@bank/ride", "expense") == "transport"
    assert local_category("UPI/ROPPEN TRANSPORTATION", "expense") == "transport"
    assert local_category("SWIGGY INSTAMART", "expense") == "groceries"
    assert local_category("UBER EATS", "expense") == "food"
    assert local_category("ZOMATO", "expense") == "food"
    assert local_category("UPI-UBER-REFUND", "income") == "refund"
    assert local_category("UBER", "income") is None
    assert local_category("NIKOLA", "expense") is None
