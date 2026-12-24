"""Fixed replies in three languages, filled in by code. No LLM writes any of this."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from app.replies.markup import bold, italic, link
from app.stops.resolver import Stations
from app.stops.services import Service
from app.transit.buses import Bus
from app.transit.otp import Departure, Journey, Ride
from app.transit.railradar import Status

TEXT = {
    "en": {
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
        "near_live": "जिनके आगे कुछ नहीं लिखा, वे समय टाइमटेबल के अनुसार हैं।",
        "on_time_short": "समय पर",
        "early_short": "{n} मिनट पहले",
        "live_short": "लाइव",
        "tap_place": "नक्शे पर देखने के लिए जगह दबाएँ।",
        "directions": "रास्ता देखें",
        "kind_train": "रेलवे स्टेशन",
        "kind_metro": "मेट्रो स्टेशन",
        "kind_bus": "बस स्टॉप",
        "on_foot": "पैदल {t}",
        "btn_services": "🏥 अस्पताल, पुलिस",
        "late_short": "{n} मिनट देरी",
        "emergency": "आपातकाल: 112 पर कॉल करें। एम्बुलेंस: 108",
        "has_ward": "इमरजेंसी वॉर्ड",
        "from_map": "जानकारी OpenStreetMap से है, इसमें कुछ जगहें छूटी हो सकती हैं। दूरी अंदाज़े से है।",
        "more_on_maps": "Google Maps पर और देखें",
        "no_service": "हमारे नक्शे पर 5 किमी के अंदर कोई नहीं मिला।",
        "hospital": "अस्पताल",
        "police": "पुलिस स्टेशन",
        "fire_station": "दमकल केंद्र",
        "pharmacy": "दवा की दुकान",
        "toilet": "सार्वजनिक शौचालय",
        "atm": "ATM",
        "petrol": "पेट्रोल पंप",
        "all": "अस्पताल, पुलिस",
        "every": "हर {n} मिनट में",
        "access_pin": "आपकी भेजी लोकेशन से {station} स्टेशन लगभग {far} दूर है। वहाँ के लिए लगभग {t} रखें।",
        "near_you": "आपके पास",
        "near": "{x} के पास",
        "by_auto": "{far}, ऑटो से लगभग {t}",
        "no_more": "अगले कुछ घंटों में कुछ नहीं है।",
        "where_to": "आपको कहाँ जाना है? जगह का नाम भेजें, जैसे “दादर”।",
        "share": "अपनी लोकेशन भेजें, मैं बताऊँगा कि आस-पास क्या है: 📎 दबाएँ, फिर Location। या किसी जगह का नाम भेजें।",
        "nothing_near": "वहाँ पास में मुझे कोई स्टेशन या बस स्टॉप नहीं मिला। मैं मुंबई, ठाणे, नवी मुंबई और लोकल ट्रेन की लाइनों की जानकारी देता हूँ।",
        "access": "{x} से {station} स्टेशन लगभग {far} दूर है। वहाँ के लिए लगभग {t} रखें।",
        "too_near": "{a} और {b} पास-पास हैं, इसलिए ट्रेन की ज़रूरत नहीं। पैदल, बस या ऑटो से जाएँ।",
        "metres": "{n} मीटर",
        "km": "{n} किमी",
        "via": "{x} होकर",
        "via_later": "{x} होकर जाने पर {t} देर से पहुँचेंगे।",
        "via_same": "दोनों रास्तों से एक ही समय पर पहुँचेंगे।",
        "via_leave": "{x} होकर जाने के लिए {t} पहले निकलना होगा।",
        "via_best": "सबसे तेज़ रास्ता {x} होकर ही जाता है।",
        "no_via": "उस समय के आसपास {x} होकर कोई रास्ता नहीं मिला। उसके बिना सबसे अच्छा रास्ता यह है।",
        "via_bus": "मैं सिर्फ़ सीधी बसें देख सकता हूँ, {x} होकर जाने वाली नहीं।",
        "unknown_via": "रास्ते के लिए “{name}” नाम का कोई स्टेशन नहीं मिला। फिर से लिखें, जैसे “ठाणे होकर”।",
        "option": "विकल्प {n}",
        "leave": "{a} बजे निकलें, {b} बजे पहुँचें",
        "get_off": "{x} पर उतरें, {t}",
        "walk": "पैदल {n} मिनट: {x}",
        "later": "इसी रास्ते से, बाद में",
        "earlier": "इसी रास्ते से, पहले",
        "change": "1 बदलाव",
        "changes": "{n} बदलाव",
        "line_towards": "{line}, दिशा: {x}",
        "fastest": "सबसे तेज़: {x}",
        "first": "सबसे पहले पहुँचेगी: {x}",
        "minutes": "{n} मिनट",
        "hours": "{h} घं. {n} मिनट",
        "direct": "सीधी",
        "bus_faster": "बस {r} से शायद जल्दी पहुँचें",
        "around": "लगभग {t}",
        "bus_unsure": "यह समय सिर्फ़ टाइमटेबल का है, इसलिए हो सकता है बस न आए।",
        "btn_later": "बाद की गाड़ियाँ",
        "btn_back": "वापसी",
        "btn_bus": "बस से",
        "btn_train": "ट्रेन या मेट्रो से",
        "old_button": "यह पुराने सवाल का बटन है। कृपया फिर से पूछें।",
        "board": "{a} से अगली गाड़ियाँ",
        "today": "आज",
        "tomorrow": "कल",
        "faster": "जल्दी पहुँचने के लिए, गाड़ी बदलकर:",
        "towards": "दिशा: {x}",
        "timetable": "समय टाइमटेबल के अनुसार है, लाइव नहीं।",
        "with_live": "लाइव देरी RailRadar का अनुमान है। बाकी समय टाइमटेबल के अनुसार है।",
        "late": "{n} मिनट देरी, {t} बजे छूटेगी",
        "early": "{n} मिनट पहले, {t} बजे छूटेगी",
        "on_time": "समय पर",
        "platform": "प्लेटफ़ॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "यह ट्रेन देरी से है, इसलिए अगली ट्रेन छूट सकती है।",
        "way_back": "ये गाड़ियाँ आपके पहुँचने ({t}) के बाद की हैं। किसी और समय के लिए समय बताएँ।",
        "heard": "आपने कहा: {text}",
        "ask_origin": "आप कहाँ से जा रहे हैं? स्टेशन या जगह का नाम भेजें, या 📎 से अपनी लोकेशन भेजें।",
        "ask_destination": "आपको कहाँ जाना है? स्टेशन का नाम भेजें, जैसे “ठाणे”।",
        "unknown": "मुझे “{name}” नाम का कोई ट्रेन या मेट्रो स्टेशन नहीं मिला। कृपया नाम फिर से भेजें।",
        "same": "दोनों जगह एक ही हैं। आपको कहाँ जाना है?",
        "no_bus": "अभी बस का समय नहीं देख पा रहा हूँ। ट्रेन या मेट्रो के बारे में पूछें।",
        "no_buses": "अगले 3 घंटों में वहाँ से कोई बस नहीं मिली।",
        "no_direct_bus": "अगले 3 घंटों में इस सफ़र के लिए कोई सीधी बस नहीं मिली। ट्रेन या मेट्रो से पूछकर देखें।",
        "unknown_stop": "मुझे “{name}” नाम का कोई बस स्टॉप नहीं मिला। कृपया नाम फिर से भेजें।",
        "bus_board": "{a} से बसें",
        "bus": "बस {r}",
        "ride": "लगभग {n} मिनट",
        "live_time": "{t} (लाइव)",
        "bus_live": "लाइव समय अनुमान है। बाकी समय टाइमटेबल के अनुसार है, इसलिए कुछ मिनट पहले पहुँचें।",
        "bus_timetable": "समय टाइमटेबल के अनुसार है, लाइव नहीं। कुछ मिनट पहले पहुँचें।",
        "no_route": "उस समय के आसपास इस सफ़र के लिए कोई ट्रेन या मेट्रो नहीं मिली।",
        "down": "अभी समय नहीं देख पा रहा हूँ। कृपया कुछ मिनट बाद फिर कोशिश करें।",
        "not_yet": "यह मैं अभी नहीं कर सकता। मैं ट्रेन, मेट्रो और बस का समय बता सकता हूँ।",
        "off_topic": "मैं सिर्फ़ मुंबई के सार्वजनिक परिवहन में मदद कर सकता हूँ।",
        "help": "ट्रेन, मेट्रो या बस के बारे में पूछें, जैसे “दादर से ठाणे की अगली ट्रेन”।",
    },
    "mr": {
        "near_live": "ज्यांच्यापुढे काही लिहिलेले नाही, त्या वेळा वेळापत्रकानुसार आहेत.",
        "on_time_short": "वेळेवर",
        "early_short": "{n} मिनिटे लवकर",
        "live_short": "लाइव्ह",
        "tap_place": "नकाशावर पाहण्यासाठी ठिकाणावर दाबा.",
        "directions": "मार्ग पहा",
        "kind_train": "रेल्वे स्थानक",
        "kind_metro": "मेट्रो स्थानक",
        "kind_bus": "बस स्टॉप",
        "on_foot": "चालत {t}",
        "btn_services": "🏥 रुग्णालय, पोलीस",
        "late_short": "{n} मिनिटे उशीर",
        "emergency": "आपत्कालीन: 112 वर कॉल करा. रुग्णवाहिका: 108",
        "has_ward": "आपत्कालीन विभाग",
        "from_map": "माहिती OpenStreetMap वरून आहे, त्यात काही ठिकाणे नसू शकतात. अंतरे अंदाजे आहेत.",
        "more_on_maps": "Google Maps वर आणखी पहा",
        "no_service": "आमच्या नकाशावर 5 किमीच्या आत काही सापडले नाही.",
        "hospital": "रुग्णालय",
        "police": "पोलीस स्टेशन",
        "fire_station": "अग्निशमन केंद्र",
        "pharmacy": "औषधांचे दुकान",
        "toilet": "सार्वजनिक शौचालय",
        "atm": "ATM",
        "petrol": "पेट्रोल पंप",
        "all": "रुग्णालय, पोलीस",
        "every": "दर {n} मिनिटांनी",
        "access_pin": "तुम्ही पाठवलेल्या लोकेशनपासून {station} स्थानक सुमारे {far} दूर आहे. त्यासाठी सुमारे {t} ठेवा.",
        "near_you": "तुमच्या जवळ",
        "near": "{x} जवळ",
        "by_auto": "{far}, रिक्षाने सुमारे {t}",
        "no_more": "पुढील काही तासांत काही नाही.",
        "where_to": "तुम्हाला कुठे जायचे आहे? ठिकाणाचे नाव पाठवा, उदा. “दादर”.",
        "share": "तुमचे लोकेशन पाठवा, जवळ काय आहे ते मी सांगेन: 📎 दाबा, मग Location. किंवा ठिकाणाचे नाव पाठवा.",
        "nothing_near": "तिथे जवळ मला स्थानक किंवा बस स्टॉप सापडला नाही. मी मुंबई, ठाणे, नवी मुंबई आणि लोकल ट्रेनच्या मार्गांची माहिती देतो.",
        "access": "{x} पासून {station} स्थानक सुमारे {far} दूर आहे. त्यासाठी सुमारे {t} ठेवा.",
        "too_near": "{a} आणि {b} जवळजवळ आहेत, त्यामुळे ट्रेनची गरज नाही. चालत, बसने किंवा रिक्षाने जा.",
        "metres": "{n} मीटर",
        "km": "{n} किमी",
        "via": "{x} मार्गे",
        "via_later": "{x} मार्गे गेल्यास {t} उशिरा पोहोचाल.",
        "via_same": "दोन्ही मार्गांनी एकाच वेळी पोहोचाल.",
        "via_leave": "{x} मार्गे जाण्यासाठी {t} आधी निघावे लागेल.",
        "via_best": "सर्वात जलद मार्ग {x} वरूनच जातो.",
        "no_via": "त्या वेळेच्या आसपास {x} मार्गे जाणारा मार्ग सापडला नाही. त्याशिवाय सर्वात चांगला मार्ग हा आहे.",
        "via_bus": "मी फक्त थेट बस पाहू शकतो, {x} मार्गे जाणाऱ्या नाही.",
        "unknown_via": "वाटेतील “{name}” नावाचे स्थानक सापडले नाही. पुन्हा लिहा, उदा. “ठाणे मार्गे”.",
        "option": "पर्याय {n}",
        "leave": "{a} वाजता निघा, {b} वाजता पोहोचा",
        "get_off": "{x} येथे उतरा, {t}",
        "walk": "पायी {n} मिनिटे: {x}",
        "later": "याच मार्गाने, नंतर",
        "earlier": "याच मार्गाने, आधी",
        "change": "1 बदल",
        "changes": "{n} बदल",
        "line_towards": "{line}, दिशा: {x}",
        "fastest": "सर्वात जलद: {x}",
        "first": "सर्वात आधी पोहोचेल: {x}",
        "minutes": "{n} मिनिटे",
        "hours": "{h} तास {n} मिनिटे",
        "direct": "थेट",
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
        "faster": "लवकर पोहोचण्यासाठी, गाडी बदलून:",
        "towards": "दिशा: {x}",
        "timetable": "वेळा वेळापत्रकानुसार आहेत, लाइव्ह नाहीत.",
        "with_live": "लाइव्ह उशीर हा RailRadar चा अंदाज आहे. बाकी वेळा वेळापत्रकानुसार आहेत.",
        "late": "{n} मिनिटे उशिरा, {t} वाजता सुटेल",
        "early": "{n} मिनिटे लवकर, {t} वाजता सुटेल",
        "on_time": "वेळेवर",
        "platform": "प्लॅटफॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "ही ट्रेन उशिरा आहे, त्यामुळे पुढची ट्रेन चुकू शकते.",
        "way_back": "या गाड्या तुम्ही पोहोचल्यानंतरच्या ({t}) आहेत. दुसऱ्या वेळेसाठी वेळ सांगा.",
        "heard": "तुम्ही म्हणालात: {text}",
        "ask_origin": "तुम्ही कुठून निघणार आहात? स्थानकाचे किंवा ठिकाणाचे नाव पाठवा, किंवा 📎 वापरून लोकेशन पाठवा.",
        "ask_destination": "तुम्हाला कुठे जायचे आहे? स्थानकाचे नाव पाठवा, उदा. “ठाणे”.",
        "unknown": "“{name}” नावाचे रेल्वे किंवा मेट्रो स्थानक सापडले नाही. कृपया नाव पुन्हा पाठवा.",
        "same": "दोन्ही ठिकाणे एकच आहेत. तुम्हाला कुठे जायचे आहे?",
        "no_bus": "आत्ता बसच्या वेळा पाहता येत नाहीत. ट्रेन किंवा मेट्रोबद्दल विचारा.",
        "no_buses": "पुढच्या 3 तासांत तिथून एकही बस सापडली नाही.",
        "no_direct_bus": "पुढच्या 3 तासांत या प्रवासासाठी थेट बस सापडली नाही. "
        "ट्रेन किंवा मेट्रोने विचारून पहा.",
        "unknown_stop": "“{name}” नावाचा बस स्टॉप सापडला नाही. कृपया नाव पुन्हा पाठवा.",
        "bus_board": "{a} येथून बस",
        "bus": "बस {r}",
        "ride": "अंदाजे {n} मिनिटे",
        "live_time": "{t} (लाइव्ह)",
        "bus_live": "लाइव्ह वेळा अंदाज आहेत. बाकी वेळा वेळापत्रकानुसार आहेत, त्यामुळे काही मिनिटे आधी पोहोचा.",
        "bus_timetable": "वेळा वेळापत्रकानुसार आहेत, लाइव्ह नाहीत. काही मिनिटे आधी पोहोचा.",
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
VEHICLES = {"train": "🚆", "metro": "🚇", "bus": "🚌"}
SHORT_WALK = 3  # minutes; shorter walks are not worth mentioning

RAIL_LINES = {
    "Western line": {"hi": "पश्चिम लाइन", "mr": "पश्चिम मार्ग"},
    "Central line": {"hi": "मध्य लाइन", "mr": "मध्य मार्ग"},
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
    changes = len(journey.rides) - 1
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

    def name(english: str) -> str:
        return _short(stations.translate(english, language))

    best = found[0]
    start = _short(stations.name(best.origin, language))
    end = _short(stations.name(best.destination, language))

    def walk(minutes: int, to: str) -> str:
        return say("walk", language, n=minutes, x=to)

    def steps(journey: Journey) -> list[str]:
        rides, blocks = journey.rides, []
        if journey.walk_before >= SHORT_WALK:
            blocks.append(walk(journey.walk_before, name(rides[0].origin)))
        for i, ride in enumerate(rides):
            a, b = name(ride.origin), name(ride.destination)
            if i:
                minutes = journey.walks[i - 1] if journey.walks else 0
                if minutes >= SHORT_WALK or ride.origin != rides[i - 1].destination:
                    blocks.append(walk(max(1, minutes), f"{vehicle(ride)} {a}"))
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
            blocks.append(walk(journey.walk_after, end))
        return blocks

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
