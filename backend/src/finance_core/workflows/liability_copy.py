"""Owned bill and plan questions, confirmation copy, and field labels."""

from finance_core.users.context import AssistantLanguage

CADENCES = ("weekly", "fortnightly", "monthly", "quarterly", "yearly")
CANCEL_WORDS = frozenset({
    "cancel", "stop", "never mind", "forget it", "don't save", "cancel karo",
    "save mat karo", "रद्द करो", "રદ કરો", "બંધ કરો", "સાચવશો નહીં",
})  # fmt: skip

_LANGUAGE_INDEX: dict[AssistantLanguage, int] = {"english": 0, "hinglish": 1, "gujarati": 2}
_COPY = {
    "no_loan": (
        "Add a loan account in Accounts before setting up a repayment plan.",
        "Repayment plan set karne se pehle Accounts mein loan account jodein.",
        "ચુકવણીની યોજના બનાવતાં પહેલાં Accounts માં લોન ખાતું ઉમેરો.",
    ),
    "no_card": (
        "Add a credit card account in Accounts before recording a bill.",
        "Bill record karne se pehle Accounts mein credit card account jodein.",
        "બિલ નોંધતાં પહેલાં Accounts માં ક્રેડિટ કાર્ડ ખાતું ઉમેરો.",
    ),
    "choose_loan": (
        "Which loan account is this plan for?",
        "Yeh plan kis loan account ke liye hai?",
        "આ યોજના કયા લોન ખાતા માટે છે?",
    ),
    "choose_card": (
        "Which credit card is this bill for?",
        "Yeh bill kis credit card ka hai?",
        "આ બિલ કયા ક્રેડિટ કાર્ડનું છે?",
    ),
    "no_bill": (
        "I couldn't find a bill to update for that card.",
        "Is card par update karne ke liye bill nahi mila.",
        "આ કાર્ડમાં સુધારવા માટે કોઈ બિલ મળ્યું નહીં.",
    ),
    "choose_bill": (
        "Which statement do you want to update?",
        "Kaunsa statement update karna hai?",
        "તમારે કયું સ્ટેટમેન્ટ સુધારવું છે?",
    ),
    "total": (
        "What is the exact bill total in {currency}?",
        "Bill ka exact total {currency} mein kitna hai?",
        "બિલની ચોક્કસ કુલ રકમ {currency} માં કેટલી છે?",
    ),
    "minimum": (
        "What is the minimum due in {currency}? You can skip it.",
        "Minimum due {currency} mein kitna hai? Isse skip kar sakte hain.",
        "ન્યૂનતમ બાકી રકમ {currency} માં કેટલી છે? તમે આ છોડી શકો છો.",
    ),
    "installment": (
        "What is the exact installment in {currency}? You can skip it.",
        "Installment {currency} mein kitni hai? Isse skip kar sakte hain.",
        "ચોક્કસ હપ્તો {currency} માં કેટલો છે? તમે આ છોડી શકો છો.",
    ),
    "lender": (
        "Who is the lender for this loan?",
        "Is loan ka lender kaun hai?",
        "આ લોન કોણે આપી છે?",
    ),
    "cadence": (
        "How often is a payment due?",
        "Payment kitni baar due hota hai?",
        "ચુકવણી કેટલી વાર કરવાની છે?",
    ),
    "next_due": (
        "When is the next payment due?",
        "Agla payment kis tareekh ko due hai?",
        "આગામી ચુકવણી કઈ તારીખે કરવાની છે?",
    ),
    "period_start": (
        "When did the statement period start?",
        "Statement period kis tareekh ko shuru hua?",
        "સ્ટેટમેન્ટનો સમયગાળો કઈ તારીખે શરૂ થયો?",
    ),
    "period_end": (
        "When did the statement period end?",
        "Statement period kis tareekh ko khatam hua?",
        "સ્ટેટમેન્ટનો સમયગાળો કઈ તારીખે પૂરો થયો?",
    ),
    "period_order": (
        "Choose a period end on or after the start date.",
        "Period end ke liye shuru ki tareekh ya uske baad ki tareekh chunein.",
        "સમયગાળાનો અંત શરૂઆતની તારીખે કે તેના પછી પસંદ કરો.",
    ),
    "statement": (
        "What is the statement date?",
        "Statement ki tareekh kya hai?",
        "સ્ટેટમેન્ટની તારીખ કઈ છે?",
    ),
    "statement_order": (
        "Choose a statement date on or after the period end.",
        "Statement ke liye period khatam hone ki tareekh ya uske baad ki tareekh chunein.",
        "સ્ટેટમેન્ટની તારીખ સમયગાળાના અંતે કે તેના પછી પસંદ કરો.",
    ),
    "bill_due": (
        "When is the bill due?",
        "Bill kis tareekh ko due hai?",
        "બિલ કઈ તારીખે ચૂકવવાનું છે?",
    ),
    "due_order": (
        "Choose a due date on or after the statement date.",
        "Due date statement ki tareekh ya uske baad ki chunein.",
        "બાકી ચુકવણીની તારીખ સ્ટેટમેન્ટની તારીખે કે તેના પછી પસંદ કરો.",
    ),
    "weekly": ("Weekly", "Har hafte", "દર અઠવાડિયે"),
    "fortnightly": ("Every two weeks", "Har do hafte", "દર બે અઠવાડિયે"),
    "monthly": ("Monthly", "Har mahine", "દર મહિને"),
    "quarterly": ("Quarterly", "Har teen mahine", "દર ત્રણ મહિને"),
    "yearly": ("Yearly", "Har saal", "દર વર્ષે"),
    "none": ("None", "Koi nahi", "કોઈ નહીં"),
    "save": ("Save", "Save karein", "સાચવો"),
    "cancel": ("Cancel", "Radd karein", "રદ કરો"),
    "note": ("Note {note}", "Note {note}", "નોંધ {note}"),
    "bill_create": (
        "Save the {account} bill for {start} through {end}? Statement {statement}, "
        "total {amount}, minimum {minimum}, due {due}.",
        "{account} ka {start} se {end} ka bill save karein? Statement {statement}, "
        "total {amount}, minimum {minimum}, due date {due}.",
        "{account} નું {start} થી {end} સુધીનું બિલ સાચવવું? સ્ટેટમેન્ટ {statement}, "
        "કુલ {amount}, ન્યૂનતમ {minimum}, ચુકવણી તારીખ {due}.",
    ),
    "bill_update": (
        "Update the {account} bill dated {previous_statement} to cover {start} through {end}? Statement {statement}, "
        "total {amount}, minimum {minimum}, due {due}.",
        "{account} ka {previous_statement} wala bill {start} se {end} ke liye update karein? Statement {statement}, "
        "total {amount}, minimum {minimum}, due date {due}.",
        "{account} નું {previous_statement} તારીખનું બિલ {start} થી {end} સુધી સુધારવું? સ્ટેટમેન્ટ {statement}, "
        "કુલ {amount}, ન્યૂનતમ {minimum}, ચુકવણી તારીખ {due}.",
    ),
    "plan_create": (
        "Save this plan for {account}? Lender {lender}, installment {amount}, "
        "schedule {cadence}, next due {due}.",
        "{account} ka plan save karein? Lender {lender}, installment {amount}, "
        "schedule {cadence}, agli due date {due}.",
        "{account} માટે આ યોજના સાચવવી? ધિરાણકર્તા {lender}, હપ્તો {amount}, "
        "સમયપત્રક {cadence}, આગામી ચુકવણી {due}.",
    ),
    "plan_update": (
        "Update the plan for {account}? Lender {lender}, installment {amount}, "
        "schedule {cadence}, next due {due}.",
        "{account} ka plan update karein? Lender {lender}, installment {amount}, "
        "schedule {cadence}, agli due date {due}.",
        "{account} ની યોજના સુધારવી? ધિરાણકર્તા {lender}, હપ્તો {amount}, "
        "સમયપત્રક {cadence}, આગામી ચુકવણી {due}.",
    ),
    "overlap": (
        "This card already has a bill for that statement date or period. Open Accounts to review it.",
        "Is card par is statement tareekh ya period ka bill pehle se hai. Use Accounts mein dekhein.",
        "આ કાર્ડમાં આ સ્ટેટમેન્ટ તારીખ કે સમયગાળા માટે બિલ પહેલેથી છે. Accounts માં તપાસો.",
    ),
    "stale": (
        "The account or obligation has changed. Open Accounts to review it, then try again.",
        "Account ya obligation badal gaya hai. Accounts mein dekh kar phir try karein.",
        "ખાતું અથવા બાકી ચુકવણી બદલાઈ છે. Accounts માં તપાસીને ફરી પ્રયત્ન કરો.",
    ),
    "failed": (
        "I couldn't save those details. Review them in Accounts or send the request again.",
        "Yeh details save nahi hui. Accounts mein dekhein ya request phir bhejein.",
        "આ વિગતો સાચવી શકી નથી. Accounts માં તપાસો અથવા વિનંતી ફરી મોકલો.",
    ),
}


def liability_copy(language: AssistantLanguage, key: str, **values: str) -> str:
    return _COPY[key][_LANGUAGE_INDEX[language]].format(**values)
