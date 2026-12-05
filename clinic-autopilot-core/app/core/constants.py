"""Shared constants for multi-language support."""

SUPPORTED_LANGUAGES = {
    "en": {"name": "English", "flag": "🇺🇸", "speech_code": "en-IN"},
    "hi": {"name": "Hindi", "flag": "🇮🇳", "speech_code": "hi-IN"},
    "ta": {"name": "Tamil", "flag": "🇮🇳", "speech_code": "ta-IN"},
    "te": {"name": "Telugu", "flag": "🇮🇳", "speech_code": "te-IN"},
    "mr": {"name": "Marathi", "flag": "🇮🇳", "speech_code": "mr-IN"},
    "gu": {"name": "Gujarati", "flag": "🇮🇳", "speech_code": "gu-IN"},
    "bn": {"name": "Bengali", "flag": "🇧🇩", "speech_code": "bn-IN"},
    "kn": {"name": "Kannada", "flag": "🇮🇳", "speech_code": "kn-IN"},
    "ml": {"name": "Malayalam", "flag": "🇮🇳", "speech_code": "ml-IN"}
}

TRANSLATIONS = {
    "en": {
        "good_morning": "Good morning, Dr.",
        "agent_active": "🤖 Agent Active",
        "today_schedule": "Today's Schedule",
        "agent_updates": "Agent Updates",
        "quick_stats": "Quick Stats",
        "agent_actions": "Agent Actions",
        "voice_command": "Voice Command",
        "voice_hint": "Click or hold to speak: \"Block tomorrow\", \"Move 10am to 2pm\", \"How's today?\"",
        "listening": "🎙️ Listening... Speak now",
        "processing": "⏳ Processing...",
        "agent_handling": "Agent has everything under control. You focus on patients. 😊",
        "no_appointments": "No appointments today. Enjoy your day! 😊",
        "appointments": "appointments",
        "confirmed": "Confirmed",
        "waitlist": "Waitlist",
        "completed": "Completed",
        "revenue": "Revenue",
        "new_patients": "New Patients",
        "waitlist_offers": "Waitlist Offers"
    },
    "hi": {
        "good_morning": "सुप्रभात, डॉ.",
        "agent_active": "🤖 एजेंट सक्रिय",
        "today_schedule": "आज का शेड्यूल",
        "agent_updates": "एजेंट अपडेट्स",
        "quick_stats": "त्वरित आँकड़े",
        "agent_actions": "एजेंट कार्य",
        "voice_command": "आवाज कमांड",
        "voice_hint": "क्लिक करें या दबाए रखें: \"कल ब्लॉक करें\", \"10 बजे को 2 बजे करें\", \"आज कैसा है?\"",
        "listening": "🎙️ सुन रहा हूँ... बोलें",
        "processing": "⏳ प्रोसेसिंग...",
        "agent_handling": "एजेंट सब संभाल रहा है। आप मरीज़ों पर ध्यान दें। 😊",
        "no_appointments": "आज कोई अपॉइंटमेंट नहीं। आनंद लें! 😊",
        "appointments": "अपॉइंटमेंट्स",
        "confirmed": "पुष्टि",
        "waitlist": "वेटलिस्ट",
        "completed": "पूर्ण",
        "revenue": "राजस्व",
        "new_patients": "नए मरीज़",
        "waitlist_offers": "वेटलिस्ट ऑफर"
    },
    "ta": {
        "good_morning": "காலை வணக்கம், டாக்டர்.",
        "agent_active": "🤖 எஜண்ட் செயலில் உள்ளது",
        "today_schedule": "இன்றைய திட்டம்",
        "agent_updates": "எஜண்ட் புதுப்பிப்புகள்",
        "quick_stats": "விரைவு புள்ளிவிவரங்கள்",
        "agent_actions": "எஜண்ட் செயல்கள்",
        "voice_command": "குரல் கட்டளை",
        "voice_hint": "அமர்த்துங்கள் அல்லது தட்டவும்: \"நாளை பிளாக் செய்\", \"10 மணியை 2 மணிக்கு மாற்று\", \"இன்று எப்படி?\"",
        "listening": "🎙️ கேட்டு கொள்ளுகிறேன்... பேசுங்கள்",
        "processing": "⏳ செயலாக்குகிறது...",
        "agent_handling": "எஜண்ட் அனைத்தையும் கையாள்கிறது. நீங்கள் நோயாளிகளில் கவனம் செலுத்துங்கள். 😊",
        "no_appointments": "இன்று எந்த நியமனங்களும் இல்லை. உங்கள் நாளை ஆனந்திக்கவும்! 😊",
        "appointments": "நியமனங்கள்",
        "confirmed": "உறுதிப்படுத்தப்பட்டது",
        "waitlist": "காத்திருப்பு பட்டியல்",
        "completed": "முடித்தது",
        "revenue": "வருமானம்",
        "new_patients": "புதிய நோயாளிகள்",
        "waitlist_offers": "காத்திருப்பு பட்டியல் ஒத்திய வeger"
    }
}

