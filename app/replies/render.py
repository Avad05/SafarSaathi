"""Fixed replies in three languages, filled in by code. No LLM writes any of this."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from app.replies.markup import bold, italic, link
from app.sessions.reminders import Leaving, Reminder
from app.stops.resolver import Stations
from app.stops.services import Service
from app.transit.alerts import Alert
from app.transit.buses import Bus
from app.transit.mixed import Mixed
from app.transit.otp import Departure, Journey, Ride
from app.transit.railradar import Status

TEXT = {
    "en": {
        "hour": "1 h {n} min",
        "al_line": "not running",
        "al_closed": "{x} closed",
        "al_delays": "delays",
        "al_changed": "service changes",
        "al_notice": "notice",
        "al_normal": "running normally again",
        "al_from": "from {t}",
        "al_post": "Their post",
        "al_via": "via {x}",
        "metro_all": "Metro",
        "no_alerts": "No closures or delays announced for {x} that I know of.",
        "no_alerts_all": "No metro closures or delays announced that I know of.",
        "no_notices_short": "No closures or delays announced on the metro that I know of.",
        "alerts_down": "I can't check metro notices right now.",
        "no_source": "I don't get notices for {x}.",
        "their_posts": "I may not get every notice. The operators' own posts: {x}",
        "ask_trip": 'For local trains and buses I get no notices. Ask me about your trip, such as "Kurla to Vashi", and I\'ll check for live delays.',
        "old_reminder": "That reminder was already sent or cancelled.",
        "btn_remind": "⏰ Remind me",
        "btn_cancel": "❌ Cancel reminder",
        "remind_set": "Reminder set for {t}",
        "remind_before": "I'll message you {n} min before it leaves.",
        "remind_door": "I'll message you {n} min before you need to set off, at {t}.",
        "remind_now_set": "I'll message you when it leaves.",
        "leaves_in": "Leaves in {n} min",
        "set_off_in": "Set off in {n} min",
        "leaves_now": "Leaves now",
        "missed": "Sorry, this reminder is late. It has probably left.",
        "train_cancelled": "Cancelled. Ask me for the next one.",
        "leaves_live": "live: leaves {t}",
        "no_reminders": "You have no reminders.",
        "your_reminders": "Your reminders",
        "reminder_off": "Reminder cancelled.",
        "too_soon": "The {t} is too soon for that reminder: you need to set off in {n} min.",
        "too_many": 'You already have {n} reminders. Cancel one first: say "my reminders".',
        "nearest_time": "I found none at {asked}. The nearest is the {t}.",
        "none_then": "I found none around {asked}. The nearest is the {t}, so I didn't set a reminder.",
        "metro_often": "The metro runs every {n} min, so you don't need a reminder for the next one. For later, tell me the time.",
        "btn_auto": "🛺 With an auto",
        "with_auto": "With an auto instead of the bus, you reach at about {t}.",
        "with_auto_leave": "With an auto instead of the bus, you can leave at {t}.",
        "mixed_note": "Bus times are estimates, and buses not marked live may not come. Be a few minutes early.",
        "no_direct_short": "No direct bus, so this uses a train or metro too.",
        "near_live": "Times with nothing beside them are as per timetable.",
        "on_time_short": "on time",
        "early_short": "{n} min early",
        "live_short": "live",
        "tap_place": "Tap a place to see it on the map.",
        "directions": "Directions",
        "kind_train": "Train station",
        "kind_metro": "Metro station",
        "kind_bus": "Bus stop",
        "on_foot": "{t} walk",
        "btn_services": "🏥 Hospital, police",
        "late_short": "{n} min late",
        "emergency": "Emergency: call 112. Ambulance: 108",
        "has_ward": "emergency ward",
        "from_map": "From OpenStreetMap, which misses some places. Distances are estimates.",
        "more_on_maps": "See more on Google Maps",
        "no_service": "I found none within 5 km on our map.",
        "hospital": "Hospital",
        "police": "Police station",
        "fire_station": "Fire station",
        "pharmacy": "Pharmacy",
        "toilet": "Public toilet",
        "atm": "ATM",
        "petrol": "Petrol pump",
        "all": "hospital or police",
        "every": "every {n} min",
        "access_pin": "The location you sent is about {far} from {station}, so allow about {t}.",
        "near_you": "Near you",
        "near": "Near {x}",
        "by_auto": "{far}, about {t} by auto",
        "no_more": "No departures in the next few hours.",
        "where_to": 'Where do you want to go? Send a place, such as "Dadar".',
        "share": "Share your location and I will show what is near you: tap 📎, then Location. Or send a place name.",
        "nothing_near": "I know no station or bus stop near there. I cover Mumbai, Thane, Navi Mumbai and the suburban train lines.",
        "access": "{x} is about {far} from {station}, so allow about {t}.",
        "too_near": "{a} and {b} are close together, so there is no train to take. Walk, or take a bus or an auto.",
        "metres": "{n} m",
        "km": "{n} km",
        "via": "via {x}",
        "via_later": "Going via {x} gets you there {t} later.",
        "via_same": "Both ways get you there at the same time.",
        "via_leave": "Going via {x}, you need to leave {t} earlier.",
        "via_best": "The fastest way I found already goes via {x}.",
        "no_via": "I found no way via {x} around that time. This is the best way without it.",
        "via_bus": "I can only look for direct buses, not ones via {x}.",
        "unknown_via": 'I couldn\'t find a station called "{name}" to go through. Try again, such as "via Thane".',
        "option": "Option {n}",
        "leave": "Leave {a}, reach {b}",
        "get_off": "Get off at {x}, {t}",
        "walk": "Walk {n} min to {x}",
        "later": "Same route, later",
        "earlier": "Same route, earlier",
        "change": "1 change",
        "changes": "{n} changes",
        "line_towards": "{line} towards {x}",
        "fastest": "Fastest: {x}",
        "first": "Arrives first: {x}",
        "minutes": "{n} min",
        "hours": "{h} h {n} min",
        "direct": "direct",
        "bus_faster": "Bus {r} may be faster",
        "around": "about {t}",
        "bus_unsure": "From the timetable only, so it may not come.",
        "btn_later": "Later trips",
        "btn_back": "Way back",
        "btn_bus": "By bus",
        "btn_train": "By train or metro",
        "old_button": "That's from an older question. Please ask again.",
        "board": "Next from {a}",
        "today": "today",
        "tomorrow": "tomorrow",
        "faster": "Faster, with a change:",
        "towards": "towards {x}",
        "timetable": "As per timetable, not live.",
        "with_live": "Live delays are estimates from RailRadar. Other times are as per timetable.",
        "late": "{n} min late, leaves {t}",
        "early": "{n} min early, leaves {t}",
        "on_time": "On time",
        "platform": "Platform {p}",
        "cancelled": "Cancelled: {trains}",
        "miss": "This train is late, so you may miss the change.",
        "way_back": "These leave after you would arrive, at {t}. For another time, tell me when.",
        "heard": "You said: {text}",
        "ask_origin": "Where are you starting from? Send a station or place, or share your location with 📎.",
        "ask_destination": 'Where are you going? Send a station name, such as "Thane".',
        "unknown": 'I couldn\'t find a train or metro station called "{name}". Please send the name again.',
        "same": "Those are the same place. Where are you going?",
        "no_bus": "I can't look up buses right now. Ask me about trains or the metro.",
        "no_buses": "I found no buses from there in the next 3 hours.",
        "no_direct_bus": "I found no direct bus for that trip in the next 3 hours. "
        "Try asking by train or metro.",
        "unknown_stop": 'I couldn\'t find a bus stop called "{name}". Please send the name again.',
        "bus_board": "Buses from {a}",
        "bus": "Bus {r}",
        "ride": "about {n} min",
        "live_time": "{t} (live)",
        "bus_live": "Live times are predictions. The rest are from the timetable, "
        "so be a few minutes early.",
        "bus_timetable": "As per timetable, not live. Be a few minutes early.",
        "no_route": "I found no train or metro for that trip around that time.",
        "down": "I can't look up times right now. Please try again in a few minutes.",
        "not_yet": "I can't do that yet. I can tell you train, metro and bus times.",
        "off_topic": "I can only help with public transport in Mumbai.",
        "help": 'Ask me about trains, the metro or buses, such as "next train from Dadar to Thane".',
    },
    "hi": {
        "hour": "1 घंटा {n} मिनट",
        "al_line": "सेवा बंद",
        "al_closed": "{x} बंद",
        "al_delays": "गाड़ियाँ देरी से",
        "al_changed": "सेवा में बदलाव",
        "al_notice": "सूचना",
        "al_normal": "सेवा फिर से सामान्य",
        "al_from": "{t} से",
        "al_post": "उनकी पोस्ट",
        "al_via": "{x} के ज़रिए",
        "metro_all": "मेट्रो",
        "no_alerts": "मुझे {x} के बंद होने या देरी से चलने की कोई सूचना नहीं मिली है।",
        "no_alerts_all": "मुझे मेट्रो के बंद होने या देरी से चलने की कोई सूचना नहीं मिली है।",
        "no_notices_short": "मुझे मेट्रो के बंद होने या देरी से चलने की कोई सूचना नहीं मिली है।",
        "alerts_down": "मैं अभी मेट्रो की सूचनाएँ नहीं देख पा रहा हूँ।",
        "no_source": "मुझे {x} की सूचनाएँ नहीं मिलतीं।",
        "their_posts": "हो सकता है कि हर सूचना मुझ तक न पहुँचे। मेट्रो की अपनी पोस्ट यहाँ देखें: {x}",
        "ask_trip": "लोकल ट्रेनों और बसों की सूचनाएँ मुझे नहीं मिलतीं। अपने सफ़र के बारे में पूछें, जैसे “कुर्ला से वाशी”, तो मैं लाइव देरी देखकर बताऊँगा।",
        "old_reminder": "यह रिमाइंडर पहले ही भेजा जा चुका है या हटा दिया गया है।",
        "btn_remind": "⏰ मुझे याद दिलाएँ",
        "btn_cancel": "❌ रिमाइंडर हटाएँ",
        "remind_set": "{t} बजे का रिमाइंडर लगा दिया है",
        "remind_before": "गाड़ी छूटने से {n} मिनट पहले मैं आपको मैसेज भेजूँगा।",
        "remind_door": "आपको {t} बजे निकलना होगा। उससे {n} मिनट पहले मैं आपको मैसेज भेजूँगा।",
        "remind_now_set": "गाड़ी छूटने के समय मैं आपको मैसेज भेजूँगा।",
        "leaves_in": "{n} मिनट में छूटेगी",
        "set_off_in": "{n} मिनट में निकलें",
        "leaves_now": "अभी छूट रही है",
        "missed": "माफ़ कीजिए, यह रिमाइंडर देर से आया। गाड़ी शायद छूट चुकी है।",
        "train_cancelled": "यह गाड़ी रद्द है। अगली गाड़ी के बारे में मुझसे पूछें।",
        "leaves_live": "लाइव: {t} बजे छूटेगी",
        "no_reminders": "आपका कोई रिमाइंडर नहीं है।",
        "your_reminders": "आपके रिमाइंडर",
        "reminder_off": "रिमाइंडर हटा दिया गया है।",
        "too_soon": "{t} बजे की गाड़ी के लिए अब इतना समय नहीं बचा है: आपको {n} मिनट में निकलना होगा।",
        "too_many": "आपके {n} रिमाइंडर पहले से लगे हैं। पहले उनमें से एक हटाएँ: “मेरे रिमाइंडर” लिखें।",
        "nearest_time": "{asked} बजे की कोई गाड़ी नहीं मिली। सबसे नज़दीकी गाड़ी {t} बजे की है।",
        "none_then": "{asked} बजे के आसपास कोई गाड़ी नहीं मिली। सबसे नज़दीकी गाड़ी {t} बजे की है, इसलिए मैंने रिमाइंडर नहीं लगाया।",
        "metro_often": "मेट्रो हर {n} मिनट में आती है, इसलिए अगली मेट्रो के लिए रिमाइंडर की ज़रूरत नहीं है। बाद की मेट्रो के लिए समय बताएँ।",
        "btn_auto": "🛺 ऑटो से",
        "with_auto": "बस की जगह ऑटो लेंगे, तो लगभग {t} बजे पहुँचेंगे।",
        "with_auto_leave": "बस की जगह ऑटो लेंगे, तो {t} बजे निकल सकते हैं।",
        "mixed_note": "बसों के समय अनुमानित हैं। जिन बसों पर “लाइव” नहीं लिखा है, हो सकता है कि वे न आएँ। स्टॉप पर कुछ मिनट पहले पहुँचें।",
        "no_direct_short": "कोई सीधी बस नहीं है, इसलिए इस सफ़र में ट्रेन या मेट्रो भी है।",
        "near_live": "जिन समयों के साथ कुछ नहीं लिखा है, वे टाइमटेबल के अनुसार हैं।",
        "on_time_short": "समय पर",
        "early_short": "समय से {n} मिनट पहले",
        "live_short": "लाइव",
        "tap_place": "नक्शे पर देखने के लिए किसी जगह पर टैप करें।",
        "directions": "रास्ता देखें",
        "kind_train": "रेलवे स्टेशन",
        "kind_metro": "मेट्रो स्टेशन",
        "kind_bus": "बस स्टॉप",
        "on_foot": "पैदल {t}",
        "btn_services": "🏥 अस्पताल, पुलिस",
        "late_short": "{n} मिनट की देरी",
        "emergency": "आपातकाल में 112 पर कॉल करें। एम्बुलेंस: 108",
        "has_ward": "इमरजेंसी वॉर्ड",
        "from_map": "यह जानकारी OpenStreetMap से है। हो सकता है कि इसमें कुछ जगहें न हों। दूरियाँ अनुमानित हैं।",
        "more_on_maps": "Google Maps पर और देखें",
        "no_service": "हमारे नक्शे पर 5 किमी के अंदर ऐसी कोई जगह नहीं मिली।",
        "hospital": "अस्पताल",
        "police": "पुलिस स्टेशन",
        "fire_station": "दमकल केंद्र",
        "pharmacy": "दवा की दुकान",
        "toilet": "सार्वजनिक शौचालय",
        "atm": "ATM",
        "petrol": "पेट्रोल पंप",
        "all": "अस्पताल, पुलिस",
        "every": "हर {n} मिनट में",
        "access_pin": "आपकी भेजी हुई लोकेशन से {station} स्टेशन लगभग {far} दूर है। वहाँ पहुँचने के लिए लगभग {t} रखें।",
        "near_you": "आपके पास",
        "near": "{x} के पास",
        "by_auto": "{far}, ऑटो से लगभग {t}",
        "no_more": "अगले कुछ घंटों में यहाँ से कोई गाड़ी नहीं है।",
        "where_to": "आपको कहाँ जाना है? जगह का नाम भेजें, जैसे “दादर”।",
        "share": "अपनी लोकेशन भेजें, तो मैं बताऊँगा कि आस-पास क्या है: 📎 दबाएँ, फिर Location चुनें। या किसी जगह का नाम भेजें।",
        "nothing_near": "मुझे वहाँ आस-पास कोई स्टेशन या बस स्टॉप नहीं मिला। मैं मुंबई, ठाणे, नवी मुंबई और लोकल ट्रेन की लाइनों की जानकारी देता हूँ।",
        "access": "{x} से {station} स्टेशन लगभग {far} दूर है। वहाँ पहुँचने के लिए लगभग {t} रखें।",
        "too_near": "{a} और {b} पास-पास हैं, इसलिए ट्रेन लेने की ज़रूरत नहीं है। पैदल जाएँ, या बस या ऑटो लें।",
        "metres": "{n} मीटर",
        "km": "{n} किमी",
        "via": "{x} होकर",
        "via_later": "{x} होकर जाने पर {t} देर से पहुँचेंगे।",
        "via_same": "दोनों रास्तों से एक ही समय पर पहुँचेंगे।",
        "via_leave": "{x} होकर जाने के लिए {t} पहले निकलना होगा।",
        "via_best": "सबसे तेज़ रास्ता भी {x} होकर ही जाता है।",
        "no_via": "उस समय के आसपास {x} होकर जाने वाला कोई रास्ता नहीं मिला। इसके बिना सबसे अच्छा रास्ता यह है।",
        "via_bus": "मैं सिर्फ़ सीधी बसें देख सकता हूँ, {x} होकर जाने वाली नहीं।",
        "unknown_via": "“{name}” नाम का कोई स्टेशन नहीं मिला। जहाँ से होकर जाना है, उसका नाम फिर से लिखें, जैसे “ठाणे होकर”।",
        "option": "विकल्प {n}",
        "leave": "{a} बजे निकलें, {b} बजे पहुँचेंगे",
        "get_off": "{x} पर {t} बजे उतरें",
        "walk": "{n} मिनट पैदल चलें, {x} तक",
        "later": "इसी रास्ते की अगली गाड़ियाँ",
        "earlier": "इसी रास्ते की, इससे पहले की गाड़ियाँ",
        "change": "1 बार गाड़ी बदलें",
        "changes": "{n} बार गाड़ी बदलें",
        "line_towards": "{line}, {x} की ओर",
        "fastest": "सबसे कम समय: {x}",
        "first": "इससे सबसे पहले पहुँचेंगे: {x}",
        "minutes": "{n} मिनट",
        "hours": "{h} घंटे {n} मिनट",
        "direct": "गाड़ी बदले बिना",
        "bus_faster": "बस {r} से शायद जल्दी पहुँचेंगे",
        "around": "लगभग {t}",
        "bus_unsure": "यह समय सिर्फ़ टाइमटेबल से है, इसलिए हो सकता है कि बस न आए।",
        "btn_later": "बाद की गाड़ियाँ",
        "btn_back": "वापसी का सफ़र",
        "btn_bus": "बस से",
        "btn_train": "ट्रेन या मेट्रो से",
        "old_button": "यह पुराने सवाल का बटन है। कृपया फिर से पूछें।",
        "board": "{a} से अगली गाड़ियाँ",
        "today": "आज",
        "tomorrow": "कल",
        "faster": "गाड़ी बदलकर जल्दी पहुँचें:",
        "towards": "{x} की ओर",
        "timetable": "ये समय टाइमटेबल के अनुसार हैं, लाइव नहीं।",
        "with_live": "देरी की लाइव जानकारी RailRadar का अनुमान है। बाकी समय टाइमटेबल के अनुसार हैं।",
        "late": "{n} मिनट की देरी, {t} बजे छूटेगी",
        "early": "समय से {n} मिनट पहले, {t} बजे छूटेगी",
        "on_time": "समय पर",
        "platform": "प्लेटफ़ॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "यह ट्रेन देरी से चल रही है, इसलिए अगली ट्रेन छूट सकती है।",
        "way_back": "ये गाड़ियाँ आपके {t} बजे पहुँचने के बाद की हैं। किसी और समय की गाड़ियों के लिए समय बताएँ।",
        "heard": "आपने कहा: {text}",
        "ask_origin": "आप कहाँ से निकलेंगे? स्टेशन या जगह का नाम भेजें, या 📎 दबाकर अपनी लोकेशन भेजें।",
        "ask_destination": "आपको कहाँ जाना है? स्टेशन का नाम भेजें, जैसे “ठाणे”।",
        "unknown": "मुझे “{name}” नाम का कोई ट्रेन या मेट्रो स्टेशन नहीं मिला। कृपया नाम फिर से भेजें।",
        "same": "दोनों जगहें एक ही हैं। आपको कहाँ जाना है?",
        "no_bus": "मैं अभी बसों के समय नहीं देख पा रहा हूँ। ट्रेन या मेट्रो के बारे में पूछें।",
        "no_buses": "अगले 3 घंटों में वहाँ से चलने वाली कोई बस नहीं मिली।",
        "no_direct_bus": "अगले 3 घंटों में इस सफ़र के लिए कोई सीधी बस नहीं मिली। ट्रेन या मेट्रो के बारे में पूछकर देखें।",
        "unknown_stop": "मुझे “{name}” नाम का कोई बस स्टॉप नहीं मिला। कृपया नाम फिर से भेजें।",
        "bus_board": "{a} से चलने वाली बसें",
        "bus": "बस {r}",
        "ride": "लगभग {n} मिनट",
        "live_time": "{t} (लाइव)",
        "bus_live": "लाइव समय अनुमानित हैं। बाकी समय टाइमटेबल के अनुसार हैं, इसलिए कुछ मिनट पहले पहुँचें।",
        "bus_timetable": "ये समय टाइमटेबल के अनुसार हैं, लाइव नहीं। कुछ मिनट पहले पहुँचें।",
        "no_route": "उस समय के आसपास इस सफ़र के लिए कोई ट्रेन या मेट्रो नहीं मिली।",
        "down": "मैं अभी समय नहीं देख पा रहा हूँ। कृपया कुछ मिनट बाद फिर से कोशिश करें।",
        "not_yet": "मैं अभी यह नहीं कर सकता। मैं ट्रेन, मेट्रो और बस के समय बता सकता हूँ।",
        "off_topic": "मैं सिर्फ़ मुंबई के सार्वजनिक परिवहन के बारे में मदद कर सकता हूँ।",
        "help": "ट्रेन, मेट्रो या बस के बारे में पूछें, जैसे “दादर से ठाणे की अगली ट्रेन”।",
    },
    "mr": {
        "hour": "1 तास {n} मिनिटे",
        "al_line": "सेवा बंद",
        "al_closed": "{x} बंद",
        "al_delays": "गाड्या उशिराने",
        "al_changed": "सेवेत बदल",
        "al_notice": "सूचना",
        "al_normal": "सेवा पुन्हा सुरळीत",
        "al_from": "{t} पासून",
        "al_post": "त्यांची पोस्ट",
        "al_via": "{x} मार्फत",
        "metro_all": "मेट्रो",
        "no_alerts": "मला {x} बंद असल्याची किंवा उशिराने धावत असल्याची सूचना मिळालेली नाही.",
        "no_alerts_all": "मला मेट्रो बंद असल्याची किंवा उशिराने धावत असल्याची सूचना मिळालेली नाही.",
        "no_notices_short": "मला मेट्रो बंद असल्याची किंवा उशिराने धावत असल्याची सूचना मिळालेली नाही.",
        "alerts_down": "मला आत्ता मेट्रोच्या सूचना पाहता येत नाहीत.",
        "no_source": "मला {x} च्या सूचना मिळत नाहीत.",
        "their_posts": "प्रत्येक सूचना माझ्यापर्यंत पोहोचेलच असे नाही. मेट्रोच्या स्वतःच्या पोस्ट इथे पहा: {x}",
        "ask_trip": "लोकल ट्रेन आणि बसच्या सूचना मला मिळत नाहीत. तुमच्या प्रवासाबद्दल विचारा, उदा. “कुर्ला ते वाशी”, म्हणजे मी लाइव्ह उशीर पाहून सांगेन.",
        "old_reminder": "ही आठवण आधीच पाठवली आहे किंवा रद्द केली आहे.",
        "btn_remind": "⏰ मला आठवण करून द्या",
        "btn_cancel": "❌ आठवण रद्द करा",
        "remind_set": "{t} वाजताची आठवण लावली आहे",
        "remind_before": "गाडी सुटण्याच्या {n} मिनिटे आधी मी तुम्हाला मेसेज पाठवेन.",
        "remind_door": "तुम्हाला {t} वाजता निघावे लागेल. त्याच्या {n} मिनिटे आधी मी तुम्हाला मेसेज पाठवेन.",
        "remind_now_set": "गाडी सुटण्याच्या वेळी मी तुम्हाला मेसेज पाठवेन.",
        "leaves_in": "{n} मिनिटांत सुटेल",
        "set_off_in": "{n} मिनिटांत निघा",
        "leaves_now": "आता सुटत आहे",
        "missed": "माफ करा, ही आठवण उशिरा आली. गाडी बहुधा सुटली आहे.",
        "train_cancelled": "ही गाडी रद्द आहे. पुढच्या गाडीबद्दल मला विचारा.",
        "leaves_live": "लाइव्ह: {t} वाजता सुटेल",
        "no_reminders": "तुमची कोणतीही आठवण लावलेली नाही.",
        "your_reminders": "तुमच्या आठवणी",
        "reminder_off": "आठवण रद्द केली आहे.",
        "too_soon": "{t} च्या गाडीसाठी आता तेवढा वेळ उरलेला नाही: तुम्हाला {n} मिनिटांत निघावे लागेल.",
        "too_many": "तुम्ही आधीच {n} आठवणी लावल्या आहेत. आधी त्यातील एक रद्द करा: “माझ्या आठवणी” लिहा.",
        "nearest_time": "{asked} वाजताची गाडी सापडली नाही. सर्वात जवळची गाडी {t} वाजता आहे.",
        "none_then": "{asked} च्या आसपास गाडी सापडली नाही. सर्वात जवळची गाडी {t} वाजता आहे, म्हणून मी आठवण लावली नाही.",
        "metro_often": "मेट्रो दर {n} मिनिटांनी येते, त्यामुळे पुढच्या मेट्रोसाठी आठवणीची गरज नाही. नंतरच्या मेट्रोसाठी वेळ सांगा.",
        "btn_auto": "🛺 रिक्षाने",
        "with_auto": "बसऐवजी रिक्षा घेतल्यास अंदाजे {t} वाजता पोहोचाल.",
        "with_auto_leave": "बसऐवजी रिक्षा घेतल्यास {t} वाजता निघू शकता.",
        "mixed_note": "बसच्या वेळा अंदाजे आहेत. ज्या बसवर “लाइव्ह” लिहिलेले नाही, ती कदाचित येणार नाही. स्टॉपवर काही मिनिटे आधी पोहोचा.",
        "no_direct_short": "थेट बस नाही, त्यामुळे या प्रवासात ट्रेन किंवा मेट्रोही आहे.",
        "near_live": "ज्या वेळांसोबत काही लिहिलेले नाही, त्या वेळापत्रकानुसार आहेत.",
        "on_time_short": "वेळेवर",
        "early_short": "वेळेच्या {n} मिनिटे आधी",
        "live_short": "लाइव्ह",
        "tap_place": "नकाशावर पाहण्यासाठी ठिकाणावर दाबा.",
        "directions": "मार्ग पहा",
        "kind_train": "रेल्वे स्थानक",
        "kind_metro": "मेट्रो स्थानक",
        "kind_bus": "बस स्टॉप",
        "on_foot": "चालत {t}",
        "btn_services": "🏥 रुग्णालय, पोलीस",
        "late_short": "{n} मिनिटे उशीर",
        "emergency": "आपत्कालीन स्थितीत 112 वर कॉल करा. रुग्णवाहिका: 108",
        "has_ward": "आपत्कालीन विभाग",
        "from_map": "ही माहिती OpenStreetMap वरून घेतली आहे. त्यात काही ठिकाणे नसू शकतात. अंतरे अंदाजे आहेत.",
        "more_on_maps": "Google Maps वर आणखी पहा",
        "no_service": "आमच्या नकाशावर 5 किमीच्या आत असे ठिकाण सापडले नाही.",
        "hospital": "रुग्णालय",
        "police": "पोलीस स्टेशन",
        "fire_station": "अग्निशमन केंद्र",
        "pharmacy": "औषधांचे दुकान",
        "toilet": "सार्वजनिक शौचालय",
        "atm": "ATM",
        "petrol": "पेट्रोल पंप",
        "all": "रुग्णालय, पोलीस",
        "every": "दर {n} मिनिटांनी",
        "access_pin": "तुम्ही पाठवलेल्या लोकेशनपासून {station} स्थानक सुमारे {far} दूर आहे. तिथे पोहोचण्यासाठी सुमारे {t} ठेवा.",
        "near_you": "तुमच्या जवळ",
        "near": "{x} जवळ",
        "by_auto": "{far}, रिक्षाने सुमारे {t}",
        "no_more": "पुढच्या काही तासांत इथून गाडी नाही.",
        "where_to": "तुम्हाला कुठे जायचे आहे? ठिकाणाचे नाव पाठवा, उदा. “दादर”.",
        "share": "तुमचे लोकेशन पाठवा, म्हणजे जवळ काय आहे ते मी सांगेन: 📎 दाबा, मग Location निवडा. किंवा ठिकाणाचे नाव पाठवा.",
        "nothing_near": "तिथे जवळ मला स्थानक किंवा बस स्टॉप सापडला नाही. मी मुंबई, ठाणे, नवी मुंबई आणि लोकल ट्रेनच्या मार्गांची माहिती देतो.",
        "access": "{x} पासून {station} स्थानक सुमारे {far} दूर आहे. तिथे पोहोचण्यासाठी सुमारे {t} ठेवा.",
        "too_near": "{a} आणि {b} जवळजवळ आहेत, त्यामुळे ट्रेनची गरज नाही. चालत जा, किंवा बस किंवा रिक्षा घ्या.",
        "metres": "{n} मीटर",
        "km": "{n} किमी",
        "via": "{x} मार्गे",
        "via_later": "{x} मार्गे गेल्यास {t} उशिरा पोहोचाल.",
        "via_same": "दोन्ही मार्गांनी एकाच वेळी पोहोचाल.",
        "via_leave": "{x} मार्गे जाण्यासाठी {t} आधी निघावे लागेल.",
        "via_best": "सर्वात जलद मार्गही {x} मार्गेच जातो.",
        "no_via": "त्या वेळेच्या आसपास {x} मार्गे जाता येईल असा मार्ग सापडला नाही. त्याशिवाय सर्वात चांगला मार्ग हा आहे.",
        "via_bus": "मी फक्त थेट बस पाहू शकतो, {x} मार्गे जाणाऱ्या नाही.",
        "unknown_via": "“{name}” नावाचे स्थानक सापडले नाही. ज्या मार्गे जायचे आहे त्याचे नाव पुन्हा लिहा, उदा. “ठाणे मार्गे”.",
        "option": "पर्याय {n}",
        "leave": "{a} वाजता निघा, {b} वाजता पोहोचाल",
        "get_off": "{x} येथे {t} वाजता उतरा",
        "walk": "{n} मिनिटे चाला, {x} पर्यंत",
        "later": "याच मार्गाच्या पुढच्या गाड्या",
        "earlier": "याच मार्गाच्या आधीच्या गाड्या",
        "change": "एकदा गाडी बदला",
        "changes": "{n} वेळा गाडी बदला",
        "line_towards": "{line}, दिशा: {x}",
        "fastest": "सर्वात कमी वेळ: {x}",
        "first": "याने सर्वात आधी पोहोचाल: {x}",
        "minutes": "{n} मिनिटे",
        "hours": "{h} तास {n} मिनिटे",
        "direct": "गाडी न बदलता",
        "bus_faster": "बस {r} ने कदाचित लवकर पोहोचाल",
        "around": "अंदाजे {t}",
        "bus_unsure": "ही वेळ फक्त वेळापत्रकातील आहे, त्यामुळे बस कदाचित येणार नाही.",
        "btn_later": "नंतरच्या गाड्या",
        "btn_back": "परतीचा प्रवास",
        "btn_bus": "बसने",
        "btn_train": "ट्रेन किंवा मेट्रोने",
        "old_button": "हे जुन्या प्रश्नाचे बटण आहे. कृपया पुन्हा विचारा.",
        "board": "{a} येथून पुढच्या गाड्या",
        "today": "आज",
        "tomorrow": "उद्या",
        "faster": "गाडी बदलून लवकर पोहोचा:",
        "towards": "दिशा: {x}",
        "timetable": "या वेळा वेळापत्रकानुसार आहेत, लाइव्ह नाहीत.",
        "with_live": "उशिराची लाइव्ह माहिती हा RailRadar चा अंदाज आहे. बाकी वेळा वेळापत्रकानुसार आहेत.",
        "late": "{n} मिनिटे उशीर, {t} वाजता सुटेल",
        "early": "वेळेच्या {n} मिनिटे आधी, {t} वाजता सुटेल",
        "on_time": "वेळेवर",
        "platform": "प्लॅटफॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "ही ट्रेन उशिरा आहे, त्यामुळे पुढची ट्रेन चुकू शकते.",
        "way_back": "या गाड्या तुम्ही {t} वाजता पोहोचल्यानंतरच्या आहेत. दुसऱ्या वेळेच्या गाड्यांसाठी वेळ सांगा.",
        "heard": "तुम्ही म्हणालात: {text}",
        "ask_origin": "तुम्ही कुठून निघणार आहात? स्थानकाचे किंवा ठिकाणाचे नाव पाठवा, किंवा 📎 दाबून लोकेशन पाठवा.",
        "ask_destination": "तुम्हाला कुठे जायचे आहे? स्थानकाचे नाव पाठवा, उदा. “ठाणे”.",
        "unknown": "“{name}” नावाचे रेल्वे किंवा मेट्रो स्थानक सापडले नाही. कृपया नाव पुन्हा पाठवा.",
        "same": "दोन्ही ठिकाणे एकच आहेत. तुम्हाला कुठे जायचे आहे?",
        "no_bus": "आत्ता बसच्या वेळा पाहता येत नाहीत. ट्रेन किंवा मेट्रोबद्दल विचारा.",
        "no_buses": "पुढच्या 3 तासांत तिथून एकही बस सापडली नाही.",
        "no_direct_bus": "पुढच्या 3 तासांत या प्रवासासाठी थेट बस सापडली नाही. ट्रेन किंवा मेट्रोबद्दल विचारून पहा.",
        "unknown_stop": "“{name}” नावाचा बस स्टॉप सापडला नाही. कृपया नाव पुन्हा पाठवा.",
        "bus_board": "{a} येथून सुटणाऱ्या बस",
        "bus": "बस {r}",
        "ride": "अंदाजे {n} मिनिटे",
        "live_time": "{t} (लाइव्ह)",
        "bus_live": "लाइव्ह वेळा अंदाजे आहेत. बाकी वेळा वेळापत्रकानुसार आहेत, त्यामुळे काही मिनिटे आधी पोहोचा.",
        "bus_timetable": "या वेळा वेळापत्रकानुसार आहेत, लाइव्ह नाहीत. काही मिनिटे आधी पोहोचा.",
        "no_route": "त्या वेळेच्या आसपास या प्रवासासाठी ट्रेन किंवा मेट्रो सापडली नाही.",
        "down": "आत्ता वेळा पाहता येत नाहीत. कृपया काही मिनिटांनी पुन्हा प्रयत्न करा.",
        "not_yet": "हे मला अजून करता येत नाही. मी ट्रेन, मेट्रो आणि बसच्या वेळा सांगू शकतो.",
        "off_topic": "मी फक्त मुंबईच्या सार्वजनिक वाहतुकीबद्दल मदत करू शकतो.",
        "help": "ट्रेन, मेट्रो किंवा बसबद्दल विचारा, उदा. “दादर ते ठाणे पुढची ट्रेन”.",
    },
}

# Put before these texts, the same in every language. The words always say it too, because some
# people have replies read aloud or can't tell the colours apart.
EMOJI = {
    "late": "🔴", "early": "🟡", "on_time": "🟢", "live_time": "🟢",
    "timetable": "🕒", "bus_timetable": "🕒", "with_live": "📡", "bus_live": "📡",
    "faster": "⚡", "walk": "🚶", "miss": "⚠️", "cancelled": "❌", "way_back": "↩️",
    "with_auto": "🛺", "with_auto_leave": "🛺", "mixed_note": "🕒", "no_direct_short": "🚌",
    "no_alerts": "ℹ️", "no_alerts_all": "ℹ️", "no_notices_short": "ℹ️", "alerts_down": "😕",
    "no_source": "ℹ️", "ask_trip": "🚆",
    "remind_set": "⏰", "leaves_in": "⏰", "set_off_in": "⏰", "leaves_now": "⏰", "missed": "😕",
    "train_cancelled": "❌", "leaves_live": "🟢", "no_reminders": "⏰", "your_reminders": "⏰",
    "reminder_off": "✅", "too_soon": "⏱️", "too_many": "✋", "nearest_time": "🔍", "none_then": "😕",
    "metro_often": "🚇",
    "bus": "🚌", "bus_board": "🚌", "bus_faster": "🚌",
    "heard": "🎤", "ask_origin": "📍", "ask_destination": "📍", "help": "👋", "off_topic": "🙏",
    "unknown": "🔍", "unknown_stop": "🔍", "unknown_via": "🔍", "access": "📍", "access_pin": "📍", "near_you": "📍", "emergency": "🆘", "more_on_maps": "🔎", "late_short": "🔴", "on_time_short": "🟢", "early_short": "🟡", "live_short": "🟢", "near_live": "🕒", "tap_place": "🗺️", "directions": "🧭", "no_service": "😕", "near": "📍", "share": "📍", "nothing_near": "😕", "where_to": "💬", "too_near": "🚶", "no_via": "😕", "same": "🤔", "no_route": "😕", "no_bus": "😕",
    "no_buses": "😕", "no_direct_bus": "😕", "down": "😕", "not_yet": "🚧",
}  # fmt: skip
TRAIN, METRO_TRAIN = "🚆", "🚇"

# What everyone calls them, for names the feeds spell out
SHORT_NAMES = {
    "Chhatrapati Shivaji Maharaj Terminus": "CSMT",
    "Guru Tegh Bahadur Nagar": "GTB Nagar",
}

TIME_TO_CHANGE = timedelta(minutes=2)  # needed when the first train is late
DIVIDER = "─" * 14  # between options
MAPS_WORDS = {"police": "police station", "fire_station": "fire station", "petrol": "petrol pump"}
SERVICE_ICONS = {
    "hospital": "🏥", "police": "👮", "fire_station": "🚒", "pharmacy": "💊", "toilet": "🚻",
    "atm": "🏧", "petrol": "⛽",
}  # fmt: skip
ALERTS = {"closed": "⛔", "delays": "🔴", "changed": "⚠️", "notice": "⚠️", "normal": "✅"}
# Where the operators post, by line
POSTS = dict.fromkeys(("2A", "2B", "7", "M"), "MMMOCL_Official")
POSTS |= {"1": "MumbaiMetro01", "3": "MumbaiMetro3"}
VEHICLES = {"train": "🚆", "metro": "🚇", "bus": "🚌"}
SHOWN_CLOSED = 3  # stations
SHORT_WALK = 3  # minutes; shorter walks are not worth mentioning

RAIL_LINES = {
    "Western line": {"hi": "वेस्टर्न लाइन", "mr": "पश्चिम मार्ग"},
    "Central line": {"hi": "सेंट्रल लाइन", "mr": "मध्य मार्ग"},
    "Harbour line": {"hi": "हार्बर लाइन", "mr": "हार्बर मार्ग"},
    "Trans-Harbour line": {"hi": "ट्रांस-हार्बर लाइन", "mr": "ट्रान्स-हार्बर मार्ग"},
    "Port line": {"hi": "पोर्ट लाइन", "mr": "पोर्ट मार्ग"},
}
METRO = {"en": "Metro line {n}", "hi": "मेट्रो लाइन {n}", "mr": "मेट्रो मार्ग {n}"}
OTHER_LINES = {
    "M": {"en": "Monorail", "hi": "मोनोरेल", "mr": "मोनोरेल"},
    "NM1": {"en": "Navi Mumbai Metro", "hi": "नवी मुंबई मेट्रो", "mr": "नवी मुंबई मेट्रो"},
}


def say(key: str, language: str, **values) -> str:
    text = TEXT[language][key].format(**values)
    return f"{EMOJI[key]} {text}" if key in EMOJI else text


def vehicle(ride: Ride | Departure) -> str:
    return METRO_TRAIN if ride.stop.startswith("metro:") else TRAIN


def line_name(line: tuple[str | None, str | None], language: str) -> str:
    short, long = line
    if short:
        return (
            OTHER_LINES[short][language]
            if short in OTHER_LINES
            else METRO[language].format(n=short)
        )
    name, ac, _ = (long or "").partition(" AC local")
    return RAIL_LINES.get(name, {}).get(language, name) + (" (AC)" if ac else "")


def _short(name: str) -> str:
    return SHORT_NAMES.get(name, name)


def _title(text: str, when: datetime, now: datetime, language: str) -> str:
    day = f" ({say('tomorrow', language)})" if when.date() > now.date() else ""
    return bold(text) + day


def _towards(ride: Ride | Departure, stations: Stations, language: str) -> str:
    return _short(stations.translate(ride.towards, language))


def _when(d: Departure, language: str) -> str:
    return bold(say("every", language, n=d.every) if d.every else f"{d.departs:%H:%M}")


def _line(
    ride: Ride | Departure, status: Status | None, stations: Stations, language: str
) -> list[str]:
    """ "Central line towards CSMT, Platform 2", then "7 min late, leaves 14:30" if we know."""
    line = say(
        "line_towards",
        language,
        line=line_name(ride.line, language),
        x=_towards(ride, stations, language),
    )
    if status and status.platform:
        line += f", {say('platform', language, p=status.platform)}"
    if isinstance(ride, Ride) and ride.every:
        line += f", {say('every', language, n=ride.every)}"
    late = _delay(ride, status, language)
    return [line, late] if late else [line]


def misses_change(journey: Journey, statuses: dict[Ride | Departure, Status]) -> bool:
    status = statuses.get(journey.rides[0])
    if len(journey.rides) == 1 or not status or not status.live or status.delay <= 0:
        return False
    arrives = journey.rides[0].arrives + timedelta(minutes=status.delay)
    walk = timedelta(minutes=journey.walks[0] if journey.walks else 0)
    return arrives + walk + TIME_TO_CHANGE > journey.rides[1].departs


def _delay(train: Ride | Departure, status: Status | None, language: str) -> str:
    if not status or not status.live:
        return ""
    time = f"{train.departs + timedelta(minutes=status.delay):%H:%M}"
    key = "late" if status.delay > 1 else "early" if status.delay < -1 else "on_time"
    return say(key, language, n=abs(status.delay), t=bold(time))


def _notes(
    shown: list[Ride] | list[Departure],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Ride] | list[Departure],
    stations: Stations,
    language: str,
) -> list[str]:
    trains = [f"{t.departs:%H:%M} {_towards(t, stations, language)}" for t in cancelled]
    live = bool(trains) or any(t in statuses and statuses[t].live for t in shown)
    return [
        *([say("cancelled", language, trains=", ".join(trains))] if trains else []),
        italic(say("with_live" if live else "timetable", language)),
    ]


def _length(time: timedelta, language: str) -> str:
    total = round(time.total_seconds() / 60)
    hours, minutes = divmod(total, 60)
    if not hours or not minutes:
        return say("minutes", language, n=total)
    if hours == 1:
        return say("hour", language, n=minutes)
    return say("hours", language, h=hours, n=minutes)


def _late(train: Ride, statuses: dict[Ride | Departure, Status]) -> timedelta:
    """Nothing if we call it on time, so the times agree with the words."""
    status = statuses.get(train)
    if not status or not status.live or abs(status.delay) <= 1:
        return timedelta(0)
    return timedelta(minutes=status.delay)


def _ends(
    journey: Journey, statuses: dict[Ride | Departure, Status] | None = None
) -> tuple[datetime, datetime]:
    """When they set off and get there, with any walk worth mentioning."""
    rides, late = journey.rides, _late(journey.rides[0], statuses or {})
    leaves = journey.starts if journey.walk_before >= SHORT_WALK else rides[0].departs + late
    arrives = journey.ends if journey.walk_after >= SHORT_WALK else rides[-1].arrives
    return leaves, arrives + late if len(rides) == 1 else arrives


def _between(start: datetime, end: datetime) -> timedelta:
    """Without seconds, so it agrees with the times we show."""
    return end.replace(second=0) - start.replace(second=0)


def _took(journey: Journey, statuses: dict[Ride | Departure, Status]) -> timedelta:
    leaves, arrives = _ends(journey, statuses)
    return _between(leaves, arrives)


def _changes(journey: Journey, language: str) -> str:
    return _change_count(len(journey.rides) - 1, language)


def _change_count(changes: int, language: str) -> str:
    return say(("direct", "change")[changes] if changes < 2 else "changes", language, n=changes)


def way(journey: Journey) -> tuple:
    """The same for trips on the same lines between the same stations."""
    return (
        journey.walk_before >= SHORT_WALK,
        journey.walk_after >= SHORT_WALK,
        *(
            (r.line[0], (r.line[1] or "").partition(" AC local")[0], r.origin, r.destination)
            for r in journey.rides
        ),
    )


def _walk(minutes: int, to: str, language: str) -> str:
    return say("walk", language, n=minutes, x=to)


def _steps(
    journey: Journey,
    statuses: dict[Ride | Departure, Status],
    stations: Stations,
    language: str,
    start: str = "",
    end: str = "",
) -> list[str]:
    """One block for each ride and each walk. `start` and `end` are the names in the title."""

    def name(english: str) -> str:
        return _short(stations.translate(english, language))

    rides, blocks = journey.rides, []
    if journey.walk_before >= SHORT_WALK:
        blocks.append(_walk(journey.walk_before, name(rides[0].origin), language))
    for i, ride in enumerate(rides):
        a, b = name(ride.origin), name(ride.destination)
        if i:
            minutes = journey.walks[i - 1] if journey.walks else 0
            if minutes >= SHORT_WALK or ride.origin != rides[i - 1].destination:
                blocks.append(_walk(max(1, minutes), f"{vehicle(ride)} {a}", language))
        if i == 1 and misses_change(journey, statuses):
            blocks.append(say("miss", language))
        line, *late = _line(ride, statuses.get(ride) if i == 0 else None, stations, language)
        departs = f"{vehicle(ride)} {bold(f'{ride.departs:%H:%M}')}"
        if len(rides) == 1 and (a, b) == (start, end):
            blocks.append("\n".join([f"{departs} {line}", *late]))
            continue
        gets_in = ride.arrives + (_late(ride, statuses) if i == 0 else timedelta(0))
        get_off = say("get_off", language, x=bold(b), t=f"{gets_in:%H:%M}")
        blocks.append("\n".join([f"{departs} {a}", line, *late, get_off]))
    if journey.walk_after >= SHORT_WALK:
        blocks.append(_walk(journey.walk_after, end, language))
    return blocks


def mixed(
    trip: Mixed,
    titles: list[str],
    auto: datetime | None,
    now: datetime,
    stations: Stations,
    language: str,
    arrive_by: bool = False,
) -> str:
    """A trip by bus and train, step by step. `auto` is when an auto would get them there, or
    with `arrive_by` when they could set off, if that is better."""
    journey, rides = trip.journey, trip.journey.rides
    start, end = map(_short, titles)
    first = _short(stations.translate(rides[0].origin, language))
    statuses = {rides[0]: trip.status} if trip.status else {}

    def ride_bus(bus: Bus) -> str:
        time = f"{EMOJI['bus']} {bold(f'{bus.departs:%H:%M}')} {bus.origin}"
        if bus.live:
            time += f" {say('live_short', language)}"
        line = say("line_towards", language, line=_bus_name(bus, language), x=bus.towards)
        gets_in = say("around", language, t=f"{bus.arrives:%H:%M}")
        return "\n".join([time, line, say("get_off", language, x=bold(bus.destination), t=gets_in)])

    def walk(minutes: int, to: str) -> list[str]:
        return [_walk(minutes, to, language)] if minutes >= SHORT_WALK else []

    before, after = trip.before, trip.after
    station = f"{vehicle(rides[0])} {first}"
    blocks = []
    if before:
        blocks += [*walk(before.walk_before, before.origin), ride_bus(before)]
        blocks += walk(before.walk_after + journey.walk_before, station)
    else:
        blocks += walk(trip.walk_before + journey.walk_before, station)
    blocks += _steps(replace(journey, walk_before=0, walk_after=0), statuses, stations, language)
    if after:
        stop = f"{EMOJI['bus']} {after.origin}"
        blocks += [*walk(journey.walk_after + after.walk_before, stop), ride_bus(after)]
        blocks += walk(after.walk_after, end)
    else:
        blocks += walk(journey.walk_after + trip.walk_after, end)

    order = [*([EMOJI["bus"]] if before else []), *map(vehicle, rides)]
    order += [EMOJI["bus"]] if after else []
    gets_in = f"{trip.ends:%H:%M}"
    times = say(
        "leave",
        language,
        a=bold(f"{trip.starts:%H:%M}"),
        b=bold(say("around", language, t=gets_in) if after else gets_in),
    )
    took = bold(_length(_between(trip.starts, trip.ends), language))
    head = f"{took}, {_change_count(trip.vehicles - 1, language)}\n{times}"
    title = _title(f"{start} → {end}", trip.starts, now, language)
    text = "\n\n".join([f"{''.join(dict.fromkeys(order))} {title}\n{head}", *blocks])
    if auto:
        key = "with_auto_leave" if arrive_by else "with_auto"
        text += f"\n\n{DIVIDER}\n\n{say(key, language, t=bold(f'{auto:%H:%M}'))}"
    return f"{text}\n\n{italic(say('mixed_note', language))}"


def _bus_name(bus: Bus, language: str) -> str:
    return TEXT[language]["bus"].format(r=bus.route)


def journeys(
    found: list[Journey],
    faster: Journey | None,
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Ride],
    now: datetime,
    stations: Stations,
    language: str,
    arrive_by: bool = False,
    compared: bool = False,
    bus: Bus | None = None,
    via: str | None = None,
) -> str:
    """Each way to get there as its own option, step by step, with its other times under it.

    `compared` means every way we know was looked at, so the first may be called the fastest.
    `bus` is a direct bus that gets there sooner.
    `via` is the place the second way goes through, because they asked to compare it.
    """

    best = found[0]
    start = _short(stations.name(best.origin, language))
    end = _short(stations.name(best.destination, language))

    def steps(journey: Journey) -> list[str]:
        return _steps(journey, statuses, stations, language, start, end)

    def in_short(journey: Journey, like: Journey) -> str:
        """Its times, and anything that differs from a trip on the same route."""
        parts = ["{:%H:%M} → {:%H:%M}".format(*_ends(journey))]
        for ride, same in zip(journey.rides, like.rides, strict=True):
            if ride.line != same.line:
                parts.append(line_name(ride.line, language))
            if len(journey.rides) == 1 and ride.towards != same.towards:
                parts.append(say("towards", language, x=_towards(ride, stations, language)))
        first = journey.rides[0]
        status, usual = statuses.get(first), statuses.get(like.rides[0])
        if status and status.platform and (not usual or status.platform != usual.platform):
            parts.append(say("platform", language, p=status.platform))
        if late := _delay(first, status, language):
            parts.append(late)
        if misses_change(journey, statuses):
            parts.append(say("miss", language))
        return ", ".join(parts)

    def option(heading: str, journey: Journey) -> str:
        leaves, arrives = (bold(f"{time:%H:%M}") for time in _ends(journey, statuses))
        times = say("leave", language, a=leaves, b=arrives)
        return "\n\n".join([f"{heading}\n{times}", *steps(journey)])

    def length(journey: Journey) -> str:
        return _length(_took(journey, statuses), language)

    routes: dict[tuple, list[Journey]] = {}
    for journey in found:
        routes.setdefault(way(journey), []).append(journey)
    options = [_faster_bus(bus, language)] if bus else []
    for number, (first, *same) in enumerate(routes.values(), 1):
        time = length(first)
        if first is best and compared and not bus:
            # The first to arrive, but a later one may take less time
            quickest = all(_took(best, statuses) <= _took(j, statuses) for j in found)
            time = say("fastest" if quickest else "first", language, x=time)
        heading = f"{bold(time)}, {_changes(first, language)}"
        if len(routes) > 1:
            label = say("option", language, n=number)
            if via and number == 2:
                label += f": {say('via', language, x=via)}"
            heading = f"{bold(label)}\n{heading}"
        text = option(heading, first)
        if same:
            label = bold(say("earlier" if arrive_by else "later", language))
            rows = [in_short(other, first) for other in same]
            text += "\n\n" + "\n".join([label, *rows])
        options.append(text)
    if faster:
        day = ""
        if faster.rides[0].departs.date() != best.rides[0].departs.date():
            today = faster.rides[0].departs.date() == now.date()
            day = f" ({say('today' if today else 'tomorrow', language)})"
        heading = f"{bold(say('faster', language))}{day}\n{bold(length(faster))}"
        options.append(option(f"{heading}, {_changes(faster, language)}", faster))

    vehicles = "".join(dict.fromkeys(vehicle(ride) for ride in best.rides))
    title = _title(f"{start} → {end}", best.rides[0].departs, now, language)
    if via:
        first, second = (_ends(way_there[0], statuses) for way_there in routes.values())
        title += f"\n\n{_verdict(first, second, arrive_by, via, language)}"
    shown = [*found, faster] if faster else found
    notes = _notes([j.rides[0] for j in shown], statuses, cancelled, stations, language)
    apart = f"\n\n{DIVIDER}\n\n"
    start_with = apart if len(options) > 1 else "\n"
    text = f"{vehicles} {title}{start_with}{apart.join(options)}"
    return "\n\n".join([text, *([DIVIDER] if len(options) > 1 else []), *notes])


def _far(km: float, language: str) -> str:
    if km < 0.95:
        return say("metres", language, n=max(50, round(km * 20) * 50))
    return say("km", language, n=f"{round(km * 2) / 2:g}")


@dataclass
class Nearby:
    """A station or bus stop near someone, with what leaves from it."""

    name: str
    km: float  # by road
    takes: timedelta
    on_foot: bool
    found: list[Departure] | list[Bus]
    kind: str = "bus"  # or train or metro
    stop: str = ""  # stop ID
    down: bool = False  # we couldn't look up the times


def nearby(
    place: str | None,  # None for the location they shared
    around: list[Nearby],
    statuses: dict[Ride | Departure, Status],
    now: datetime,
    stations: Stations,
    language: str,
) -> str:
    """Short on purpose: one line for each departure, and no platforms or line names."""
    title = _near_title(place, language)
    blocks, live = [], False
    for near in around:
        head = f"{VEHICLES[near.kind]} {bold(_short(near.name))}"
        if near.km > 0.05:  # not the station they asked about
            head += f", {_away(near, language)}"
        lines = [head]
        for leaving in near.found:
            towards, late, mark = leaving.towards, 0, ""
            if isinstance(leaving, Bus):
                mark = say("live_short", language) if leaving.live else ""
                towards = f"{towards}, {TEXT[language]['bus'].format(r=leaving.route)}"
            else:
                towards = _towards(leaving, stations, language)
                status = statuses.get(leaving)
                if status and status.live:
                    late = status.delay
                    key = "late" if late > 1 else "early" if late < -1 else "on_time"
                    mark = say(f"{key}_short", language, n=abs(late))
            leaves = leaving.departs + timedelta(minutes=late)
            every = getattr(leaving, "every", None)
            time = bold(say("every", language, n=every) if every else f"{leaves:%H:%M}")
            if leaves.date() != now.date():
                time += f" ({say('tomorrow', language)})"
            lines.append(f"{time} → {towards} {mark}".rstrip())
            live = live or bool(mark)
        if not near.found:
            lines.append(say("down" if near.down else "no_more", language))
        blocks.append("\n".join(lines))
    note = italic(say("near_live" if live else "timetable", language))
    body = f"\n\n{DIVIDER}\n\n".join(blocks)
    return "\n\n".join([title, body, note, say("where_to", language)])


def _near_title(place: str | None, language: str) -> str:
    return bold(say("near", language, x=place) if place else say("near_you", language))


def _away(near: Nearby, language: str) -> str:
    time = _length(near.takes, language)
    if near.on_foot:
        return say("on_foot", language, t=time)
    return say("by_auto", language, far=_far(near.km, language), t=time)


def services_near(place: str | None, kinds: list[str], some: bool, language: str) -> str:
    """The places themselves are buttons, so that each can be opened on the map."""
    more = []
    if len(kinds) == 1:
        # "Near me" is worked out on their phone, so this gives nothing away
        words = f"{MAPS_WORDS.get(kinds[0], kinds[0])} near {place or 'me'}"
        url = f"https://www.google.com/maps/search/?api=1&query={quote_plus(words)}"
        more = [link(say("more_on_maps", language), url)]
    return "\n\n".join(
        [
            _near_title(place, language),
            say("emergency", language),
            say("tap_place" if some else "no_service", language),
            italic(say("from_map", language)),
            *more,
        ]
    )


def service_label(away: float, service: Service, language: str) -> str:
    """The distance first, because phones cut off the end of a long button."""
    parts = [_far(away, language), service_name(service, language)]
    if service.emergency:
        parts.insert(1, say("has_ward", language))
    return f"{SERVICE_ICONS[service.kind]} {' · '.join(parts)}"


def service_name(service: Service, language: str) -> str:
    return service.spot.name(language) or say(service.kind, language)


def stop_label(near: Nearby) -> str:
    return f"🗺️ {VEHICLES[near.kind]} {_short(near.name)}"


def directions(lat: float, lon: float) -> str:
    """Opens the way there from where they are, in their maps app."""
    return f"https://www.google.com/maps/dir/?api=1&destination={lat},{lon}"


def access(place: str | None, station: str, km: float, takes: timedelta, language: str) -> str:
    """How far a landmark, or the location they shared, is from the station we used for it."""
    far = _far(km, language)
    return say(
        "access" if place else "access_pin",
        language,
        x=place,
        station=bold(_short(station)),
        far=far,
        t=_length(takes, language),
    )


def _verdict(
    fastest: tuple[datetime, datetime],
    asked: tuple[datetime, datetime],
    arrive_by: bool,
    via: str,
    language: str,
) -> str:
    worse = _between(asked[0], fastest[0]) if arrive_by else _between(fastest[1], asked[1])
    if worse <= timedelta(0):
        return say("via_same", language)
    key = "via_leave" if arrive_by else "via_later"
    return say(key, language, x=via, t=bold(_length(worse, language)))


def _faster_bus(bus: Bus, language: str) -> str:
    departs = bold(f"{bus.departs:%H:%M}")
    if bus.live:
        departs = say("live_time", language, t=departs)
    lines = [
        bold(say("bus_faster", language, r=bus.route)),
        f"{bus.origin} → {bus.destination}",
        f"{departs} → {say('around', language, t=f'{bus.arrives:%H:%M}')}",
    ]
    return "\n".join(lines if bus.live else [*lines, say("bus_unsure", language)])


def board(
    station: str,
    found: list[Departure],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Departure],
    now: datetime,
    stations: Stations,
    language: str,
) -> str:
    vehicles = "".join(dict.fromkeys(vehicle(d) for d in found))
    title = _title(say("board", language, a=_short(station)), found[0].departs, now, language)
    rows = []
    for d in found:
        line, *late = _line(d, statuses.get(d), stations, language)
        rows.append("\n".join([f"{_when(d, language)}  {line}", *late]))
    notes = _notes(found, statuses, cancelled, stations, language)
    return "\n\n".join([f"{vehicles} {title}", "\n".join(rows), *notes])


def buses(
    places: list[str], found: list[Bus], now: datetime, language: str, walk: bool = False
) -> str:
    """Buses of the same route and stops together, with all their times on one line.

    `walk` says how far each stop is, for someone who shared their location."""
    places = [_short(place) for place in places]
    title = " → ".join(places) if len(places) == 2 else say("bus_board", language, a=places[0])
    if len(places) == 2:
        title = f"{EMOJI['bus']} {title}"
    groups: dict[tuple, list[Bus]] = {}
    for bus in found:
        # Without a destination, buses the other way must stay apart
        way = bus.destination or bus.towards
        groups.setdefault((bus.route, bus.origin, way), []).append(bus)
    blocks = [_title(title, found[0].departs, now, language)]
    for (route, origin, way), same in groups.items():
        lines = [bold(say("bus", language, r=route)), f"{origin} → {way}"]
        if walk and same[0].walk_before >= SHORT_WALK:
            lines.insert(1, say("walk", language, n=same[0].walk_before, x=origin))
        if same[0].arrives:
            minutes = round((same[0].arrives - same[0].departs).total_seconds() / 60)
            lines[-1] += f", {say('ride', language, n=max(1, minutes))}"
        times = []
        for bus in same:
            time = f"{bus.departs:%H:%M}"
            time = time if times else bold(time)
            times.append(say("live_time", language, t=time) if bus.live else time)
        blocks.append("\n".join([*lines, ", ".join(times)]))
    live = any(bus.live for bus in found)
    return "\n\n".join([*blocks, italic(say("bus_live" if live else "bus_timetable", language))])


def leaving(
    what: Ride | Departure | Bus, set_off: datetime, stations: Stations, language: str
) -> Leaving:
    """A departure as we keep it for a reminder."""
    if isinstance(what, Bus):
        name = _bus_name(what, language)
        return Leaving(
            "bus",
            name,
            what.towards,
            what.origin,
            what.departs,
            set_off,
            None,
            what.stop,
            what.trip,
        )
    line = line_name(what.line, language)
    if what.every:
        line += f", {say('every', language, n=what.every)}"
    if isinstance(what, Ride):
        place = stations.translate(what.origin, language)
    else:
        place = stations.name(what.stop, language)
    kind = "metro" if what.stop.startswith("metro:") else "train"
    towards = _towards(what, stations, language)
    route = what.line[0] or "" if kind == "metro" else ""
    place = _short(place)
    return Leaving(
        kind, line, towards, place, what.departs, set_off, what.number, what.stop, route=route
    )


def _what(what: Leaving, language: str) -> str:
    line = say("line_towards", language, line=what.line, x=what.towards)
    return f"{VEHICLES[what.kind]} {bold(f'{what.departs:%H:%M}')} {what.place}\n{line}"


def _needs_door(what: Leaving) -> bool:
    return what.departs - what.set_off >= timedelta(minutes=1)


def reminder_set(reminder: Reminder, now: datetime) -> str:
    language, what, before = reminder.language, reminder.what, reminder.before
    title = _title(
        say("remind_set", language, t=f"{reminder.at:%H:%M}"), reminder.at, now, language
    )
    if _needs_door(what):
        when = say("remind_door", language, n=before, t=f"{what.set_off:%H:%M}")
    else:
        when = say("remind_before" if before else "remind_now_set", language, n=before)
    return "\n\n".join([title, _what(what, language), when])


def reminder(
    reminder: Reminder,
    departs: datetime,
    live: bool,
    status: Status | None,
    gone: bool,
    now: datetime,
    notice: str = "",
    shut: bool = False,
) -> str:
    """The message itself. `departs` is what we expect now, with any delay. `notice` is about
    its metro line, and `shut` means that it is closed."""
    language, what = reminder.language, reminder.what
    if shut and not gone:
        return f"{notice}\n\n{_what(what, language)}"
    if status and status.cancelled:
        return f"{_what(what, language)}\n{say('train_cancelled', language)}"
    if gone:
        return f"{say('missed', language)}\n\n{_what(what, language)}"
    door = _needs_door(what)
    left = departs - now - (what.departs - what.set_off if door else timedelta(0))
    minutes = round(left.total_seconds() / 60)
    key = "leaves_now" if minutes < 1 and not door else "set_off_in" if door else "leaves_in"
    lines = [_what(what, language)]
    if status and status.platform:
        lines[0] += f", {say('platform', language, p=status.platform)}"
    if status and status.live:
        train = Departure((None, None), "", what.departs)
        lines.append(_delay(train, status, language))
    elif live:
        lines.append(say("leaves_live", language, t=bold(f"{departs:%H:%M}")))
    else:
        lines += ["", italic(say("timetable", language))]
    text = f"{bold(say(key, language, n=max(0, minutes)))}\n\n" + "\n".join(lines)
    return f"{text}\n\n{notice}" if notice else text


def cancel_label(reminder: Reminder) -> str:
    return f"❌ {reminder.what.departs:%H:%M} {reminder.what.towards}"


def my_reminders(found: list[Reminder], now: datetime, language: str) -> str:
    if not found:
        return say("no_reminders", language)
    rows = [
        f"{_title(f'{r.at:%H:%M}', r.at, now, language)}\n{_what(r.what, language)}" for r in found
    ]
    return "\n\n".join([bold(say("your_reminders", language)), *rows])


def line_names(lines: tuple[str, ...], language: str) -> str:
    return ", ".join(line_name((line, None), language) for line in lines)


def alert(
    alert: Alert, now: datetime, language: str, stations: Stations | None = None, full: bool = False
) -> str:
    """What kind of notice, for which line, and where to read it. `full` adds their own words,
    which are always there if the kind alone says too little."""
    names = (
        [stations.name(s, language) for s in alert.stops if s in stations.names] if stations else []
    )
    key = f"al_{alert.kind}"
    if alert.kind == "closed":
        key = "al_notice" if alert.stops and not names else "al_closed" if names else "al_line"
    title = line_names(alert.lines, language) or say("metro_all", language)
    more = f" +{len(names) - SHOWN_CLOSED}" if len(names) > SHOWN_CLOSED else ""
    title += f": {say(key, language, x=', '.join(names[:SHOWN_CLOSED]) + more)}"
    if starts := alert.starts(now):
        title += f" ({say('al_from', language, t=f'{starts:%d/%m, %H:%M}')})"
    lines = [f"{ALERTS[alert.kind]} {bold(title)}"]
    words = (
        alert.words.get(language) or alert.words.get("en") or next(iter(alert.words.values()), "")
    )
    if words and (full or key not in ("al_closed", "al_line")):
        lines.append(f"“{words}”")
    source = say("al_via", language, x=link("reclaim.city", "https://reclaim.city"))
    post = [link(say("al_post", language), alert.url)] if alert.url else []
    return "\n".join([*lines, ", ".join([*post, source])])


def no_alerts(title: str, lines: tuple[str, ...], down: bool, language: str) -> str:
    """Not that all is well: only that we have heard of nothing."""
    posts = {}
    for line in lines or ("1", "2A", "7", "3"):
        if line in POSTS:
            posts.setdefault(POSTS[line], []).append(line)
    if lines and not posts:
        return say("no_source", language, x=title)
    links = [
        link(line_names(tuple(some), language), f"https://x.com/{who}")
        for who, some in posts.items()
    ]
    known = say("no_alerts", language, x=title) if title else say("no_alerts_all", language)
    known = say("alerts_down", language) if down else known
    return f"{known}\n\n{say('their_posts', language, x=', '.join(links))}"
