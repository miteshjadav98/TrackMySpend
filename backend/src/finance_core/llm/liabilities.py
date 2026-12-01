"""Ground typed account and liability requests in the user's current message."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Literal, get_args

from finance_core.accounts.debt_schemas import DebtCadence
from finance_core.dates import MONTHS, WEEKDAYS, day_first_for_locale, resolve_date_expression
from finance_core.llm.schemas import (
    LiabilityIntent,
    LiabilitySpec,
    LiabilityTransfer,
    TurnUnderstanding,
)
from finance_core.money import AmountMention, find_amounts, normalize_currency

_I = re.IGNORECASE


def _words(words: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{words})(?=$|[\s,.;:!?।/])", _I)


_CARD = _words(r"credit[\s-]*cards?|cc|card(?=\s+bills?)|क्रेडिट कार्ड|ક્રેડિટ કાર્ડ|કાર્ડ(?=\s+બિલ)")
_LOAN = _words(r"loans?|debt|emi|udhaar|उधार|कर्ज़|कर्ज|लोन|ઈએમઆઈ|લોન|ઉધાર|દેવું|દેવાના")
_BILL = _words(r"bills?|statements?|dues?|બિલ|बिल|સ્ટેટમેન્ટ|स्टेटमेंट")
_PAYMENT = _words(
    r"pay|paid|payment(?!\s+date)|repay(?:ment|ments|ing|ed)?|repaid|transfer(?:red)?|"
    r"chukaya|चुकाया|भरा|ભર્યું|ચૂકવ્યા|ચૂકવ્યું|ચૂકવી|ટ્રાન્સફર|ट्रांसफर"
)
_BORROW = _words(r"borrow(?:ed|ing)?|drew|drawdown|udhaar liya|उधार लिया|કરજ લીધું|ઉધાર લીધા|લીધા")
_REPAY = _words(
    r"pay|paid|payment|repay(?:ment|ments|ing|ed)?|repaid|chukaya|"
    r"चुकाया|भरा|ભર્યું|ચૂકવ્યા|ચૂકવ્યું|ચૂકવી"
)
_REPAY_EXPLICIT = _words(r"repay(?:ment|ments|ing|ed)?|repaid|chukaya|चुकाया|ચૂકવ્યા|ચૂકવ્યું")
_DIRECTION = _words(r"to|towards?|into|from|se|mein|से|में|થી|માંથી|માં|માટે")
_UPDATE = _words(r"update|correct|edit|change|replace|sudhar(?:o)?|बदलो|सुधारो|સુધારો|બદલો")
_RECORD = _words(
    r"add|record|log|save|set|create|enter|note|likho|jodo|जोड़ो|लिखो|दर्ज करो|"
    r"લખો|ઉમેરો|નોંધો|બનાવો"
)
_PLAN = _words(
    r"plans?|reminders?|installments?|instalments?|cadence|emi|કિસ્ત|હપ્તો|પ્લાન|"
    r"किस्त|योजना|प्लान|हप्ता|હપ્તા"
)
_DUE = _words(
    r"due on|due date|due|payment date|देय तारीख|देय|चुकाने की तारीख|નિયત તારીખ|"
    r"ચુકવણી તારીખ|ચૂકવવાની તારીખ|બાકી"
)
_TOTAL = _words(r"total(?: due)?|amount(?: due)?|कुल|કુલ")
_MINIMUM = _words(r"min(?:imum)?(?: due| payment)?|न्यूनतम(?: देय)?|कम से कम|ઓછામાં ઓછું|ન્યૂનતમ")
_STATEMENT = _words(r"statement(?: date)?|स्टेटमेंट(?: की तारीख)?|સ્ટેટમેન્ટ(?: તારીખ)?")
_TARGET = _words(r"bill dated|bill from|dated|दिनांक|તારીખવાળું")
_PERIOD = _words(
    r"period (?:start(?:s)?(?: on)?|from)|billing period|statement period|"
    r"period|अवधि|સમયગાળો|પીરિયડ"
)
_PERIOD_END = _words(r"period end(?:s)?(?: on)?|period to|period through")
_LENDER = _words(r"lender(?: is)?|ऋणदाता|लेंडर|ધીરનાર|ધિરાણકર્તા|લેન્ડર")
_NOTE = _words(r"note|नोट|નોંધ")
_POSITION = _words(
    r"net (?:position|worth)|assets and liabilities|assets vs liabilities|"
    r"मेरी कुल संपत्ति|કુલ સંપત્તિ|ચોખ્ખી સ્થિતિ"
)
_BALANCE = _words(r"balanc(?:e|es)|बैलेंस|शेष|બેલેન્સ|બાકી રકમ")
_ACCOUNT = _words(r"account|accounts|खाता|ખાતું|ખાતા")
_DUE_QUESTION = _words(
    r"next due|due next|next (?:bill|payment|installment|instalment|emi)|"
    r"due kab|agla emi|कब देय|अगली किस्त|कब देना|कितना बकाया|"
    r"આગામી ચુકવણી|આગામી બિલ|આગામી હપ્તો|ક્યારે ચૂકવ|શું બાકી"
)
_OWE = re.compile(r"^(?:what|how much) do i owe[?\s.!]*$", _I)
_QUESTION = re.compile(
    r"^\s*(?:please\s+)?(?:what|which|when|how much|show|list|check|view|"
    r"tell me|is|are|do|did|can you show)\b",
    _I,
)
_LOCAL_QUESTION = _words(
    r"kitna|kitni|dikhao|kab|कितना|कितनी|दिखाओ|कब|કેટલો|કેટલું|કેટલી|"
    r"ક્યારે|બતાવો|શું"
)
_NEGATED = _words(
    r"not|never|don.t|didn.t|won.t|would|will|could i|should i|"
    r"nahi|नहीं|मत|નથી|નહીં|ન કરો"
)
_CURRENCY = _words(r"[A-Za-z]{3}|rupees?|dollars?|euros?|pounds?|रुपये|रुपया|रुपए|રૂપિયા|રૂપિયો")
_ASSET_FROM = re.compile(r"\b(?:from|using|via|through)\s+(?:my\s+)?$", _I)
_ASSET_TO = re.compile(r"\b(?:to|into|towards?)\s+(?:my\s+)?$", _I)
_FROM_SUFFIX = re.compile(r"^\s*(?:se|से|થી|માંથી)(?=$|[\s,.;!?।])", _I)
_TO_SUFFIX = re.compile(r"^\s*(?:mein|me|में|માં)(?=$|[\s,.;!?।])", _I)
_ASSET_FRAGMENT = {
    "from": re.compile(
        r"\b(?:from|using|via)\s+(?:my\s+)?(.+?)"
        r"(?=\s+(?:to|into|towards?|for|on|today|yesterday|through)\b|[,.;!?।]|$)",
        _I,
    ),
    "to": re.compile(
        r"\b(?:into|to)\s+(?:my\s+)?(.+?)"
        r"(?=\s+(?:from|on|today|yesterday)\b|[,.;!?।]|$)",
        _I,
    ),
}
_LABEL_TAIL = re.compile(r"\s+(?:account|a/c)$", _I)
_NAME_CUE = _words(
    r"from|using|via|through|to|into|towards?|for|on|against|pay|paid|record|create|save|update|"
    r"correct|edit|change|add|se|में|से|થી|માંથી|માટે"
)
_ACCOUNT_LABEL = re.compile(r"[^\W\d][\w&'\u2019.-]*(?:\s+[\w&'\u2019.-]+){0,5}")
_DATE_DELIMITER = _words(r"to|through|until|se|tak|से|तक|થી|સુધી")
_LENDER_VALUE = re.compile(
    r"^[\s:=]*(.{1,120}?)(?=$|[,;!?।]|\s+(?:cadence|next due|due|every|"
    r"monthly|weekly|fortnightly|quarterly|yearly|note|દર મહિને)\b)",
    _I,
)
_NOTE_VALUE = re.compile(r"^[\s:=]*(.{1,500}?)\s*$", _I)
_CADENCES: dict[DebtCadence, re.Pattern[str]] = {
    "weekly": _words(r"weekly|every week|har hafte|हर हफ्ते|साप्ताहिक|દર અઠવાડિયે|સાપ્તાહિક"),
    "fortnightly": _words(r"fortnightly|every two weeks|har do hafte|हर दो हफ्ते|દર બે અઠવાડિયે"),
    "monthly": _words(r"monthly|every month|har mahine|हर महीने|मासिक|દર મહિને|માસિક"),
    "quarterly": _words(r"quarterly|every three months|हर तीन महीने|દર ત્રણ મહિને"),
    "yearly": _words(r"yearly|annually|every year|हर साल|વાર્ષિક|દર વર્ષે"),
}

_LOCAL_MONTHS = {
    "जनवरी": "jan",
    "फरवरी": "feb",
    "फ़रवरी": "feb",
    "मार्च": "mar",
    "अप्रैल": "apr",
    "मई": "may",
    "जून": "jun",
    "जुलाई": "jul",
    "अगस्त": "aug",
    "सितंबर": "sep",
    "अक्टूबर": "oct",
    "नवंबर": "nov",
    "दिसंबर": "dec",
    "જાન્યુઆરી": "jan",
    "ફેબ્રુઆરી": "feb",
    "માર્ચ": "mar",
    "એપ્રિલ": "apr",
    "મે": "may",
    "જૂન": "jun",
    "જુલાઈ": "jul",
    "ઑગસ્ટ": "aug",
    "ઓગસ્ટ": "aug",
    "સપ્ટેમ્બર": "sep",
    "ઑક્ટોબર": "oct",
    "ઓક્ટોબર": "oct",
    "નવેમ્બર": "nov",
    "ડિસેમ્બર": "dec",
}
_MONTH = "|".join(sorted((*MONTHS, *_LOCAL_MONTHS), key=len, reverse=True))
_WEEKDAY = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
_RELATIVE = _words(
    r"day before yesterday|yesterday|today|tomorrow|aaj|kal|आज|कल|આજે|"
    r"ગઈકાલે|ગઇકાલે|આવતીકાલે|કાલે|\d{1,3}\s+days?\s+ago|"
    rf"(?:next |last |previous |this |on )?(?:{_WEEKDAY})"
)
_CALENDAR_DATE = re.compile(
    rf"(?<![\w./₹$])(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTH})(?:,?\s+\d{{4}})?"
    rf"|(?:{_MONTH})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?)(?=$|[\s,.;:!?।])",
    _I,
)
_BARE_MONTH = re.compile(rf"(?<!\w)(?:{_MONTH})(?=$|[\s,.;:!?।])", _I)
_EXPLICIT_YEAR = re.compile(r"\d{4}|\d{1,2}[/.-]\d{1,2}[/.-]\d{2}$")
_AMBIGUOUS_DAY = _words(r"kal|कल|કાલે")
_LIABILITY_INTENTS = frozenset(get_args(LiabilityIntent))


def _card_bill_topic(text: str) -> bool:
    """Distinguish a card bill from a different bill that was paid using the card."""
    for card in _CARD.finditer(text):
        bill = _BILL.search(text, card.end(), min(len(text), card.end() + 50))
        if bill is None:
            continue
        between = text[card.end() : bill.start()]
        for mention in reversed(find_amounts(between)):
            between = between[: mention.start] + " " + between[mention.end :]
        if re.fullmatch(r"\s*(?:mein|me|में|માં|for)?\s*", between, _I):
            return True
    return False


def resolve_liability_date(
    expression: str, today: date, locale: str, *, due: bool = False
) -> date | None:
    """Use the upcoming occurrence for a due date without a year."""
    value = expression.strip()
    if _AMBIGUOUS_DAY.fullmatch(value):
        return None
    if due and value.casefold() in {"tomorrow", "આવતીકાલે"}:
        return today + timedelta(days=1)
    if due and value.casefold().startswith("next ") and value[5:].casefold() in WEEKDAYS:
        weekday = WEEKDAYS[value[5:].casefold()]
        return today + timedelta(days=(weekday - today.weekday()) % 7 or 7)
    value = _BARE_MONTH.sub(lambda match: _LOCAL_MONTHS.get(match.group(), match.group()), value)
    day_first = day_first_for_locale(locale)
    if due and _CALENDAR_DATE.fullmatch(value) and not _EXPLICIT_YEAR.search(value):
        for year in (today.year, today.year + 1):
            candidate = resolve_date_expression(value, date(year, 12, 31), day_first=day_first)
            if candidate and candidate >= today:
                return candidate
        return None
    return resolve_date_expression(value, today, day_first=day_first)


def _intent(text: str, *, friend_named: bool, account_named: bool) -> LiabilityIntent | None:
    card = bool(_CARD.search(text))
    loan = bool(_LOAN.search(text))
    bill = _card_bill_topic(text)
    question = bool(_QUESTION.match(text) or _LOCAL_QUESTION.search(text) or text.endswith("?"))
    has_amount = bool(find_amounts(text))
    if not question and not _NEGATED.search(text):
        if bill and _UPDATE.search(text):
            return "update_card_bill"
        if loan and _PLAN.search(text) and (_RECORD.search(text) or _LENDER.search(text)):
            return "record_debt_plan"
        if (
            loan
            and not friend_named
            and (
                _BORROW.search(text)
                or (
                    _REPAY.search(text)
                    and (account_named or _DIRECTION.search(text) or _REPAY_EXPLICIT.search(text))
                )
            )
        ):
            return "liability_transfer"
        if bill and _PAYMENT.search(text):
            return "liability_transfer"
        if bill and (_RECORD.search(text) or (_DUE.search(text) and has_amount)):
            return "record_card_bill"
    if question or not has_amount:
        if _POSITION.search(text):
            return "account_position"
        if (
            _BALANCE.search(text)
            and not friend_named
            and (account_named or question or _ACCOUNT.search(text))
        ):
            return "account_balance"
        if (
            _OWE.fullmatch(text)
            or _DUE_QUESTION.search(text)
            or (question and (card or loan) and (bill or _DUE.search(text) or _PLAN.search(text)))
            or (
                question
                and _DUE.search(text)
                and _words(r"payment|installment|instalment").search(text)
            )
        ):
            return "next_due"
    return None


def _name_mentions(text: str, names: Sequence[str]) -> list[tuple[str, int, int]]:
    if not names:
        return []
    alternatives = "|".join(re.escape(name) for name in sorted(set(names), key=len, reverse=True))
    pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?=$|\W|થી|માંથી|માં)", _I)
    canonical = {name.casefold(): name for name in names}
    return [
        (canonical.get(m.group().casefold(), m.group()), m.start(), m.end())
        for m in pattern.finditer(text)
    ]


def _only(values: Sequence[str]) -> str | None:
    unique = list(dict.fromkeys(values))
    return unique[0] if len(unique) == 1 else None


def _card_label(text: str) -> str | None:
    """Keep a named card available for clarification even when it is absent from the ledger."""
    card = _CARD.search(text)
    if card is None:
        return None
    clause = re.split(r"(?<!\d)[,.]|[;!?।]", text[: card.start()])[-1]
    label = _NAME_CUE.split(clause)[-1].strip()
    if not _ACCOUNT_LABEL.fullmatch(label):
        amounts = find_amounts(label)
        if amounts:
            label = label[amounts[-1].end :].strip()
    label = re.sub(r"^(?:the|my|a)\s+|^(?:the|my|a)$", "", label, flags=_I)
    if _ACCOUNT_LABEL.fullmatch(label) and not normalize_currency(label):
        return label[:60]
    return None


def _asset_and_liability(
    text: str, mentions: list[tuple[str, int, int]], kind: LiabilityTransfer
) -> tuple[str | None, str | None]:
    borrow = kind == "borrowing"
    prefix, suffix = (_ASSET_TO, _TO_SUFFIX) if borrow else (_ASSET_FROM, _FROM_SUFFIX)
    source_names = [
        name
        for name, start, end in mentions
        if prefix.search(text[:start]) or suffix.search(text[end:])
    ]
    source = _only(source_names)
    if not source_names and (match := _ASSET_FRAGMENT["to" if borrow else "from"].search(text)):
        phrase = match.group(1).strip()
        if not find_amounts(phrase) and not (_CARD.search(phrase) or _LOAN.search(phrase)):
            source = _LABEL_TAIL.sub("", phrase)[:60].strip()
    other = [name for name, _, _ in mentions if name != source and name not in source_names]
    target = _only(other)
    if not other and kind == "card_payment":
        target = _card_label(text)
    return source, target


def _currency(text: str, mentions: Sequence[AmountMention]) -> str | None:
    codes = [item.currency for item in mentions if item.currency]
    codes.extend(
        code
        for match in _CURRENCY.finditer(text)
        if (code := normalize_currency(match.group())) is not None
    )
    return _only(codes)


def _labelled_date(
    text: str, pattern: re.Pattern[str], dates: Sequence[re.Match[str]]
) -> tuple[int, re.Match[str]] | None:
    for label in pattern.finditer(text):
        for index, value in enumerate(dates):
            if value.start() >= label.end() and re.fullmatch(
                r"[\s:=>-]*(?:(?:on|is|by|to|from|mein|पर|ના)\s+)?",
                text[label.end() : value.start()],
                _I,
            ):
                return index, value
    return None


def _labelled_amount(
    text: str, pattern: re.Pattern[str], mentions: Sequence[AmountMention]
) -> int | None:
    for label in pattern.finditer(text):
        for index, value in enumerate(mentions):
            if value.start >= label.end() and re.fullmatch(
                r"[\s:=]*(?:(?:is|of|to)\s+)?", text[label.end() : value.start], _I
            ):
                return index
    return None


def _date_mentions(text: str) -> list[re.Match[str]]:
    marked = [item for item in find_amounts(text) if item.has_marker]
    return sorted(
        [
            match
            for match in _CALENDAR_DATE.finditer(text)
            if not any(m.start <= match.start() and match.end() <= m.end for m in marked)
        ]
        + list(_RELATIVE.finditer(text)),
        key=lambda match: match.start(),
    )


def _value(text: str, label: re.Pattern[str], rule: re.Pattern[str]) -> str | None:
    match = label.search(text)
    value = rule.match(text[match.end() :]) if match else None
    return value.group(1).strip() if value else None


def _loan_name(text: str, names: list[tuple[str, int, int]]) -> str | None:
    label = _LENDER.search(text)
    value = _LENDER_VALUE.match(text[label.end() :]) if label else None
    if label and value:
        lender_end = label.end() + value.end(1)
        names = [item for item in names if not label.end() <= item[1] < lender_end]
    return _only([name for name, _, _ in names])


def _write_fields(
    text: str,
    intent: LiabilityIntent,
    spec: LiabilitySpec,
    today: date,
    locale: str,
    name_spans: list[tuple[str, int, int]],
) -> LiabilitySpec:
    dates = _date_mentions(text)
    masked = list(text)
    for lower, upper in [(d.start(), d.end()) for d in dates] + [(a, b) for _, a, b in name_spans]:
        masked[lower:upper] = " " * (upper - lower)
    mentions = find_amounts("".join(masked))
    minimum = _labelled_amount(text, _MINIMUM, mentions)
    total = _labelled_amount(text, _TOTAL, mentions)
    if total is None:
        remaining = [index for index in range(len(mentions)) if index != minimum]
        total = remaining[0] if len(remaining) == 1 else None

    def as_date(match: re.Match[str] | None, *, due: bool = False) -> str | None:
        parsed = resolve_liability_date(match.group(), today, locale, due=due) if match else None
        return parsed.isoformat() if parsed else None

    def labelled(pattern: re.Pattern[str], *, due: bool = False) -> str | None:
        match = _labelled_date(text, pattern, dates)
        return as_date(match[1], due=due) if match else None

    main_amount = mentions[total] if total is not None else None
    if main_amount:
        spec.amount = format(main_amount.value.normalize(), "f")
    spec.currency = (main_amount.currency if main_amount else None) or _currency(
        "".join(masked), mentions
    )
    if intent == "liability_transfer":
        if len(dates) == 1:
            spec.transfer_date_text = dates[0].group()
            spec.transfer_date = as_date(dates[0])
        elif len(dates) > 1:
            spec.transfer_date_text = " ".join(match.group() for match in dates)
        return spec
    spec.due_date = labelled(_DUE, due=True)
    if intent == "record_debt_plan":
        cadences = [cadence for cadence, pattern in _CADENCES.items() if pattern.search(text)]
        spec.cadence = cadences[0] if len(cadences) == 1 else None
        spec.lender = _value(text, _LENDER, _LENDER_VALUE)
        spec.note = _value(text, _NOTE, _NOTE_VALUE)
        return spec
    spec.statement_date = labelled(_STATEMENT)
    spec.target_statement_date = labelled(_TARGET) if intent == "update_card_bill" else None
    if minimum is not None:
        spec.minimum_due = format(mentions[minimum].value.normalize(), "f")
        spec.minimum_currency = mentions[minimum].currency
    spec.period_end = labelled(_PERIOD_END)
    if period := _labelled_date(text, _PERIOD, dates):
        index, start = period
        spec.period_start = as_date(start)
        if spec.period_end is None and index + 1 < len(dates):
            end = dates[index + 1]
            if _DATE_DELIMITER.fullmatch(text[start.end() : end.start()].strip()):
                spec.period_end = as_date(end)
    return spec


def read_liability(
    text: str,
    *,
    today: date,
    locale: str,
    account_names: Sequence[str] = (),
    friend_names: Sequence[str] = (),
) -> TurnUnderstanding | None:
    """Read supported account and liability requests, leaving unstated fields for clarification."""
    text = text.strip()
    if (
        _NEGATED.search(text)
        and (_CARD.search(text) or _LOAN.search(text))
        and _PAYMENT.search(text)
    ):
        return TurnUnderstanding(intent="help")
    names = _name_mentions(text, account_names)
    friends = _name_mentions(text, friend_names)
    intent = _intent(text, friend_named=bool(friends), account_named=bool(names))
    if intent is None:
        return None
    kind: Literal["credit_card", "loan"] | None = None
    if _CARD.search(text):
        kind = "credit_card"
    elif _LOAN.search(text):
        kind = "loan"
    selected = _only([name for name, _, _ in names])
    if intent in ("account_balance", "account_position", "next_due"):
        if selected is None and not names and intent == "account_balance":
            unknown = re.search(r"\bbalance\s+(?:for|of|in)\s+(?:my\s+)?(.+?)[?.!]?$", text, _I)
            if unknown:
                selected = _LABEL_TAIL.sub("", unknown[1].strip())[:60]
            elif (short := re.search(r"\bmy\s+(.+?)\s+balance[?.!]?$", text, _I)) and short[
                1
            ].casefold() not in ("account", "bank account"):
                selected = _LABEL_TAIL.sub("", short[1].strip())[:60]
        return TurnUnderstanding(
            intent=intent,
            liability=LiabilitySpec(
                account=selected, account_kind=kind, currency=_currency(text, [])
            ),
        )
    if intent == "record_debt_plan":
        selected = _loan_name(text, names)
    spec = LiabilitySpec(account=selected, account_kind=kind)
    if intent == "liability_transfer":
        transfer_kind: LiabilityTransfer = (
            "card_payment"
            if kind == "credit_card"
            else "borrowing"
            if _BORROW.search(text)
            else "repayment"
        )
        spec.transfer_kind = transfer_kind
        spec.asset_account, spec.account = _asset_and_liability(text, names, transfer_kind)
    return TurnUnderstanding(
        intent=intent, liability=_write_fields(text, intent, spec, today, locale, names)
    )


def reconcile_liability(
    understanding: TurnUnderstanding,
    text: str,
    *,
    today: date,
    locale: str,
    account_names: Sequence[str] = (),
    friend_names: Sequence[str] = (),
) -> TurnUnderstanding:
    """Rebuild recognized liability requests using only facts grounded in the message."""
    verified = read_liability(
        text, today=today, locale=locale, account_names=account_names, friend_names=friend_names
    )
    if verified is not None:
        return verified
    if understanding.intent in _LIABILITY_INTENTS:
        from finance_core.llm.rules import classify, extract_transactions  # noqa: PLC0415

        # A mislabelled ordinary transfer still keeps its original meaning.
        ordinary = classify(text)
        if ordinary == "record_transactions" and not (
            _card_bill_topic(text) or (_LOAN.search(text) and _REPAY.search(text))
        ):
            return TurnUnderstanding(
                intent=ordinary,
                transactions=extract_transactions(text, today, locale, account_names, friend_names),
            )
        return TurnUnderstanding(intent="help")
    return understanding
