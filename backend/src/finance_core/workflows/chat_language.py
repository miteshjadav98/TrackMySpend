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
    "invalid_report_period": (
        "That date range is invalid. Choose a start date and an end date up to five years later.",
        "Yeh date range sahi nahi hai. Shuru aur aakhri tareekh ke beech zyada se zyada paanch saal rakhein.",
        "આ તારીખો માન્ય નથી. શરૂઆત અને અંતની તારીખ વચ્ચે વધુમાં વધુ પાંચ વર્ષ રાખો.",
    ),
    "report_ready": (
        "Your {currency} report for {start} to {end} is below.",
        "{start} se {end} tak ki {currency} report neeche hai.",
        "{start} થી {end} સુધીનો {currency} અહેવાલ નીચે છે.",
    ),
}


def chat_copy(language: AssistantLanguage, key: str) -> str:
    """Select copy without involving the model or changing user data."""
    return _COPY[key][{"english": 0, "hinglish": 1, "gujarati": 2}[language]]


_COPY.update(
    {
        "which_friend": (
            "Which {name} do you mean?",
            "Aap kis {name} ki baat kar rahe hain?",
            "તમે કયા {name}ની વાત કરો છો?",
        ),
        "add_friend": (
            "Add {name} as a new friend?",
            "Kya {name} ko naya friend bana kar add karoon?",
            "શું {name}ને નવા મિત્ર તરીકે ઉમેરું?",
        ),
        "confirm_friend": ("Yes, add {name}", "Haan, {name} ko add karein", "હા, {name}ને ઉમેરો"),
        "payer_question": (
            "A bill {name} paid can only be split between you and the friend who paid. What should I do?",
            "{name} ka bill sirf aap dono ke beech baant sakte hain. Kya karoon?",
            "{name}એ ચૂકવેલું બિલ ફક્ત તમારા બંને વચ્ચે વહેંચી શકાય છે. શું કરું?",
        ),
        "payer_self": (
            "I paid it, split with everyone",
            "Maine pay kiya, sab mein baantein",
            "મેં ચૂકવ્યું, બધા વચ્ચે વહેંચો",
        ),
        "payer_only": (
            "Split only between me and {name}",
            "Sirf mere aur {name} ke beech baantein",
            "ફક્ત મારા અને {name} વચ્ચે વહેંચો",
        ),
        "split_question": (
            "What did each of you have?",
            "Har kisi ka hissa kitna tha?",
            "દરેકનો હિસ્સો કેટલો હતો?",
        ),
        "split_mismatch": (
            "Those add up to {shown}, but the total is {total}. What did each of you have?",
            "Inka jod {shown} hai, jabki total {total} hai. Har kisi ka hissa kitna tha?",
            "આ હિસ્સાઓનો સરવાળો {shown} છે, જ્યારે કુલ {total} છે. દરેકનો હિસ્સો કેટલો હતો?",
        ),
        "split_equal": ("Split it equally", "Barabar baantein", "સરખા ભાગે વહેંચો"),
        "split_example": (
            "e.g. I had 400, {name} 600",
            "Jaise mera 400, {name} ka 600",
            "જેમ કે મારો 400, {name}નો 600",
        ),
        "same_account": (
            "The money can't go to the account it came from.",
            "Dono accounts alag hone chahiye.",
            "બંને ખાતાં અલગ હોવા જોઈએ.",
        ),
        "unknown_account": (
            "I couldn't tell which of your accounts “{name}” is.",
            "“{name}” aapke kis account ka naam hai, yeh clear nahi hai.",
            "“{name}” તમારું કયું ખાતું છે તે સમજાયું નહીં.",
        ),
        "source_account": (
            "Which account did {amount} come from?",
            "{amount} kis account se aaye?",
            "{amount} કયા ખાતામાંથી આવ્યા?",
        ),
        "target_account": (
            "Which account did {amount} go to?",
            "{amount} kis account mein gaye?",
            "{amount} કયા ખાતામાં ગયા?",
        ),
        "the_money": ("the money", "paise", "પૈસા"),
        "account_example": (
            "Or type a new account name",
            "Ya naye account ka naam likhein",
            "અથવા નવા ખાતાનું નામ લખો",
        ),
        "shared_saved": (
            "Saved {amount} shared expense.",
            "{amount} ka shared kharcha save ho gaya.",
            "{amount}નો વહેંચાયેલો ખર્ચ સાચવ્યો.",
        ),
        "shares": (
            "{name} paid. Shares: {shares}.",
            "{name} ne pay kiya. Hisse: {shares}.",
            "{name}એ ચૂકવ્યું. હિસ્સા: {shares}.",
        ),
        "you": ("You", "Aap", "તમે"),
        "added_friends": (
            "I added {names} to your friends.",
            "{names} ko aapke friends mein add kiya.",
            "{names}ને તમારા મિત્રોમાં ઉમેર્યા.",
        ),
        "saved_without_account": (
            "I couldn't match {names} to one of your accounts, so I saved it without an account.",
            "{names} aapke kisi account se match nahi hua, isliye bina account ke save kiya.",
            "{names} તમારા કોઈ ખાતા સાથે મેળ ખાતું નથી, તેથી ખાતા વિના સાચવ્યું.",
        ),
        "abandoned": (
            "I set aside the earlier unfinished entry.",
            "Pehle ki adhuri entry alag rakh di.",
            "પહેલાની અધૂરી નોંધ બાજુએ રાખી.",
        ),
        "merchant_rule": (
            "Filed under {category}, as before for {merchant}.",
            "{merchant} ke liye pehle ki tarah {category} mein rakha.",
            "{merchant} માટે અગાઉની જેમ {category} હેઠળ મૂક્યું.",
        ),
        "friend_owes": (
            "{name} owes you {amount}.",
            "{name} se aapko {amount} lene hain.",
            "{name} પાસેથી તમારે {amount} લેવાના છે.",
        ),
        "you_owe": (
            "You owe {name} {amount}.",
            "Aapko {name} ko {amount} dene hain.",
            "તમારે {name}ને {amount} આપવાના છે.",
        ),
        "settled": (
            "You and {name} are settled up.",
            "Aapka aur {name} ka hisaab barabar hai.",
            "{name} સાથે તમારો હિસાબ સરભર છે.",
        ),
        "all_settled": (
            "Nobody owes anything: you are settled up with everyone.",
            "Sabke saath hisaab barabar hai.",
            "બધા સાથે તમારો હિસાબ સરભર છે.",
        ),
        "friend_paid": (
            "Recorded: {name} paid you {amount}.",
            "Record kiya: {name} ne aapko {amount} diye.",
            "નોંધ્યું: {name}એ તમને {amount} ચૂકવ્યા.",
        ),
        "you_paid": (
            "Recorded: you paid {name} {amount}.",
            "Record kiya: aapne {name} ko {amount} diye.",
            "નોંધ્યું: તમે {name}ને {amount} ચૂકવ્યા.",
        ),
        "settlement_account": ("Account: {name}.", "Account: {name}.", "ખાતું: {name}."),
        "settlement_exceeded": (
            "The payment exceeded what was owed, reversing the balance.",
            "Payment baaki rakam se zyada tha, isliye hisaab ulat gaya.",
            "ચુકવણી બાકી રકમ કરતાં વધારે હતી, એટલે બાકી હિસાબની દિશા બદલાઈ.",
        ),
        "unknown_friend": (
            "I couldn't find {name}. Add them on the Friends page.",
            "{name} nahi mile. Friends page par add karein.",
            "{name} મળ્યા નહીં. તેમને Friends પાનેથી ઉમેરો.",
        ),
        "friend_choices": (
            "Which one do you mean: {names}?",
            "Inmein se kaun: {names}?",
            "આમાંથી કોની વાત કરો છો: {names}?",
        ),
        "settlement_direction": (
            "Did they pay you, or did you pay them?",
            "Unhone aapko pay kiya ya aapne unhe?",
            "તેમણે તમને ચૂકવ્યું કે તમે તેમને ચૂકવ્યું?",
        ),
        "settlement_friend": (
            "Which friend was that?",
            "Yeh kaunse friend the?",
            "આ કયા મિત્ર હતા?",
        ),
    }
)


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