FOLLOWUP_TEMPLATES = {
    "en": {
        "greeting": "👋 Hello {name},\n\nThis is *{clinic}* checking in after your visit with *{doctor}* on *{date}*.\n\nHow are you feeling today? Please reply with a rating from *1 to 5*:\n• *5* - Feeling great / Fully recovered\n• *4* - Much better\n• *3* - About the same\n• *1-2* - Still unwell / Need a follow-up\n\nYour feedback helps us improve! 🙏",
        "reminder": "👋 Hi {name}, just checking in — how are you feeling after your visit with *{doctor}* on *{date}*? Please reply *1-5* so we know how you're doing. 🙏",
        "thank_you_negative": "Thank you for sharing your feedback, {name}.\n\nI've noted your rating of {score}/5 and our team will follow up with you personally to address any concerns.\n\nIf you'd like to speak with someone now, reply *'Speak to staff'*.",
        "thank_you_positive_with_review": "Thank you for the {score}-star rating, {name}! 😊\n\nWe'd love for you to share your experience publicly. It helps other patients find quality care.\n\n👉 Leave a Google Review: {review_url}\n\n(No pressure — only if you'd like to!)",
        "thank_you_positive_no_review": "Thank you for your feedback, {name}.\n\nIf you need a follow-up appointment or have any questions, just reply *'Speak to staff'* anytime.",
        "thank_you_after_review": "Thank you for leaving a review, {name}! 🌟 Your feedback helps other patients find great care. We truly appreciate it! 🙏",
        "reminder_subject": "Quick check-in: How are you feeling?"
    },
    "hi": {
        "greeting": "👋 नमस्ते {name},\n\nयह *{clinic}* की तरफ से *{doctor}* के साथ *{date}* की मुलाकात के बाद हाल-चाल जानने के लिए संदेश है।\n\nआज आप कैसा महसूस कर रहे हैं? कृपया *1 से 5* तक रेटिंग दें:\n• *5* - बहुत अच्छा / पूरी तरह ठीक\n• *4* - काफी बेहतर\n• *3* - वैसा ही\n• *1-2* - अभी भी ठीक नहीं / फॉलो-अप चाहिए\n\nआपका फीडबैक हमें बेहतर बनाने में मदद करता है! 🙏",
        "reminder": "👋 नमस्ते {name}, बस पूछ रहे हैं — *{doctor}* के साथ *{date}* की मुलाकात के बाद आप कैसे हैं? कृपया *1-5* रिप्लाई करें। 🙏",
        "thank_you_negative": "आपका फीडबैक देने के लिए धन्यवाद, {name}।\n\nमैंने आपकी {score}/5 रेटिंग नोट कर ली है और हमारी टीम आपसे व्यक्तिगत रूप से संपर्क करेगी।\n\nअगर अभी किसी से बात करना चाहते हैं, तो *'Speak to staff'* रिप्लाई करें।",
        "thank_you_positive_with_review": "आपके {score}-स्टार रेटिंग के लिए धन्यवाद, {name}! 😊\n\nहम चाहते हैं कि आप अपना अनुभव सार्वजनिक रूप से साझा करें। इससे दूसरे मरीजों को अच्छी देखभाल ढूंढने में मदद मिलती है।\n\n👉 Google Review दें: {review_url}\n\n(कोई दबाव नहीं — सिर्फ अगर आप चाहें!)",
        "thank_you_positive_no_review": "आपके फीडबैक के लिए धन्यवाद, {name}।\n\nअगर फॉलो-अप अपॉइंटमेंट चाहिए या कोई सवाल हो, तो कभी भी *'Speak to staff'* रिप्लाई करें।",
        "thank_you_after_review": "रिव्यू छोड़ने के लिए धन्यवाद, {name}! 🌟 आपका फीडबैक दूसरे मरीजों को अच्छी देखभाल ढूंढने में मदद करता है। दिल से धन्यवाद! 🙏",
        "reminder_subject": "क्विक चेक-इन: आप कैसे हैं?"
    },
    "ta": {
        "greeting": "👋 வணக்கம் {name},\n\n*{clinic}* இன் பக்கம் *{doctor}* உடன் *{date}* சந்திப்புக்கு பின் உங்கள் ஆரோக்கியம் விசேஷிப்பதற்காக இந்த செய்தி.\n\nஇன்று நீங்கள் எப்படி உணர்கிறீர்கள்? *1 முதல் 5* வரை மதிப்பெண்ணை தெரிவியுங்கள்:\n• *5* - மிக நன்றாக / முழுமையாக விறotti விட்டு\n• *4* - மிகவும் நல்லது\n• *3* - அதேபோல்\n• *1-2* - இன்னும் நல் அல்ல / பின்தொடர்வு தேவை\n\nஉங்கள் கருத்து எங்களுக்கு மேம்பாட்டுக்குத் துணை! 🙏",
        "reminder": "👋 வணக்கம் {name}, *{doctor}* உடன் *{date}* சந்திப்புக்குப் பின் நீங்கள் எப்படி இருக்கிறீர்கள்? *1-5* Zwischen reply செய்யுங்கள். 🙏",
        "thank_you_negative": "உங்கள் கருத்து பகிர்ந்ததற்கு நன்றி, {name}.\n\nஉங்கள் {score}/5 மதிப்பெண்ணை நாங்கள் குறிப்பிட்டுள்ளோம், எங்கள் தBarcelona_india_திரும்ப மீண்டும் தொடர்பு கொள்வோம்.\n\nஇப்போது வேறு யாரோடு பேச விரும்பினால், *'Speak to staff'* என்று பதிலளிக்கவும்.",
        "thank_you_positive_with_review": "உங்கள் {score}-நட்சத்திர மதிப்பெண்ணுக்கு நன்றி, {name}! 😊\n\nஉங்கள் அனுபவத்தை பொதுவாக பகிர்ந்து கொள்ள வேண்டுகிறோம். இது மற்ற நோயாளிகளுக்கு நல்ல பராமரிப்பைக் கண்டுபிடிப்பதில் உதவும்.\n\n👉 Google Review கொடுக்க: {review_url}\n\n(ஏதே அனжения இல்லை — நீங்கள் விரும்பினால் மட்டும்!)",
        "thank_you_positive_no_review": "உங்கள் கருத்துக்கு நன்றி, {name}.\n\nதொடர்தொடர் நியமனம் அல்லது கேள்விகள் இருப்பின், எப்போதும் *'Speak to staff'* என்று பதிலளிக்கவும்.",
        "thank_you_after_review": "ரிவ்யூ விட்டதற்கு நன்றி, {name}! 🌟 உங்கள் கருத்து பிற நோயாளிகளுக்கு நல்ல பராமரிப்பைக் கண்டுபிடிப்பதில் உதவுகிறது. மனதில் இருந்து நன்றி! 🙏",
        "reminder_subject": "விரைவு چেক-ਇன்: நீங்கள் எப்படி இருக்கிறீர்கள்?"
    }
}