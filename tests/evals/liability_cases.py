"""Versioned synthetic commands for multilingual balance and obligation understanding."""

from __future__ import annotations

from typing import Any

from finance_core.llm.schemas import LiabilityIntent, LiabilityTransfer
from finance_core.users.context import AssistantLanguage

LIABILITY_ACCOUNTS = ("HDFC", "Paytm", "SBI", "ICICI", "Home Loan", "USD Savings")
LIABILITY_WRITES = frozenset(
    {"record_card_bill", "update_card_bill", "record_debt_plan", "liability_transfer"}
)


def _case(
    text: str, language: AssistantLanguage, intent: LiabilityIntent, **fields: Any
) -> dict[str, Any]:
    return {"text": text, "language": language, "intent": intent, "liability": fields}


def _transfer(
    text: str,
    language: AssistantLanguage,
    kind: LiabilityTransfer,
    amount: str,
    **fields: Any,
) -> dict[str, Any]:
    return _case(text, language, "liability_transfer", transfer_kind=kind, amount=amount, **fields)


LIABILITY_CASES = [
    _case("What is my HDFC balance?", "english", "account_balance", account="HDFC"),
    _case("Show my account balances", "english", "account_balance", account=None),
    _case("Net worth in USD", "english", "account_position", currency="USD"),
    _case("What do I owe?", "english", "next_due", account=None, account_kind=None),
    _case(
        "What is my next ICICI credit card bill?",
        "english",
        "next_due",
        account="ICICI",
        account_kind="credit_card",
    ),
    _case(
        "card bill is 24,500 due 5 Dec",
        "english",
        "record_card_bill",
        amount="24500",
        due_date="2026-12-05",
        account=None,
    ),
    _case(
        "Add ICICI credit card bill period 1 Sep to 30 Sep, statement date 1 Oct, "
        "total ₹24,500, minimum ₹1,000, due 5 Dec",
        "english",
        "record_card_bill",
        account="ICICI",
        amount="24500",
        currency="INR",
        minimum_due="1000",
        minimum_currency="INR",
        period_start="2026-09-01",
        period_end="2026-09-30",
        statement_date="2026-10-01",
        due_date="2026-12-05",
    ),
    _case(
        "Update ICICI credit card bill dated 1 Oct, new due date 6 Nov",
        "english",
        "update_card_bill",
        account="ICICI",
        target_statement_date="2026-10-01",
        statement_date=None,
        due_date="2026-11-06",
    ),
    _case(
        "Record Home Loan plan, lender HDFC, installment 12000 monthly, next due 5 Dec",
        "english",
        "record_debt_plan",
        account="Home Loan",
        lender="HDFC",
        amount="12000",
        cadence="monthly",
        due_date="2026-12-05",
    ),
    _transfer(
        "Borrowed 25000 from Home Loan into HDFC",
        "english",
        "borrowing",
        "25000",
        account="Home Loan",
        asset_account="HDFC",
    ),
    _transfer(
        "paid 18,000 toward home loan from HDFC",
        "english",
        "repayment",
        "18000",
        account="Home Loan",
        asset_account="HDFC",
    ),
    _transfer(
        "paid 15000 credit card bill from HDFC",
        "english",
        "card_payment",
        "15000",
        account=None,
        asset_account="HDFC",
    ),
    _case("HDFC ka balance kitna hai?", "hinglish", "account_balance", account="HDFC"),
    _case("SBI का बैलेंस दिखाओ", "hinglish", "account_balance", account="SBI"),
    _case("Mera net position INR mein dikhao", "hinglish", "account_position", currency="INR"),
    _case("Agla payment kab due hai?", "hinglish", "next_due", account=None),
    _case(
        "Home Loan ka agla EMI kab hai?",
        "hinglish",
        "next_due",
        account="Home Loan",
        account_kind="loan",
    ),
    _case(
        "ICICI credit card bill likho, period 1 Sep se 30 Sep, statement date 1 Oct, "
        "total ₹24,500, minimum ₹1,000, due 5 Dec",
        "hinglish",
        "record_card_bill",
        account="ICICI",
        amount="24500",
        currency="INR",
        minimum_due="1000",
        period_start="2026-09-01",
        period_end="2026-09-30",
        statement_date="2026-10-01",
        due_date="2026-12-05",
    ),
    _case(
        "ICICI क्रेडिट कार्ड बिल बदलो, दिनांक १ अक्टूबर, कुल ₹२५०००, देय तारीख ६ नवंबर",
        "hinglish",
        "update_card_bill",
        account="ICICI",
        amount="25000",
        target_statement_date="2026-10-01",
        due_date="2026-11-06",
    ),
    _case(
        "Home Loan plan likho, lender State Bank, ₹12 hazaar monthly, due 5 Dec",
        "hinglish",
        "record_debt_plan",
        account="Home Loan",
        lender="State Bank",
        amount="12000",
        currency="INR",
        cadence="monthly",
        due_date="2026-12-05",
    ),
    _transfer(
        "Home Loan se ₹2.5 lakh udhaar liya SBI mein",
        "hinglish",
        "borrowing",
        "250000",
        account="Home Loan",
        asset_account="SBI",
        currency="INR",
    ),
    _transfer(
        "SBI se Home Loan ko ₹१८००० चुकाया आज",
        "hinglish",
        "repayment",
        "18000",
        account="Home Loan",
        asset_account="SBI",
        currency="INR",
        transfer_date="2026-10-24",
    ),
    _transfer(
        "HDFC se ICICI credit card mein ₹2500 bill payment transfer kiya",
        "hinglish",
        "card_payment",
        "2500",
        account="ICICI",
        asset_account="HDFC",
        currency="INR",
    ),
    _transfer(
        "HDFC se ₹1200 Home Loan ko repay kiya kal",
        "hinglish",
        "repayment",
        "1200",
        account="Home Loan",
        asset_account="HDFC",
        transfer_date=None,
        transfer_date_text="kal",
    ),
    _case("HDFC બેલેન્સ બતાવો", "gujarati", "account_balance", account="HDFC"),
    _case("USD માં ચોખ્ખી સ્થિતિ બતાવો", "gujarati", "account_position", currency="USD"),
    _case("આગામી હપ્તો ક્યારે?", "gujarati", "next_due", account=None),
    _case(
        "Home Loan નો આગામી હપ્તો ક્યારે?",
        "gujarati",
        "next_due",
        account="Home Loan",
        account_kind="loan",
    ),
    _case(
        "ICICI ક્રેડિટ કાર્ડ બિલ ક્યારે બાકી છે?",
        "gujarati",
        "next_due",
        account="ICICI",
        account_kind="credit_card",
    ),
    _case(
        "ICICI ક્રેડિટ કાર્ડ બિલ નોંધો, સમયગાળો ૧ સપ્ટેમ્બર થી ૩૦ સપ્ટેમ્બર, સ્ટેટમેન્ટ તારીખ "
        "૧ ઓક્ટોબર, કુલ ₹૨૪૫૦૦, નિયત તારીખ ૫ ડિસેમ્બર",
        "gujarati",
        "record_card_bill",
        account="ICICI",
        amount="24500",
        currency="INR",
        period_start="2026-09-01",
        period_end="2026-09-30",
        statement_date="2026-10-01",
        due_date="2026-12-05",
    ),
    _case(
        "ICICI ક્રેડિટ કાર્ડ બિલ સુધારો, તારીખવાળું ૧ ઓક્ટોબર, નિયત તારીખ ૬ નવેમ્બર",
        "gujarati",
        "update_card_bill",
        account="ICICI",
        target_statement_date="2026-10-01",
        due_date="2026-11-06",
    ),
    _case(
        "Home Loan પ્લાન નોંધો, લેન્ડર SBI Bank, દર મહિને ₹૧૨૦૦૦, ચુકવણી તારીખ ૫ ડિસેમ્બર",
        "gujarati",
        "record_debt_plan",
        account="Home Loan",
        lender="SBI Bank",
        amount="12000",
        currency="INR",
        cadence="monthly",
        due_date="2026-12-05",
    ),
    _transfer(
        "Home Loan માંથી HDFC માં ₹૨૫૦૦૦ ઉધાર લીધા",
        "gujarati",
        "borrowing",
        "25000",
        account="Home Loan",
        asset_account="HDFC",
        currency="INR",
    ),
    _transfer(
        "HDFC થી Home Loan માટે ₹૧૮૦૦૦ ચૂકવ્યા આજે",
        "gujarati",
        "repayment",
        "18000",
        account="Home Loan",
        asset_account="HDFC",
        currency="INR",
        transfer_date="2026-10-24",
    ),
    _transfer(
        "HDFC થી ICICI ક્રેડિટ કાર્ડ બિલ માટે ₹૧૨૦૦ ટ્રાન્સફર કર્યા",
        "gujarati",
        "card_payment",
        "1200",
        account="ICICI",
        asset_account="HDFC",
        currency="INR",
    ),
    _transfer(
        "ICICI ક્રેડિટ કાર્ડ બિલ ₹૨૫૦૦ ચૂકવ્યું",
        "gujarati",
        "card_payment",
        "2500",
        account="ICICI",
        asset_account=None,
        currency="INR",
    ),
]
