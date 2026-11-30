"""Owned chat status and clarification copy for the supported languages."""

from finance_core.users.context import AssistantLanguage

_COPY: dict[str, tuple[str, str, str]] = {
    "reading": (
        "Reading your message…",
        "Aapka message padh raha hoon…",
        "તમારો સંદેશ વાંચી રહ્યો છું…",
    ),
    "saving": ("Saving…", "Save kar raha hoon…", "સાચવી રહ્યો છું…"),
    "balances": (
        "Checking your balances…",
        "Aapke balances dekh raha hoon…",
        "તમારા બાકી હિસાબ તપાસી રહ્યો છું…",
    ),
    "summary": (
        "Adding up your transactions…",
        "Aapke transactions ka total nikal raha hoon…",
        "તમારા વ્યવહારોનો સરવાળો કરી રહ્યો છું…",
    ),
    "report": (
        "Preparing your report…",
        "Aapki report bana raha hoon…",
        "તમારો અહેવાલ તૈયાર કરી રહ્યો છું…",
    ),
    "search": (
        "Looking through your transactions…",
        "Aapke transactions dekh raha hoon…",
        "તમારા વ્યવહારો શોધી રહ્યો છું…",
    ),
    "unclear_amount": (
        "Please resend the message with the exact amount in digits, for example ₹2,50,000.",
        "Message phir bhejiye aur exact amount ankon mein likhiye, jaise ₹2,50,000.",
        "કૃપા કરીને ચોક્કસ રકમ અંકોમાં લખીને સંદેશ ફરી મોકલો, જેમ કે ₹2,50,000.",
    ),
    "saved_list": (
        "Saved {count} transactions. Details are below.",
        "{count} transactions save ho gaye. Details neeche hain.",
        "{count} વ્યવહારો સાચવ્યા. વિગતો નીચે છે.",
    ),
    "saved_one": (
        "Saved {amount}. Details are below.",
        "{amount} save ho gaya. Details neeche hain.",
        "{amount} સાચવ્યા. વિગતો નીચે છે.",
    ),
    "summary_ready": (
        "Your spending summary is below.",
        "Aapki spending summary neeche hai.",
        "તમારા ખર્ચનો સારાંશ નીચે છે.",
    ),
    "search_ready": (
        "Matching transactions are below.",
        "Matching transactions neeche hain.",
        "મેળ ખાતા વ્યવહારો નીચે છે.",
    ),
    "search_empty": (
        "I couldn't find any matching transactions.",
        "Koi matching transaction nahi mila.",
        "મેળ ખાતા કોઈ વ્યવહાર મળ્યા નથી.",
    ),
    "help": (
        "Tell me what you spent or received, or ask for your transaction history.",
        "Batayein kitna kharch hua ya kitne paise mile, ya apne transactions dikhane ko kahiye.",
        "તમે કેટલો ખર્ચ કર્યો કે કેટલી આવક થઈ તે જણાવો, અથવા તમારા વ્યવહારો બતાવવા કહો.",
    ),
    "amount_confirm": (
        "Is {amount} correct?",
        "Kya {amount} sahi hai?",
        "શું {amount} સાચી રકમ છે?",
    ),
    "amount_yes": ("Yes, that's right", "Haan, sahi hai", "હા, સાચું છે"),
    "amount_no": ("No, change it", "Nahi, badliye", "ના, બદલો"),
    "amount_question": (
        "What was the exact amount?",
        "Exact amount kitna tha?",
        "ચોક્કસ રકમ કેટલી હતી?",
    ),
    "amount_precision": (
        "{currency} allows at most {places} decimal places. What was the exact amount?",
        "{currency} mein zyada se zyada {places} decimal places ho sakti hain. Exact amount kitna tha?",
        "{currency} માટે દશાંશ પછી વધુમાં વધુ {places} અંક ચાલે છે. ચોક્કસ રકમ કેટલી હતી?",
    ),
    "category_question": (
        "Which category fits this entry?",
        "Is entry ke liye kaunsi category sahi hai?",
        "આ નોંધ માટે કઈ શ્રેણી યોગ્ય છે?",
    ),
    "date_question": (
        "Which date did this happen?",
        "Yeh kis tareekh ko hua?",
        "આ કઈ તારીખે થયું હતું?",
    ),
    "currency_question": (
        "Which currency was this in?",
        "Yeh kis currency mein tha?",
        "આ કયા ચલણમાં હતું?",
    ),
    "type_question": (
        "Did you spend or receive this amount?",
        "Yeh amount aapne kharch kiya ya receive kiya?",
        "તમે આ રકમ ખર્ચી કે મેળવી?",
    ),
    "expense": ("Expense", "Kharcha", "ખર્ચ"),
    "income": ("Income", "Aamdani", "આવક"),
    "report_ready": (
        "Your {currency} report for {start} to {end} is below.",
        "{start} se {end} tak ki {currency} report neeche hai.",
        "{start} થી {end} સુધીનો {currency} અહેવાલ નીચે છે.",
    ),
}


def chat_copy(language: AssistantLanguage, key: str) -> str:
    """Select copy without involving the model or changing user data."""
    return _COPY[key][{"english": 0, "hinglish": 1, "gujarati": 2}[language]]


_ERROR_COPY: dict[str, tuple[str, str]] = {
    "cancelled": ("Theek hai, entry save nahi hogi.", "ઠીક છે, આ નોંધ સાચવવામાં આવશે નહીં."),
    "gave_up": (
        "Entry poori nahi ho paayi. Dobara try karein ya Transactions page se add karein.",
        "નોંધ પૂરી થઈ શકી નહીં. ફરી પ્રયાસ કરો અથવા Transactions પાનેથી ઉમેરો.",
    ),
    "nothing_to_record": (
        "Amount nahi mila. Batayein kitna aur kis cheez ke liye tha.",
        "રકમ મળી નહીં. કેટલી રકમ હતી અને શેના માટે હતી તે જણાવો.",
    ),
    "llm_unavailable": (
        "Abhi chat mein dikkat hai. Transactions page se entry add kar sakte hain.",
        "અત્યારે ચેટમાં મુશ્કેલી છે. તમે Transactions પાનેથી નોંધ ઉમેરી શકો છો.",
    ),
    "transfer_currency_mismatch": (
        "Transfer ke liye dono accounts aur amount ki currency ek honi chahiye.",
        "ટ્રાન્સફર માટે બંને ખાતાં અને રકમનું ચલણ એક જ હોવું જોઈએ.",
    ),
    "account_limit": (
        "Active accounts ki limit poori ho gayi. Koi unused account archive karke dobara try karein.",
        "સક્રિય ખાતાંની મર્યાદા પૂરી થઈ છે. વપરાશમાં ન હોય એવું ખાતું આર્કાઇવ કરીને ફરી પ્રયાસ કરો.",
    ),
    "save_failed": (
        "Entry save karte waqt kuch badal gaya. Kripya dobara try karein.",
        "નોંધ સાચવતી વખતે કંઈક બદલાયું. કૃપા કરીને ફરી પ્રયાસ કરો.",
    ),
}


def chat_error(language: AssistantLanguage, outcome: str, english: str) -> str:
    """Translate fixed errors while retaining the English copy for other outcomes."""
    translations = _ERROR_COPY.get(outcome)
    if language == "english" or translations is None:
        return english
    return translations[0 if language == "hinglish" else 1]
