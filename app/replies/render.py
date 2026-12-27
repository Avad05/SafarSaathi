"""Fixed replies in three languages, filled in by code. No LLM writes any of this.

What they asked for comes first, then one step or one departure at a time. What matters less is in a
card below, so that it can be skipped."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from app.replies.markup import MAY_BREAK, bold, card, fold, italic, link, plain
from app.sessions.reminders import Leaving, Reminder
from app.stops.landmarks import Spot
from app.stops.resolver import Stations
from app.stops.services import Service
from app.stops.sights import Sight
from app.transit.alerts import Alert
from app.transit.buses import Bus, Sighting
from app.transit.day import Leg, Plan, Way
from app.transit.fares import Ticket, fares
from app.transit.mixed import Mixed
from app.transit.otp import Departure, Journey, Ride
from app.transit.railradar import Status

# **Two stars** mean bold, and | is a space where the line breaks if it is too long for a phone
TEXT = {
    "en": {
        "privacy": "Your privacy",
        "priv_words": "Your messages: Google's AI reads them to work out what you want. If it is slow, Groq or OpenRouter reads them too. During testing, Google may keep them, let people read them and use them to improve its products. Please don't send anything private.",
        "priv_place": "Your location: I use it only to answer you. I never save it or send it to an AI.",
        "priv_kept": "What I remember: • Your last question and location: about 10 minutes\n• Your reminders, encrypted: until they are sent or cancelled\n• How many questions you asked today: until midnight",
        "priv_delete": "Delete my data: Send /delete. It removes everything except the number of questions.",
        "deleted": "**I have deleted your last question, your location and all your reminders.**",
        "deleted_not": "To delete the messages too, delete this chat in Telegram. I can't delete what Google and the other AI services have already received.",
        "slow_down": "**That's a lot of questions at once.**\nPlease try again in a minute.",
        "enough_today": "**You have reached today's limit of {n} questions.**\nYou can ask again after midnight. Your reminders will still come.",
        "menu_location": "See what is near you",
        "menu_privacy": "What happens to your data",
        "menu_delete": "Delete my data",
        "btn_ticket": "🎟️ Buy ticket",
        "ticket_train": "🎟️ Train ticket",
        "ticket_metro": "🎟️ Metro {n} ticket",
        "fare_classes": "₹{p} · first class ₹{f}",
        "fare_ac": "AC ₹{p}",
        "fare_ac_or": "AC ₹{p} · ordinary train ₹{o}",
        "fare_bus": "{x} + bus fare",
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
        "no_alerts": "**No closures or delays announced for {x} that I know of.**",
        "no_alerts_all": "**No metro closures or delays announced that I know of.**",
        "no_notices_short": "No closures or delays announced on the metro that I know of.",
        "alerts_down": "**I can't check metro notices right now.**",
        "no_source": "I don't get notices for {x}.",
        "their_posts": "I may not get every notice. The operators' own posts:\n{x}",
        "ask_trip": "For local trains and buses I get no notices. Ask me about your trip, such as “Kurla to Vashi”, and I'll check for live delays.",
        "old_reminder": "That reminder was already sent or cancelled.",
        "btn_remind": "⏰ Remind me",
        "btn_cancel": "❌ Cancel reminder",
        "remind_set": "Reminder set for {t}",
        "remind_at": "I'll message you at {t}.",
        "remind_before": "I'll message you {n} min before it leaves.",
        "remind_door": "You need to set off at {t}. I'll message you {n} min before that.",
        "remind_now_set": "I'll message you when it leaves.",
        "leaves_in": "Leaves in {n} min",
        "set_off_in": "Set off in {n} min",
        "leaves_now": "Leaves now",
        "missed": "**Sorry, this reminder is late.**\nIt has probably left.",
        "train_cancelled": "**This train is cancelled.**\nAsk me for the next one.",
        "leaves_live": "Live: leaves {t}",
        "no_reminders": "**You have no reminders.**\nTo set one, ask me about a trip and press “⏰ Remind me”.",
        "your_reminders": "Your reminders",
        "reminder_off": "Reminder cancelled.",
        "too_soon": "**It's too late to remind you about the {t}.**\nYou need to set off in {n} min.",
        "too_many": "**You already have {n} reminders.**\nCancel one first: say “my reminders”.",
        "nearest_time": "I found none at {asked}. The nearest is the {t}.",
        "none_then": "**I found none around {asked}.**\nThe nearest is the {t}, so I didn't set a reminder.",
        "metro_often": "**The metro runs every {n} min.**\nYou don't need a reminder for the next one. For later, tell me the time.",
        "btn_auto": "🛺 Auto or taxi",
        "with_auto": "With an auto or taxi instead of the bus, you reach at {t}.",
        "with_auto_leave": "With an auto or taxi instead of the bus, you can leave at {t}.",
        "no_direct_short": "No direct bus, so this uses a train or metro too.",
        "near_live": "Live times are estimates. The rest are from the timetable.",
        "early_short": "{n} min early ({t})",
        "live_short": "live",
        "tap_place": "Tap a place to see it on the map.",
        "directions": "Directions",
        "kind_train": "Train station",
        "kind_metro": "Metro station",
        "kind_bus": "Bus stop",
        "on_foot": "{t} walk",
        "btn_services": "🏥 Hospital, police",
        "late_short": "{n} min late ({t})",
        "emergency": "Emergency: call **112** · Ambulance: **108**",
        "has_ward": "emergency ward",
        "from_map": "From OpenStreetMap, so some places may be missing. Distances are estimates.",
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
        "near_you": "Near you",
        "near": "Near {x}",
        "by_auto": "{far}, about {t} by auto",
        "no_more": "No departures in the next few hours.",
        "where_to": "**Where do you want to go?**\nSend a place, such as “Dadar”.",
        "share": "**Share your location**\nTap 📎, then Location, and I will show what is near you. Or send a place name.",
        "share_tap": "**Share your location**\nTap the button below, and I will show the stations and buses near you.\nOr send a place name, such as “Dadar”.",
        "send_location": "📍 Send my location",
        "nothing_near": "**I don't know of any station or bus stop near there.**\nI cover Mumbai, Thane, Navi Mumbai and the suburban train lines.",
        "too_near": "**{a} and {b} are close together.**\nThere is no train to take. Walk, or take a bus or an auto.",
        "metres": "{n} m",
        "km": "{n} km",
        "via": "Via {x}: {t}",
        "via_later": "Going via {x}|gets you there {t} later.",
        "via_same": "Both ways get you there at the same time.",
        "via_leave": "Going via {x},|you need to leave {t} earlier.",
        "via_best": "The fastest way I found already goes via {x}.",
        "no_via": "I found no way via {x} around that time. This is the best way without it.",
        "via_bus": "I can only look for direct buses, not ones via {x}.",
        "unknown_via": "**I couldn't find a station called “{name}” to go through.**\nTry again, such as “via Thane”.",
        "leave": "Leave {a},|reach {b}",
        "leave_late": "Leave {a},|reach {b} or later",
        "bus_times": "Leaves {a},|reach {b}",
        "row": "{t} {x},|reach {b}",
        "take": "Take the {x}",
        "take_from": "Take the {x}|from {a}",
        "take_bus": "Take bus {r} at {t}",
        "at_time": "{t} {x}",
        "bus_at_time": "{x} at {t}",
        "called_from": "{x}|from {a}",
        "local": "{x} local",
        "local_ac": "{x} AC local",
        "metro": "metro",
        "monorail": "monorail",
        "line": "Line {n}",
        "then": "then {x}",
        "from": "From {x}",
        "from_to": "From {a}|to {b}",
        "get_off": "Get off at {x}|at {t}",
        "walk": "Walk {n} min|to {x}",
        "walk_train": "Walk {n} min|to {x} station",
        "walk_metro": "Walk {n} min|to {x} metro station",
        "walk_line": "Walk {n} min|to the {x} platforms",
        "walk_bus": "Walk {n} min|to {x} bus stop",
        "auto": "Take an auto or taxi|to {x}",
        "auto_train": "Take an auto or taxi|to {x} station",
        "auto_metro": "Take an auto or taxi|to {x} metro station",
        "far": "{far}, about {t}",
        "away_auto": "{station} is {far} from {x}. Allow about {t} by auto or taxi.",
        "away_walk": "{station} is a {t} walk from {x}.",
        "away_pin_auto": "{station} is {far} from you. Allow about {t} by auto or taxi.",
        "away_pin_walk": "{station} is a {t} walk from you.",
        "later": "Next trains",
        "earlier": "Earlier trains",
        "another": "Another way: {x}",
        "change": "1 change",
        "changes": "{n} changes",
        "line_towards": "{line} towards {x}",
        "fastest": "Fastest: {x}",
        "minutes": "{n} min",
        "hours": "{h} h {n} min",
        "hours_only": "{h} h",
        "direct": "direct",
        "bus_faster": "Bus {r} may be faster",
        "around": "about {t}",
        "bus_unsure": "Timetable only, so it may not come",
        "one_hour": "1 hour",
        "day_0": "Monday",
        "day_1": "Tuesday",
        "day_2": "Wednesday",
        "day_3": "Thursday",
        "day_4": "Friday",
        "day_5": "Saturday",
        "day_6": "Sunday",
        "btn_where": "📍 Where is bus {r} ({t})?",
        "btn_follow": "🗺️ Follow it on the map",
        "btn_stop_map": "⏹️ Stop the live map",
        "last_near": "Last seen near|{x}",
        "seen_now": "just now",
        "seen_ago": "{n} min ago",
        "stops_left": "{n} stops away",
        "one_stop_left": "1 stop away",
        "at_your_stop": "at your stop",
        "comes_at": "Reaches {x}|at about {t}",
        "live_from": "Live data: {x}, via {y}",
        "map_moves": "The map above moves with the bus.",
        "map_ended": "The live map has stopped.",
        "bus_passed": "**This bus has reached your stop or passed it.**",
        "bus_lost": "**This bus isn't sending its position right now.**\nPlease ask for the next bus again.",
        "not_sending": "I can't see where these buses are right now.",
        "running": "Bus {r} right now",
        "none_running": "**No bus {r} is sending its position right now.**",
        "ask_route": "**Which bus?**\nSend its number and your stop, such as “bus 332 from Kurla station”.",
        "ask_stop": "**Which stop are you at?**\nSend its name or your location, and I will tell you when the bus comes.",
        "metro_no_live": "**No metro in Mumbai shares where its trains are.**\nSo I can only go by the timetable.",
        "should_be": "{t} metro towards {x}: should be near {y} now",
        "plan": "Your plan: {n} places",
        "plan_one": "Your plan: 1 place",
        "plan_times": "Start {a},|finish at about {b}",
        "plan_from": "From {x}",
        "plan_to": "{x}|to {a}",
        "plan_leave": "Leave at {t}",
        "plan_walk": "Walk about {t}",
        "plan_auto": "Auto or taxi, about {t}",
        "plan_reach": "Reach at about {t}",
        "plan_stay": "stay {t}",
        "plan_fare": "₹{p} for trains and metro",
        "plan_order": "I chose the order with the least travel.",
        "plan_hour": "Where you gave no time, I guessed how long you will stay. To change it, say “2 hours at {x}”.",
        "plan_order_open": "I chose an order in which the places are open.",
        "plan_picked": "I picked these places. To change them, say “skip {x}”, or name a place to add.",
        "plan_tap": "Tap a place for the full steps.",
        "plan_late": "This plan ends after {t}. Leave out a place, or stay for less time.",
        "plan_most": "I can plan {n} places at a time, so I left out: {x}.",
        "plan_unknown": "I couldn't find: {x}. It is not in the plan.",
        "plan_far": "I can't plan the way to: {x}. I know no station or bus stop near it.",
        "sights": "{w} in Mumbai",
        "sights_near": "{w} near {x}",
        "sights_near_you": "{w} near you",
        "sights_any": "Places to see",
        "sights_beach": "Beaches and seafronts",
        "sights_temple": "Temples",
        "sights_religious": "Religious places",
        "sights_museum": "Museums and galleries",
        "sights_nature": "Parks and nature",
        "sights_market": "Markets",
        "sights_history": "Historic places",
        "sights_kids": "Places for children",
        "sight_hours": "{a} to {b}",
        "sight_always": "Open all day",
        "sight_stay": "About {t}",
        "sight_free": "Free entry",
        "sight_away": "{d} away",
        "sight_ferry": "Only by ferry, so I can't plan the way",
        "sight_far": "No station or bus stop near it",
        "sight_check": "Please check opening times and tickets first: {x}.",
        "sight_closed": "Closed on {d}",
        "sight_shut": "Reported closed for now",
        "sight_opens": "Opens at {t}",
        "sight_closes": "Closes at {t}",
        "no_sights": "**I found no famous place that is open then.**\nTry another day, or another part of Mumbai.",
        "sights_start": "**Shall I plan the trip?**\nSend me where you start from: a place, or your location with 📎.",
        "btn_day": "🗺️ Plan this trip",
        "ask_stops": "**Which places do you want to visit?**\nSend up to {n}, such as “Gateway of India, Haji Ali and Juhu Beach”.",
        "btn_later": "⏩ Later times",
        "btn_back": "↩️ Way back",
        "btn_bus": "🚌 By bus",
        "btn_train": "🚆 By train or metro",
        "old_button": "That's from an older question. Please ask again.",
        "board": "Next trains from {a}",
        "today": "today",
        "tomorrow": "tomorrow",
        "faster": "Faster with a change: {x}",
        "towards": "Towards {x}",
        "timetable": "From the timetable, not live.",
        "with_live": "Live delays are RailRadar's estimates. Other times are from the timetable.",
        "late": "{n} min late, leaves {t}",
        "early": "{n} min early, leaves {t}",
        "on_time": "On time",
        "platform": "Platform {p}",
        "cancelled": "Cancelled: {trains}",
        "miss": "The first train is late,|so you may miss this one",
        "miss_short": "You may miss the change",
        "way_back": "These leave after you arrive at {t}. For another time, tell me when.",
        "heard": "You said: {text}",
        "ask_origin": "**Where are you starting from?**\nSend a station or place, or share your location with 📎.",
        "ask_destination": "**Where are you going?**\nSend a station or place, such as “Thane”.",
        "unknown": "**I couldn't find a station called “{name}”.**\nPlease check the name and send it again.",
        "same": "**Those are the same place.**\nWhere are you going?",
        "no_bus": "**I can't look up buses right now.**\nAsk me about trains or the metro.",
        "no_buses": "**I found no buses from there in the next 3 hours.**",
        "no_direct_bus": "**I found no direct bus in the next 3 hours.**\nTry asking by train or metro.",
        "unknown_stop": "**I couldn't find a bus stop called “{name}”.**\nPlease check the name and send it again.",
        "bus_board": "Buses from {a}",
        "bus": "Bus {r}",
        "live_time": "Live time",
        "bus_live": "Live times are estimates. The rest are from the timetable, so be a few minutes early.",
        "bus_timetable": "From the timetable, not live. Be a few minutes early.",
        "no_route": "**I found no train or metro for that trip around that time.**\nTry another time, such as “at 9 am”.",
        "down": "**I can't look up times right now.**\nPlease try again in a few minutes.",
        "failed": "**Sorry, that didn't work.**\nPlease try again.",
        "only_these": "I can read text, voice notes and location pins.",
        "long_voice": "**That voice note is too long.**\nPlease keep it under {n} seconds.",
        "not_yet": "**I can't do that yet.**\nI can tell you train, metro and bus times.",
        "off_topic": "**I can only help with public transport in Mumbai.**\nAsk me something like “Dadar to Thane”.",
        "help": "**Here is what I can do**\n\n🚆 **Plan a trip**\n“Dadar to Thane”\n\n🕒 **Next train, metro or bus**\n“next bus from Powai”\n\n🚌 **Where the bus is now**\n“where is bus 332”\n\n🗺️ **Plan a day out**\n“plan a day: Gateway of India, Haji Ali and Juhu Beach”\n\n🏛️ **Places to see**\n“what can I see near Colaba?”\n\n📍 **What is near you**\nSend your location with 📎\n\n⏰ **Reminder**\n“remind me 10 minutes before”\n\n🎟️ **Fare**\n“Andheri to Ghatkopar ticket price”\n\n⚠️ **Metro closures**\n“is the metro running?”\n\nType it, or send a voice note.",
    },
    "hi": {
        "privacy": "आपकी गोपनीयता",
        "priv_words": "आपके मैसेज: आप क्या पूछ रहे हैं, यह समझने के लिए Google का AI इन्हें पढ़ता है। उसे देर लगे, तो Groq या OpenRouter भी इन्हें पढ़ता है। टेस्टिंग के दौरान Google इन्हें अपने पास रख सकता है, लोगों को पढ़ने दे सकता है और अपने प्रोडक्ट सुधारने में इस्तेमाल कर सकता है। कृपया कोई निजी बात न भेजें।",
        "priv_place": "आपकी लोकेशन: मैं इसका इस्तेमाल सिर्फ़ आपको जवाब देने के लिए करता हूँ। इसे न कभी सेव करता हूँ, न किसी AI को भेजता हूँ।",
        "priv_kept": "मैं क्या याद रखता हूँ: • आपका पिछला सवाल और लोकेशन: लगभग 10 मिनट\n• आपके रिमाइंडर, एन्क्रिप्ट करके: भेजे या हटाए जाने तक\n• आज आपने कितने सवाल पूछे: आधी रात तक",
        "priv_delete": "मेरा डेटा हटाएँ: /delete भेजें। सवालों की गिनती को छोड़कर सब कुछ हट जाएगा।",
        "deleted": "**मैंने आपका पिछला सवाल, आपकी लोकेशन और आपके सभी रिमाइंडर हटा दिए हैं।**",
        "deleted_not": "मैसेज भी हटाने हों, तो Telegram में यह चैट डिलीट करें। Google और दूसरी AI सेवाओं को जो मिल चुका है, उसे मैं नहीं हटा सकता।",
        "slow_down": "**आपने एक साथ बहुत सारे सवाल पूछ लिए हैं।**\nकृपया एक मिनट बाद फिर से पूछें।",
        "enough_today": "**आज के लिए {n} सवालों की सीमा पूरी हो गई है।**\nआप आधी रात के बाद फिर से पूछ सकते हैं। आपके रिमाइंडर फिर भी आएँगे।",
        "menu_location": "आपके आस-पास क्या है",
        "menu_privacy": "आपके डेटा का क्या होता है",
        "menu_delete": "मेरा डेटा हटाएँ",
        "btn_ticket": "🎟️ टिकट खरीदें",
        "ticket_train": "🎟️ ट्रेन का टिकट",
        "ticket_metro": "🎟️ मेट्रो {n} का टिकट",
        "fare_classes": "₹{p} · फ़र्स्ट क्लास ₹{f}",
        "fare_ac": "AC ₹{p}",
        "fare_ac_or": "AC ₹{p} · साधारण ट्रेन ₹{o}",
        "fare_bus": "{x} + बस का किराया",
        "hour": "1 घंटा {n} मिनट",
        "al_line": "सेवा बंद",
        "al_closed": "{x} बंद",
        "al_delays": "गाड़ियाँ देरी से",
        "al_changed": "सेवा में बदलाव",
        "al_notice": "सूचना",
        "al_normal": "सेवा फिर से सामान्य",
        "al_from": "{t} बजे से",
        "al_post": "उनकी पोस्ट",
        "al_via": "{x} के ज़रिए",
        "metro_all": "मेट्रो",
        "no_alerts": "**मुझे {x} के बंद होने या देरी से चलने की कोई सूचना नहीं मिली है।**",
        "no_alerts_all": "**मुझे मेट्रो के बंद होने या देरी से चलने की कोई सूचना नहीं मिली है।**",
        "no_notices_short": "मुझे मेट्रो के बंद होने या देरी से चलने की कोई सूचना नहीं मिली है।",
        "alerts_down": "**मैं अभी मेट्रो की सूचनाएँ नहीं देख पा रहा हूँ।**",
        "no_source": "मुझे {x} की सूचनाएँ नहीं मिलतीं।",
        "their_posts": "हो सकता है कि हर सूचना मुझ तक न पहुँचे। मेट्रो की अपनी पोस्ट यहाँ देखें:\n{x}",
        "ask_trip": "लोकल ट्रेनों और बसों की सूचनाएँ मुझे नहीं मिलतीं। अपने सफ़र के बारे में पूछें, जैसे “कुर्ला से वाशी”, तो मैं लाइव देरी देखकर बताऊँगा।",
        "old_reminder": "यह रिमाइंडर पहले ही भेजा जा चुका है या हटा दिया गया है।",
        "btn_remind": "⏰ याद दिलाएँ",
        "btn_cancel": "❌ रिमाइंडर हटाएँ",
        "remind_set": "{t} बजे का|रिमाइंडर लग गया",
        "remind_at": "मैं आपको {t} बजे मैसेज भेजूँगा।",
        "remind_before": "गाड़ी छूटने से {n} मिनट पहले मैं आपको मैसेज भेजूँगा।",
        "remind_door": "आपको {t} बजे निकलना होगा। उससे {n} मिनट पहले मैं आपको मैसेज भेजूँगा।",
        "remind_now_set": "गाड़ी छूटने के समय मैं आपको मैसेज भेजूँगा।",
        "leaves_in": "{n} मिनट में छूटेगी",
        "set_off_in": "{n} मिनट में निकलें",
        "leaves_now": "अभी छूट रही है",
        "missed": "**माफ़ कीजिए, यह रिमाइंडर देर से आया।**\nगाड़ी शायद छूट चुकी है।",
        "train_cancelled": "**यह गाड़ी रद्द है।**\nअगली गाड़ी के बारे में मुझसे पूछें।",
        "leaves_live": "लाइव: {t} बजे छूटेगी",
        "no_reminders": "**आपका कोई रिमाइंडर नहीं है।**\nलगाने के लिए मुझसे किसी सफ़र के बारे में पूछें और “⏰ याद दिलाएँ” दबाएँ।",
        "your_reminders": "आपके रिमाइंडर",
        "reminder_off": "रिमाइंडर हटा दिया गया है।",
        "too_soon": "**{t} बजे की गाड़ी के लिए अब इतना समय नहीं बचा है।**\nआपको {n} मिनट में निकलना होगा।",
        "too_many": "**आपके {n} रिमाइंडर पहले से लगे हैं।**\nपहले उनमें से एक हटाएँ: “मेरे रिमाइंडर” लिखें।",
        "nearest_time": "{asked} बजे की कोई गाड़ी नहीं मिली। सबसे नज़दीकी गाड़ी {t} बजे की है।",
        "none_then": "**{asked} बजे के आसपास कोई गाड़ी नहीं मिली।**\nसबसे नज़दीकी गाड़ी {t} बजे की है, इसलिए मैंने रिमाइंडर नहीं लगाया।",
        "metro_often": "**मेट्रो हर {n} मिनट में आती है।**\nअगली मेट्रो के लिए रिमाइंडर की ज़रूरत नहीं है। बाद की मेट्रो के लिए समय बताएँ।",
        "btn_auto": "🛺 ऑटो या टैक्सी से",
        "with_auto": "बस की जगह ऑटो या टैक्सी लेंगे, तो {t} बजे पहुँचेंगे।",
        "with_auto_leave": "बस की जगह ऑटो या टैक्सी लेंगे, तो {t} बजे निकल सकते हैं।",
        "no_direct_short": "कोई सीधी बस नहीं है, इसलिए इस सफ़र में ट्रेन या मेट्रो भी है।",
        "near_live": "लाइव समय अनुमानित हैं। बाकी समय टाइमटेबल से हैं।",
        "early_short": "समय से {n} मिनट पहले ({t})",
        "live_short": "लाइव",
        "tap_place": "नक्शे पर देखने के लिए किसी जगह पर टैप करें।",
        "directions": "रास्ता देखें",
        "kind_train": "रेलवे स्टेशन",
        "kind_metro": "मेट्रो स्टेशन",
        "kind_bus": "बस स्टॉप",
        "on_foot": "पैदल {t}",
        "btn_services": "🏥 अस्पताल, पुलिस",
        "late_short": "{n} मिनट की देरी ({t})",
        "emergency": "आपातकाल: **112** · एम्बुलेंस: **108**",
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
        "near_you": "आपके पास",
        "near": "{x} के पास",
        "by_auto": "{far}, ऑटो से लगभग {t}",
        "no_more": "अगले कुछ घंटों में यहाँ से कोई गाड़ी नहीं है।",
        "where_to": "**आपको कहाँ जाना है?**\nजगह का नाम भेजें, जैसे “दादर”।",
        "share": "**अपनी लोकेशन भेजें**\n📎 दबाएँ, फिर Location चुनें। मैं बताऊँगा कि आस-पास क्या है। या किसी जगह का नाम भेजें।",
        "share_tap": "**अपनी लोकेशन भेजें**\nनीचे का बटन दबाएँ। मैं आपके आस-पास के स्टेशन और बसें दिखाऊँगा।\nया किसी जगह का नाम भेजें, जैसे “दादर”।",
        "send_location": "📍 मेरी लोकेशन भेजें",
        "nothing_near": "**मुझे वहाँ आस-पास कोई स्टेशन या बस स्टॉप नहीं मिला।**\nमैं मुंबई, ठाणे, नवी मुंबई और लोकल ट्रेन की लाइनों की जानकारी देता हूँ।",
        "too_near": "**{a} और {b} पास-पास हैं।**\nट्रेन लेने की ज़रूरत नहीं है। पैदल जाएँ, या बस या ऑटो लें।",
        "metres": "{n} मीटर",
        "km": "{n} किमी",
        "via": "{x} होकर: {t}",
        "via_later": "{x} होकर जाने पर|{t} देर से पहुँचेंगे।",
        "via_same": "दोनों रास्तों से एक ही समय पर पहुँचेंगे।",
        "via_leave": "{x} होकर जाने के लिए|{t} पहले निकलना होगा।",
        "via_best": "सबसे तेज़ रास्ता भी {x} होकर ही जाता है।",
        "no_via": "उस समय के आसपास {x} होकर जाने वाला कोई रास्ता नहीं मिला। इसके बिना सबसे अच्छा रास्ता यह है।",
        "via_bus": "मैं सिर्फ़ सीधी बसें देख सकता हूँ, {x} होकर जाने वाली नहीं।",
        "unknown_via": "**मुझे “{name}” नाम का कोई स्टेशन नहीं मिला।**\nजहाँ से होकर जाना है, उसका नाम फिर से लिखें, जैसे “ठाणे होकर”।",
        "leave": "{a} बजे निकलें,|{b} बजे पहुँचेंगे",
        "leave_late": "{a} बजे निकलें,|{b} बजे या उसके बाद पहुँचेंगे",
        "bus_times": "{a} बजे छूटेगी,|{b} बजे पहुँचेंगे",
        "row": "{t} की {x},|{b} बजे पहुँचेंगे",
        "take": "{x} पकड़ें",
        "take_from": "{a} से|{x} पकड़ें",
        "take_bus": "{t} बजे बस {r} पकड़ें",
        "at_time": "{t} की {x}",
        "bus_at_time": "{t} की {x}",
        "called_from": "{a} से|{x}",
        "local": "{x} लोकल",
        "local_ac": "{x} AC लोकल",
        "metro": "मेट्रो",
        "monorail": "मोनोरेल",
        "line": "लाइन {n}",
        "then": "फिर {x}",
        "from": "{x} से",
        "from_to": "{a} से|{b} तक",
        "get_off": "{x} पर|{t} बजे उतरें",
        "walk": "{x} तक|{n} मिनट पैदल चलें",
        "walk_train": "{x} स्टेशन तक|{n} मिनट पैदल चलें",
        "walk_metro": "{x} मेट्रो स्टेशन तक|{n} मिनट पैदल चलें",
        "walk_line": "{x} के प्लेटफ़ॉर्म तक|{n} मिनट पैदल चलें",
        "walk_bus": "{x} बस स्टॉप तक|{n} मिनट पैदल चलें",
        "auto": "ऑटो या टैक्सी से|{x} तक जाएँ",
        "auto_train": "ऑटो या टैक्सी से|{x} स्टेशन तक जाएँ",
        "auto_metro": "ऑटो या टैक्सी से|{x} मेट्रो स्टेशन तक जाएँ",
        "far": "{far}, लगभग {t}",
        "away_auto": "{x} से {station} स्टेशन {far} दूर है। ऑटो या टैक्सी से लगभग {t} लगेंगे।",
        "away_walk": "{x} से {station} स्टेशन तक पैदल {t} लगेंगे।",
        "away_pin_auto": "{station} स्टेशन आपसे {far} दूर है। ऑटो या टैक्सी से लगभग {t} लगेंगे।",
        "away_pin_walk": "{station} स्टेशन तक आपको पैदल {t} लगेंगे।",
        "later": "अगली गाड़ियाँ",
        "earlier": "इससे पहले की गाड़ियाँ",
        "another": "दूसरा रास्ता: {x}",
        "change": "1 बार गाड़ी बदलें",
        "changes": "{n} बार गाड़ी बदलें",
        "line_towards": "{line}, {x} की ओर",
        "fastest": "सबसे कम समय: {x}",
        "minutes": "{n} मिनट",
        "hours": "{h} घंटे {n} मिनट",
        "hours_only": "{h} घंटे",
        "direct": "सीधी गाड़ी",
        "bus_faster": "बस {r} से शायद जल्दी पहुँचेंगे",
        "around": "लगभग {t}",
        "bus_unsure": "सिर्फ़ टाइमटेबल का समय है,|हो सकता है कि बस न आए",
        "one_hour": "1 घंटा",
        "day_0": "सोमवार",
        "day_1": "मंगलवार",
        "day_2": "बुधवार",
        "day_3": "गुरुवार",
        "day_4": "शुक्रवार",
        "day_5": "शनिवार",
        "day_6": "रविवार",
        "btn_where": "📍 {t} की बस {r} कहाँ है?",
        "btn_follow": "🗺️ मैप पर बस को देखते रहें",
        "btn_stop_map": "⏹️ लाइव मैप बंद करें",
        "last_near": "पिछली लोकेशन:|{x} के पास",
        "seen_now": "अभी-अभी",
        "seen_ago": "{n} मिनट पहले",
        "stops_left": "{n} स्टॉप दूर",
        "one_stop_left": "1 स्टॉप दूर",
        "at_your_stop": "आपके स्टॉप पर",
        "comes_at": "{x} पर|लगभग {t} बजे पहुँचेगी",
        "live_from": "लाइव डेटा: {x}, {y} से",
        "map_moves": "ऊपर का मैप बस के साथ चलता रहेगा।",
        "map_ended": "लाइव मैप बंद हो गया है।",
        "bus_passed": "**यह बस आपके स्टॉप पर पहुँच गई है या आगे निकल चुकी है।**",
        "bus_lost": "**इस बस की लोकेशन अभी नहीं मिल रही है।**\nकृपया अगली बस के लिए फिर से पूछें।",
        "not_sending": "ये बसें अभी कहाँ हैं, यह पता नहीं चल रहा है।",
        "running": "बस {r} अभी कहाँ है",
        "none_running": "**बस {r} की लोकेशन अभी नहीं मिल रही है।**",
        "ask_route": "**कौन सी बस?**\nबस का नंबर और अपना स्टॉप भेजें, जैसे “कुर्ला स्टेशन से बस 332”।",
        "ask_stop": "**आप किस स्टॉप पर हैं?**\nस्टॉप का नाम या अपनी लोकेशन भेजें, मैं बता दूँगा कि बस कब आएगी।",
        "metro_no_live": "**मुंबई की कोई भी मेट्रो अपनी ट्रेनों की लाइव लोकेशन नहीं बताती।**\nइसलिए मैं सिर्फ़ टाइमटेबल से बता सकता हूँ।",
        "should_be": "{t} की मेट्रो, {x} की ओर: अभी {y} के पास होनी चाहिए",
        "plan": "आपका प्लान: {n} जगहें",
        "plan_one": "आपका प्लान: 1 जगह",
        "plan_times": "{a} बजे शुरू,|लगभग {b} बजे ख़त्म",
        "plan_from": "{x} से",
        "plan_to": "{x}|{a} तक",
        "plan_leave": "{t} बजे निकलें",
        "plan_walk": "लगभग {t} पैदल",
        "plan_auto": "ऑटो या टैक्सी, लगभग {t}",
        "plan_reach": "लगभग {t} बजे पहुँचेंगे",
        "plan_stay": "{t} रुकेंगे",
        "plan_fare": "ट्रेन और मेट्रो का किराया ₹{p}",
        "plan_order": "जगहों का क्रम ऐसा रखा है कि सफ़र सबसे कम हो।",
        "plan_hour": "जहाँ आपने समय नहीं बताया, वहाँ रुकने का समय मैंने अंदाज़े से रखा है। बदलने के लिए कहें “{x} पर 2 घंटे”।",
        "plan_order_open": "जगहों का क्रम ऐसा रखा है कि वे खुली मिलें।",
        "plan_picked": "ये जगहें मैंने चुनी हैं। बदलने के लिए कहें “{x} छोड़ दो”, या जोड़ने के लिए किसी और जगह का नाम भेजें।",
        "plan_tap": "पूरा रास्ता देखने के लिए जगह पर टैप करें।",
        "plan_late": "यह प्लान {t} बजे के बाद ख़त्म होगा। कोई जगह छोड़ दें, या कम समय रुकें।",
        "plan_most": "मैं एक बार में {n} जगहों का प्लान बना सकता हूँ, इसलिए ये छोड़ दी हैं: {x}।",
        "plan_unknown": "यह नहीं मिला: {x}। इसे प्लान में नहीं रखा है।",
        "plan_far": "यहाँ का रास्ता नहीं बता सकता: {x}। इसके पास कोई स्टेशन या बस स्टॉप नहीं मिला।",
        "sights": "मुंबई में {w}",
        "sights_near": "{x} के पास {w}",
        "sights_near_you": "आपके पास {w}",
        "sights_any": "घूमने की जगहें",
        "sights_beach": "समुद्र किनारे की जगहें",
        "sights_temple": "मंदिर",
        "sights_religious": "धार्मिक स्थल",
        "sights_museum": "म्यूज़ियम और गैलरी",
        "sights_nature": "पार्क और हरियाली",
        "sights_market": "बाज़ार",
        "sights_history": "ऐतिहासिक जगहें",
        "sights_kids": "बच्चों के लिए जगहें",
        "sight_hours": "{a} से {b} बजे तक",
        "sight_always": "पूरे दिन खुला",
        "sight_stay": "लगभग {t}",
        "sight_free": "टिकट नहीं लगता",
        "sight_away": "{d} दूर",
        "sight_ferry": "सिर्फ़ फ़ेरी से, इसलिए रास्ता नहीं बता सकता",
        "sight_far": "पास में कोई स्टेशन या बस स्टॉप नहीं है",
        "sight_check": "जाने से पहले समय और टिकट की जानकारी जाँच लें: {x}।",
        "sight_closed": "{d} को बंद",
        "sight_shut": "ख़बर है कि यह अभी बंद है",
        "sight_opens": "खुलने का समय: {t}",
        "sight_closes": "बंद होने का समय: {t}",
        "no_sights": "**उस समय कोई मशहूर जगह खुली नहीं मिली।**\nकोई और दिन, या मुंबई का कोई और इलाक़ा पूछें।",
        "sights_start": "**क्या पूरा रास्ता बता दूँ?**\nआप कहाँ से निकलेंगे, यह भेजें: जगह का नाम, या 📎 से अपनी लोकेशन।",
        "btn_day": "🗺️ इसका प्लान बनाएँ",
        "ask_stops": "**आप कौन सी जगहें देखना चाहते हैं?**\nज़्यादा से ज़्यादा {n} नाम भेजें, जैसे “गेटवे ऑफ़ इंडिया, हाजी अली और जुहू बीच”।",
        "btn_later": "⏩ बाद की गाड़ियाँ",
        "btn_back": "↩️ वापसी का सफ़र",
        "btn_bus": "🚌 बस से",
        "btn_train": "🚆 ट्रेन या मेट्रो से",
        "old_button": "यह पुराने सवाल का बटन है। कृपया फिर से पूछें।",
        "board": "{a} से अगली गाड़ियाँ",
        "today": "आज",
        "tomorrow": "कल",
        "faster": "गाड़ी बदलकर जल्दी: {x}",
        "towards": "{x}|की ओर",
        "timetable": "ये समय टाइमटेबल से हैं, लाइव नहीं।",
        "with_live": "देरी की लाइव जानकारी RailRadar का अनुमान है। बाकी समय टाइमटेबल से हैं।",
        "late": "{n} मिनट की देरी, {t} बजे छूटेगी",
        "early": "समय से {n} मिनट पहले, {t} बजे छूटेगी",
        "on_time": "समय पर",
        "platform": "प्लेटफ़ॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "पहली गाड़ी देरी से है,|इसलिए यह छूट सकती है",
        "miss_short": "अगली गाड़ी छूट सकती है",
        "way_back": "ये गाड़ियाँ आपके {t} बजे पहुँचने के बाद की हैं। किसी और समय की गाड़ियों के लिए समय बताएँ।",
        "heard": "आपने कहा: {text}",
        "ask_origin": "**आप कहाँ से निकलेंगे?**\nस्टेशन या जगह का नाम भेजें, या 📎 दबाकर अपनी लोकेशन भेजें।",
        "ask_destination": "**आपको कहाँ जाना है?**\nस्टेशन या जगह का नाम भेजें, जैसे “ठाणे”।",
        "unknown": "**मुझे “{name}” नाम का कोई स्टेशन नहीं मिला।**\nकृपया नाम देखकर फिर से भेजें।",
        "same": "**दोनों जगहें एक ही हैं।**\nआपको कहाँ जाना है?",
        "no_bus": "**मैं अभी बसों के समय नहीं देख पा रहा हूँ।**\nट्रेन या मेट्रो के बारे में पूछें।",
        "no_buses": "**अगले 3 घंटों में वहाँ से चलने वाली कोई बस नहीं मिली।**",
        "no_direct_bus": "**अगले 3 घंटों में कोई सीधी बस नहीं मिली।**\nट्रेन या मेट्रो के बारे में पूछकर देखें।",
        "unknown_stop": "**मुझे “{name}” नाम का कोई बस स्टॉप नहीं मिला।**\nकृपया नाम देखकर फिर से भेजें।",
        "bus_board": "{a} से चलने वाली बसें",
        "bus": "बस {r}",
        "live_time": "लाइव समय",
        "bus_live": "लाइव समय अनुमानित हैं। बाकी समय टाइमटेबल के अनुसार हैं, इसलिए कुछ मिनट पहले पहुँचें।",
        "bus_timetable": "ये समय टाइमटेबल के अनुसार हैं, लाइव नहीं। कुछ मिनट पहले पहुँचें।",
        "no_route": "**उस समय के आसपास इस सफ़र के लिए कोई ट्रेन या मेट्रो नहीं मिली।**\nकिसी और समय के लिए पूछें, जैसे “सुबह 9 बजे”।",
        "down": "**मैं अभी समय नहीं देख पा रहा हूँ।**\nकृपया कुछ मिनट बाद फिर से कोशिश करें।",
        "failed": "**माफ़ कीजिए, यह नहीं हो पाया।**\nकृपया फिर से कोशिश करें।",
        "only_these": "मैं टेक्स्ट, वॉइस नोट और लोकेशन समझ सकता हूँ।",
        "long_voice": "**यह वॉइस नोट बहुत लंबा है।**\nकृपया {n} सेकंड से छोटा भेजें।",
        "not_yet": "**मैं अभी यह नहीं कर सकता।**\nमैं ट्रेन, मेट्रो और बस के समय बता सकता हूँ।",
        "off_topic": "**मैं सिर्फ़ मुंबई के सार्वजनिक परिवहन के बारे में मदद कर सकता हूँ।**\nमुझसे कुछ ऐसा पूछें: “दादर से ठाणे”।",
        "help": "**मैं इनमें मदद कर सकता हूँ**\n\n🚆 **कहीं जाना हो**\n“दादर से ठाणे”\n\n🕒 **अगली ट्रेन, मेट्रो या बस**\n“पवई से अगली बस”\n\n🚌 **बस अभी कहाँ है**\n“बस 332 कहाँ है?”\n\n🗺️ **दिन भर का प्लान**\n“गेटवे ऑफ़ इंडिया, हाजी अली और जुहू बीच घूमना है”\n\n🏛️ **घूमने की जगहें**\n“दादर के पास क्या देख सकते हैं?”\n\n📍 **आस-पास क्या है**\n📎 दबाकर अपनी लोकेशन भेजें\n\n⏰ **रिमाइंडर**\n“10 मिनट पहले याद दिलाना”\n\n🎟️ **किराया**\n“अंधेरी से घाटकोपर का टिकट कितने का है?”\n\n⚠️ **मेट्रो बंद तो नहीं**\n“क्या मेट्रो चल रही है?”\n\nलिखकर या बोलकर पूछें।",
    },
    "mr": {
        "privacy": "तुमची गोपनीयता",
        "priv_words": "तुमचे मेसेज: तुम्ही काय विचारत आहात हे समजून घेण्यासाठी Google चा AI ते वाचतो. त्याला उशीर झाला, तर Groq किंवा OpenRouter देखील ते वाचतो. चाचणीच्या काळात Google ते स्वतःकडे ठेवू शकते, लोकांना वाचू देऊ शकते आणि आपली उत्पादने सुधारण्यासाठी वापरू शकते. कृपया खाजगी काही पाठवू नका.",
        "priv_place": "तुमचे लोकेशन: मी ते फक्त तुम्हाला उत्तर देण्यासाठी वापरतो. ते कधीही सेव्ह करत नाही किंवा कोणत्याही AI कडे पाठवत नाही.",
        "priv_kept": "मी काय लक्षात ठेवतो: • तुमचा शेवटचा प्रश्न आणि लोकेशन: सुमारे 10 मिनिटे\n• तुमच्या आठवणी, एन्क्रिप्ट करून: पाठवल्या किंवा रद्द केल्या जाईपर्यंत\n• आज तुम्ही किती प्रश्न विचारले: मध्यरात्रीपर्यंत",
        "priv_delete": "माझा डेटा हटवा: /delete पाठवा. प्रश्नांची संख्या सोडून सर्व काही हटवले जाईल.",
        "deleted": "**मी तुमचा शेवटचा प्रश्न, तुमचे लोकेशन आणि तुमच्या सर्व आठवणी हटवल्या आहेत.**",
        "deleted_not": "मेसेजही हटवायचे असतील, तर Telegram मध्ये ही चॅट डिलीट करा. Google आणि इतर AI सेवांना जे आधीच मिळाले आहे, ते मी हटवू शकत नाही.",
        "slow_down": "**तुम्ही एकाच वेळी खूप प्रश्न विचारले आहेत.**\nकृपया एका मिनिटाने पुन्हा विचारा.",
        "enough_today": "**आजची {n} प्रश्नांची मर्यादा पूर्ण झाली आहे.**\nतुम्ही मध्यरात्रीनंतर पुन्हा विचारू शकता. तुमच्या आठवणी मात्र येतील.",
        "menu_location": "तुमच्या जवळ काय आहे",
        "menu_privacy": "तुमच्या डेटाचे काय होते",
        "menu_delete": "माझा डेटा हटवा",
        "btn_ticket": "🎟️ तिकीट काढा",
        "ticket_train": "🎟️ ट्रेनचे तिकीट",
        "ticket_metro": "🎟️ मेट्रो {n} चे तिकीट",
        "fare_classes": "₹{p} · फर्स्ट क्लास ₹{f}",
        "fare_ac": "AC ₹{p}",
        "fare_ac_or": "AC ₹{p} · साधी लोकल ₹{o}",
        "fare_bus": "{x} + बसचे भाडे",
        "hour": "1 तास {n} मिनिटे",
        "al_line": "सेवा बंद",
        "al_closed": "{x} बंद",
        "al_delays": "गाड्या उशिराने",
        "al_changed": "सेवेत बदल",
        "al_notice": "सूचना",
        "al_normal": "सेवा पुन्हा सुरळीत",
        "al_from": "{t} वाजल्यापासून",
        "al_post": "त्यांची पोस्ट",
        "al_via": "{x} मार्फत",
        "metro_all": "मेट्रो",
        "no_alerts": "**मला {x} बंद असल्याची किंवा उशिराने धावत असल्याची सूचना मिळालेली नाही.**",
        "no_alerts_all": "**मला मेट्रो बंद असल्याची किंवा उशिराने धावत असल्याची सूचना मिळालेली नाही.**",
        "no_notices_short": "मला मेट्रो बंद असल्याची किंवा उशिराने धावत असल्याची सूचना मिळालेली नाही.",
        "alerts_down": "**मला आत्ता मेट्रोच्या सूचना पाहता येत नाहीत.**",
        "no_source": "मला {x} च्या सूचना मिळत नाहीत.",
        "their_posts": "प्रत्येक सूचना माझ्यापर्यंत पोहोचेलच असे नाही. मेट्रोच्या स्वतःच्या पोस्ट इथे पहा:\n{x}",
        "ask_trip": "लोकल ट्रेन आणि बसच्या सूचना मला मिळत नाहीत. तुमच्या प्रवासाबद्दल विचारा, उदा. “कुर्ला ते वाशी”, म्हणजे मी लाइव्ह उशीर पाहून सांगेन.",
        "old_reminder": "ही आठवण आधीच पाठवली आहे किंवा रद्द केली आहे.",
        "btn_remind": "⏰ आठवण करून द्या",
        "btn_cancel": "❌ आठवण रद्द करा",
        "remind_set": "{t} ची|आठवण लावली",
        "remind_at": "मी तुम्हाला {t} वाजता मेसेज पाठवेन.",
        "remind_before": "गाडी सुटण्याच्या {n} मिनिटे आधी मी तुम्हाला मेसेज पाठवेन.",
        "remind_door": "तुम्हाला {t} वाजता निघावे लागेल. त्याच्या {n} मिनिटे आधी मी तुम्हाला मेसेज पाठवेन.",
        "remind_now_set": "गाडी सुटण्याच्या वेळी मी तुम्हाला मेसेज पाठवेन.",
        "leaves_in": "{n} मिनिटांत सुटेल",
        "set_off_in": "{n} मिनिटांत निघा",
        "leaves_now": "आता सुटत आहे",
        "missed": "**माफ करा, ही आठवण उशिरा आली.**\nगाडी बहुधा सुटली आहे.",
        "train_cancelled": "**ही गाडी रद्द आहे.**\nपुढच्या गाडीबद्दल मला विचारा.",
        "leaves_live": "लाइव्ह: {t} वाजता सुटेल",
        "no_reminders": "**तुमची कोणतीही आठवण लावलेली नाही.**\nलावण्यासाठी मला एखाद्या प्रवासाबद्दल विचारा आणि “⏰ आठवण करून द्या” दाबा.",
        "your_reminders": "तुमच्या आठवणी",
        "reminder_off": "आठवण रद्द केली आहे.",
        "too_soon": "**{t} वाजताच्या गाडीसाठी आता तेवढा वेळ उरलेला नाही.**\nतुम्हाला {n} मिनिटांत निघावे लागेल.",
        "too_many": "**तुम्ही आधीच {n} आठवणी लावल्या आहेत.**\nआधी त्यातील एक रद्द करा: “माझ्या आठवणी” लिहा.",
        "nearest_time": "{asked} वाजताची गाडी सापडली नाही. सर्वात जवळची गाडी {t} वाजता आहे.",
        "none_then": "**{asked} वाजताच्या आसपास गाडी सापडली नाही.**\nसर्वात जवळची गाडी {t} वाजता आहे, म्हणून मी आठवण लावली नाही.",
        "metro_often": "**मेट्रो दर {n} मिनिटांनी येते.**\nपुढच्या मेट्रोसाठी आठवणीची गरज नाही. नंतरच्या मेट्रोसाठी वेळ सांगा.",
        "btn_auto": "🛺 रिक्षा किंवा टॅक्सीने",
        "with_auto": "बसऐवजी रिक्षा किंवा टॅक्सी घेतल्यास {t} वाजता पोहोचाल.",
        "with_auto_leave": "बसऐवजी रिक्षा किंवा टॅक्सी घेतल्यास {t} वाजता निघू शकता.",
        "no_direct_short": "थेट बस नाही, त्यामुळे या प्रवासात ट्रेन किंवा मेट्रोही आहे.",
        "near_live": "लाइव्ह वेळा अंदाजे आहेत. बाकी वेळा वेळापत्रकातील आहेत.",
        "early_short": "वेळेच्या {n} मिनिटे आधी ({t})",
        "live_short": "लाइव्ह",
        "tap_place": "नकाशावर पाहण्यासाठी ठिकाणावर दाबा.",
        "directions": "मार्ग पहा",
        "kind_train": "रेल्वे स्थानक",
        "kind_metro": "मेट्रो स्थानक",
        "kind_bus": "बस स्टॉप",
        "on_foot": "चालत {t}",
        "btn_services": "🏥 रुग्णालय, पोलीस",
        "late_short": "{n} मिनिटे उशीर ({t})",
        "emergency": "आपत्कालीन: **112** · रुग्णवाहिका: **108**",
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
        "near_you": "तुमच्या जवळ",
        "near": "{x} जवळ",
        "by_auto": "{far}, रिक्षाने सुमारे {t}",
        "no_more": "पुढच्या काही तासांत इथून गाडी नाही.",
        "where_to": "**तुम्हाला कुठे जायचे आहे?**\nठिकाणाचे नाव पाठवा, उदा. “दादर”.",
        "share": "**तुमचे लोकेशन पाठवा**\n📎 दाबा, मग Location निवडा. जवळ काय आहे ते मी सांगेन. किंवा ठिकाणाचे नाव पाठवा.",
        "share_tap": "**तुमचे लोकेशन पाठवा**\nखालचे बटण दाबा. मी तुमच्या जवळची स्थानके आणि बस दाखवेन.\nकिंवा ठिकाणाचे नाव पाठवा, उदा. “दादर”.",
        "send_location": "📍 माझे लोकेशन पाठवा",
        "nothing_near": "**तिथे जवळ मला स्थानक किंवा बस स्टॉप सापडला नाही.**\nमी मुंबई, ठाणे, नवी मुंबई आणि लोकल ट्रेनच्या मार्गांची माहिती देतो.",
        "too_near": "**{a} आणि {b} जवळजवळ आहेत.**\nट्रेनची गरज नाही. चालत जा, किंवा बस किंवा रिक्षा घ्या.",
        "metres": "{n} मीटर",
        "km": "{n} किमी",
        "via": "{x} मार्गे: {t}",
        "via_later": "{x} मार्गे गेल्यास|{t} उशिरा पोहोचाल.",
        "via_same": "दोन्ही मार्गांनी एकाच वेळी पोहोचाल.",
        "via_leave": "{x} मार्गे जाण्यासाठी|{t} आधी निघावे लागेल.",
        "via_best": "सर्वात जलद मार्गही {x} मार्गेच जातो.",
        "no_via": "त्या वेळेच्या आसपास {x} मार्गे जाता येईल असा मार्ग सापडला नाही. त्याशिवाय सर्वात चांगला मार्ग हा आहे.",
        "via_bus": "मी फक्त थेट बस पाहू शकतो, {x} मार्गे जाणाऱ्या नाही.",
        "unknown_via": "**“{name}” नावाचे स्थानक सापडले नाही.**\nज्या मार्गे जायचे आहे त्याचे नाव पुन्हा लिहा, उदा. “ठाणे मार्गे”.",
        "leave": "{a} वाजता निघा,|{b} वाजता पोहोचाल",
        "leave_late": "{a} वाजता निघा,|{b} वाजता किंवा नंतर पोहोचाल",
        "bus_times": "{a} वाजता सुटेल,|{b} वाजता पोहोचाल",
        "row": "{t} ची {x},|{b} ला पोहोचाल",
        "take": "{x} पकडा",
        "take_from": "{a} येथून|{x} पकडा",
        "take_bus": "{t} वाजता बस {r} पकडा",
        "at_time": "{t} ची {x}",
        "bus_at_time": "{t} ची {x}",
        "called_from": "{a} येथून|{x}",
        "local": "{x} लोकल",
        "local_ac": "{x} AC लोकल",
        "metro": "मेट्रो",
        "monorail": "मोनोरेल",
        "line": "मार्ग {n}",
        "then": "मग {x}",
        "from": "{x} येथून",
        "from_to": "{a} येथून|{b} पर्यंत",
        "get_off": "{x} येथे|{t} वाजता उतरा",
        "walk": "{x} पर्यंत|{n} मिनिटे चाला",
        "walk_train": "{x} स्थानकापर्यंत|{n} मिनिटे चाला",
        "walk_metro": "{x} मेट्रो स्थानकापर्यंत|{n} मिनिटे चाला",
        "walk_line": "{x}: प्लॅटफॉर्मपर्यंत|{n} मिनिटे चाला",
        "walk_bus": "{x} बस स्टॉपपर्यंत|{n} मिनिटे चाला",
        "auto": "रिक्षा किंवा टॅक्सीने|{x} पर्यंत जा",
        "auto_train": "रिक्षा किंवा टॅक्सीने|{x} स्थानकापर्यंत जा",
        "auto_metro": "रिक्षा किंवा टॅक्सीने|{x} मेट्रो स्थानकापर्यंत जा",
        "far": "{far}, सुमारे {t}",
        "away_auto": "{x} पासून {station} स्थानक {far} दूर आहे. रिक्षा किंवा टॅक्सीने सुमारे {t} लागतील.",
        "away_walk": "{x} पासून {station} स्थानकापर्यंत चालत {t} लागतील.",
        "away_pin_auto": "{station} स्थानक तुमच्यापासून {far} दूर आहे. रिक्षा किंवा टॅक्सीने सुमारे {t} लागतील.",
        "away_pin_walk": "{station} स्थानकापर्यंत चालत तुम्हाला {t} लागतील.",
        "later": "पुढच्या गाड्या",
        "earlier": "याआधीच्या गाड्या",
        "another": "दुसरा मार्ग: {x}",
        "change": "एकदा गाडी बदला",
        "changes": "{n} वेळा गाडी बदला",
        "line_towards": "{line}, दिशा: {x}",
        "fastest": "सर्वात कमी वेळ: {x}",
        "minutes": "{n} मिनिटे",
        "hours": "{h} तास {n} मिनिटे",
        "hours_only": "{h} तास",
        "direct": "थेट गाडी",
        "bus_faster": "बस {r} ने कदाचित लवकर पोहोचाल",
        "around": "अंदाजे {t}",
        "bus_unsure": "फक्त वेळापत्रकातील वेळ आहे,|बस कदाचित येणार नाही",
        "one_hour": "1 तास",
        "day_0": "सोमवार",
        "day_1": "मंगळवार",
        "day_2": "बुधवार",
        "day_3": "गुरुवार",
        "day_4": "शुक्रवार",
        "day_5": "शनिवार",
        "day_6": "रविवार",
        "btn_where": "📍 {t} ची बस {r} कुठे आहे?",
        "btn_follow": "🗺️ नकाशावर बस पाहत राहा",
        "btn_stop_map": "⏹️ लाइव्ह नकाशा थांबवा",
        "last_near": "शेवटचे लोकेशन:|{x} जवळ",
        "seen_now": "आत्ताच",
        "seen_ago": "{n} मिनिटांपूर्वी",
        "stops_left": "{n} थांबे दूर",
        "one_stop_left": "1 थांबा दूर",
        "at_your_stop": "तुमच्या थांब्यावर",
        "comes_at": "{x} येथे|अंदाजे {t} वाजता पोहोचेल",
        "live_from": "लाइव्ह डेटा: {x}, {y} कडून",
        "map_moves": "वरचा नकाशा बससोबत पुढे सरकत राहील.",
        "map_ended": "लाइव्ह नकाशा थांबला आहे.",
        "bus_passed": "**ही बस तुमच्या थांब्यावर पोहोचली आहे किंवा पुढे गेली आहे.**",
        "bus_lost": "**या बसचे लोकेशन आत्ता मिळत नाही.**\nकृपया पुढच्या बससाठी पुन्हा विचारा.",
        "not_sending": "या बस आत्ता कुठे आहेत, ते कळत नाही.",
        "running": "बस {r} आत्ता कुठे आहे",
        "none_running": "**बस {r} चे लोकेशन आत्ता मिळत नाही.**",
        "ask_route": "**कोणती बस?**\nबसचा नंबर आणि तुमचा थांबा पाठवा, उदा. “कुर्ला स्टेशनहून बस 332”.",
        "ask_stop": "**तुम्ही कोणत्या थांब्यावर आहात?**\nथांब्याचे नाव किंवा तुमचे लोकेशन पाठवा, बस कधी येईल ते मी सांगतो.",
        "metro_no_live": "**मुंबईतील कोणतीही मेट्रो आपल्या गाड्यांचे लाइव्ह लोकेशन देत नाही.**\nत्यामुळे मी फक्त वेळापत्रकावरून सांगू शकतो.",
        "should_be": "{t} ची मेट्रो, दिशा {x}: आत्ता {y} जवळ असायला हवी",
        "plan": "तुमचा प्लॅन: {n} ठिकाणे",
        "plan_one": "तुमचा प्लॅन: 1 ठिकाण",
        "plan_times": "{a} वाजता सुरू,|अंदाजे {b} वाजता पूर्ण",
        "plan_from": "{x} येथून",
        "plan_to": "{x}|{a} पर्यंत",
        "plan_leave": "{t} वाजता निघा",
        "plan_walk": "अंदाजे {t} चालत",
        "plan_auto": "रिक्षा किंवा टॅक्सी, अंदाजे {t}",
        "plan_reach": "अंदाजे {t} वाजता पोहोचाल",
        "plan_stay": "{t} थांबाल",
        "plan_fare": "ट्रेन आणि मेट्रोचे भाडे ₹{p}",
        "plan_order": "प्रवास सर्वात कमी होईल असा ठिकाणांचा क्रम लावला आहे.",
        "plan_hour": "जिथे तुम्ही वेळ सांगितली नाही, तिथे थांबण्याची वेळ मी अंदाजे धरली आहे. बदलायची असल्यास सांगा “{x} येथे 2 तास”.",
        "plan_order_open": "ठिकाणे उघडी मिळतील असा क्रम लावला आहे.",
        "plan_picked": "ही ठिकाणे मी निवडली आहेत. बदलायची असल्यास सांगा “{x} वगळा”, किंवा जोडायच्या ठिकाणाचे नाव पाठवा.",
        "plan_tap": "पूर्ण मार्ग पाहण्यासाठी ठिकाणावर टॅप करा.",
        "plan_late": "हा प्लॅन {t} नंतर पूर्ण होईल. एखादे ठिकाण वगळा, किंवा कमी वेळ थांबा.",
        "plan_most": "मी एका वेळी {n} ठिकाणांचा प्लॅन करू शकतो, म्हणून ही वगळली आहेत: {x}.",
        "plan_unknown": "हे सापडले नाही: {x}. ते प्लॅनमध्ये नाही.",
        "plan_far": "येथे जाण्याचा मार्ग सांगू शकत नाही: {x}. जवळ स्थानक किंवा बस स्टॉप सापडला नाही.",
        "sights": "मुंबईतील {w}",
        "sights_near": "{x} जवळील {w}",
        "sights_near_you": "तुमच्या जवळील {w}",
        "sights_any": "पाहण्यासारखी ठिकाणे",
        "sights_beach": "समुद्रकिनारे",
        "sights_temple": "मंदिरे",
        "sights_religious": "धार्मिक स्थळे",
        "sights_museum": "संग्रहालये आणि कलादालने",
        "sights_nature": "उद्याने आणि निसर्ग",
        "sights_market": "बाजार",
        "sights_history": "ऐतिहासिक ठिकाणे",
        "sights_kids": "मुलांसाठी ठिकाणे",
        "sight_hours": "{a} ते {b}",
        "sight_always": "दिवसभर खुले",
        "sight_stay": "अंदाजे {t}",
        "sight_free": "तिकीट नाही",
        "sight_away": "{d} दूर",
        "sight_ferry": "फक्त फेरीने, म्हणून मार्ग सांगू शकत नाही",
        "sight_far": "जवळ स्थानक किंवा बस स्टॉप नाही",
        "sight_check": "जाण्यापूर्वी वेळ आणि तिकीट तपासून घ्या: {x}.",
        "sight_closed": "{d}ी बंद",
        "sight_shut": "सध्या बंद असल्याची बातमी आहे",
        "sight_opens": "उघडण्याची वेळ: {t}",
        "sight_closes": "बंद होण्याची वेळ: {t}",
        "no_sights": "**त्या वेळी कोणतेही प्रसिद्ध ठिकाण उघडे सापडले नाही.**\nदुसरा दिवस, किंवा मुंबईचा दुसरा भाग विचारा.",
        "sights_start": "**पूर्ण मार्ग सांगू का?**\nतुम्ही कुठून निघणार ते पाठवा: ठिकाणाचे नाव, किंवा 📎 ने तुमचे लोकेशन.",
        "btn_day": "🗺️ याचा प्लॅन करा",
        "ask_stops": "**तुम्हाला कोणती ठिकाणे पाहायची आहेत?**\nजास्तीत जास्त {n} नावे पाठवा, उदा. “गेटवे ऑफ इंडिया, हाजी अली आणि जुहू बीच”.",
        "btn_later": "⏩ नंतरच्या गाड्या",
        "btn_back": "↩️ परतीचा प्रवास",
        "btn_bus": "🚌 बसने",
        "btn_train": "🚆 ट्रेन किंवा मेट्रोने",
        "old_button": "हे जुन्या प्रश्नाचे बटण आहे. कृपया पुन्हा विचारा.",
        "board": "{a} येथून पुढच्या गाड्या",
        "today": "आज",
        "tomorrow": "उद्या",
        "faster": "गाडी बदलून लवकर: {x}",
        "towards": "दिशा: {x}",
        "timetable": "या वेळा वेळापत्रकानुसार आहेत,|लाइव्ह नाहीत.",
        "with_live": "उशिराची लाइव्ह माहिती हा RailRadar चा अंदाज आहे. बाकी वेळा वेळापत्रकातील आहेत.",
        "late": "{n} मिनिटे उशीर, {t} वाजता सुटेल",
        "early": "वेळेच्या {n} मिनिटे आधी, {t} वाजता सुटेल",
        "on_time": "वेळेवर",
        "platform": "प्लॅटफॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "आधीची गाडी उशिरा आहे,|त्यामुळे ही चुकू शकते",
        "miss_short": "पुढची गाडी चुकू शकते",
        "way_back": "या गाड्या तुम्ही {t} वाजता पोहोचल्यानंतरच्या आहेत. दुसऱ्या वेळेच्या गाड्यांसाठी वेळ सांगा.",
        "heard": "तुम्ही म्हणालात: {text}",
        "ask_origin": "**तुम्ही कुठून निघणार आहात?**\nस्थानकाचे किंवा ठिकाणाचे नाव पाठवा, किंवा 📎 दाबून लोकेशन पाठवा.",
        "ask_destination": "**तुम्हाला कुठे जायचे आहे?**\nस्थानकाचे किंवा ठिकाणाचे नाव पाठवा, उदा. “ठाणे”.",
        "unknown": "**“{name}” नावाचे स्थानक सापडले नाही.**\nकृपया नाव तपासून पुन्हा पाठवा.",
        "same": "**दोन्ही ठिकाणे एकच आहेत.**\nतुम्हाला कुठे जायचे आहे?",
        "no_bus": "**आत्ता बसच्या वेळा पाहता येत नाहीत.**\nट्रेन किंवा मेट्रोबद्दल विचारा.",
        "no_buses": "**पुढच्या 3 तासांत तिथून एकही बस सापडली नाही.**",
        "no_direct_bus": "**पुढच्या 3 तासांत थेट बस सापडली नाही.**\nट्रेन किंवा मेट्रोबद्दल विचारून पहा.",
        "unknown_stop": "**“{name}” नावाचा बस स्टॉप सापडला नाही.**\nकृपया नाव तपासून पुन्हा पाठवा.",
        "bus_board": "{a} येथून सुटणाऱ्या बस",
        "bus": "बस {r}",
        "live_time": "लाइव्ह वेळ",
        "bus_live": "लाइव्ह वेळा अंदाजे आहेत. बाकी वेळा वेळापत्रकानुसार आहेत, त्यामुळे काही मिनिटे आधी पोहोचा.",
        "bus_timetable": "या वेळा वेळापत्रकानुसार आहेत, लाइव्ह नाहीत. काही मिनिटे आधी पोहोचा.",
        "no_route": "**त्या वेळेच्या आसपास या प्रवासासाठी ट्रेन किंवा मेट्रो सापडली नाही.**\nदुसऱ्या वेळेसाठी विचारा, उदा. “सकाळी 9 वाजता”.",
        "down": "**आत्ता वेळा पाहता येत नाहीत.**\nकृपया काही मिनिटांनी पुन्हा प्रयत्न करा.",
        "failed": "**माफ करा, हे होऊ शकले नाही.**\nकृपया पुन्हा प्रयत्न करा.",
        "only_these": "मला मजकूर, व्हॉइस नोट आणि लोकेशन समजते.",
        "long_voice": "**ही व्हॉइस नोट खूप मोठी आहे.**\nकृपया {n} सेकंदांपेक्षा लहान पाठवा.",
        "not_yet": "**हे मला अजून करता येत नाही.**\nमी ट्रेन, मेट्रो आणि बसच्या वेळा सांगू शकतो.",
        "off_topic": "**मी फक्त मुंबईच्या सार्वजनिक वाहतुकीबद्दल मदत करू शकतो.**\nमला असे काही विचारा: “दादर ते ठाणे”.",
        "help": "**मी यात मदत करू शकतो**\n\n🚆 **कुठे जायचे असेल तर**\n“दादर ते ठाणे”\n\n🕒 **पुढची ट्रेन, मेट्रो किंवा बस**\n“पवईहून पुढची बस”\n\n🚌 **बस आत्ता कुठे आहे**\n“बस 332 कुठे आहे?”\n\n🗺️ **दिवसभराचा प्लॅन**\n“गेटवे ऑफ इंडिया, हाजी अली आणि जुहू बीच फिरायचे आहे”\n\n🏛️ **पाहण्यासारखी ठिकाणे**\n“दादरजवळ काय बघण्यासारखे आहे?”\n\n📍 **जवळ काय आहे**\n📎 दाबून तुमचे लोकेशन पाठवा\n\n⏰ **आठवण**\n“10 मिनिटे आधी आठवण करून दे”\n\n🎟️ **भाडे**\n“अंधेरी ते घाटकोपर तिकीट किती?”\n\n⚠️ **मेट्रो बंद आहे का**\n“मेट्रो चालू आहे का?”\n\nलिहून किंवा बोलून विचारा.",
    },
}
STARS = re.compile(r"\*\*(.+?)\*\*")
# Done here, before anyone's own words are put in, so that their stars stay stars
TEXT = {
    language: {
        key: STARS.sub(lambda stars: bold(stars[1]), text).replace("|", MAY_BREAK)
        for key, text in texts.items()
    }
    for language, texts in TEXT.items()
}

# Put before these texts, the same in every language. The words always say it too, because some
# people have replies read aloud or can't tell the colours apart.
EMOJI = {
    "deleted": "✅", "slow_down": "✋", "enough_today": "✋", "failed": "😕", "only_these": "🙏",
    "long_voice": "🎤",
    "late": "🔴", "early": "🟡", "on_time": "🟢", "late_short": "🔴", "early_short": "🟡",
    "live_time": "🟢", "live_short": "🟢", "leaves_live": "🟢", "bus_unsure": "🕒",
    "timetable": "🕒", "bus_timetable": "🕒", "near_live": "🕒", "with_live": "📡", "bus_live": "📡",
    "fastest": "⚡", "miss": "⚠️", "miss_short": "⚠️", "cancelled": "❌",
    "walk": "🚶", "walk_train": "🚶", "walk_metro": "🚶", "walk_line": "🚶", "walk_bus": "🚶",
    "auto": "🛺", "auto_train": "🛺", "auto_metro": "🛺", "with_auto": "🛺", "with_auto_leave": "🛺",
    "away_auto": "📍", "away_walk": "📍", "away_pin_auto": "📍", "away_pin_walk": "📍",
    "via_later": "🔀", "via_same": "🔀", "via_leave": "🔀", "via_best": "🔀", "no_via": "😕",
    "way_back": "↩️", "no_direct_short": "🚌", "via_bus": "🚌",
    "no_alerts": "ℹ️", "no_alerts_all": "ℹ️", "no_notices_short": "ℹ️", "alerts_down": "😕",
    "no_source": "ℹ️", "ask_trip": "🚆",
    "remind_set": "⏰", "leaves_in": "⏰", "set_off_in": "⏰", "leaves_now": "⏰", "missed": "😕",
    "train_cancelled": "❌", "no_reminders": "⏰", "your_reminders": "⏰", "reminder_off": "✅",
    "too_soon": "⏱️", "too_many": "✋", "nearest_time": "🔍", "none_then": "😕", "metro_often": "🚇",
    "bus": "🚌", "bus_board": "🚌", "bus_faster": "🚌",
    "heard": "🎤", "ask_origin": "📍", "ask_destination": "📍", "help": "👋", "off_topic": "🙏",
    "unknown": "🔍", "unknown_stop": "🔍", "unknown_via": "🔍", "same": "🤔", "too_near": "🚶",
    "near_you": "📍", "near": "📍", "share": "📍", "share_tap": "📍", "nothing_near": "😕", "where_to": "💬",
    "emergency": "🆘", "tap_place": "🗺️", "directions": "🧭", "no_service": "😕", "more_on_maps": "🔎",
    "no_route": "😕", "no_bus": "😕", "no_buses": "😕", "no_direct_bus": "😕", "down": "😕",
    "not_yet": "🚧",
    "last_near": "📍", "comes_at": "🕒", "live_from": "📡", "map_moves": "🗺️", "map_ended": "⏹️",
    "bus_passed": "🚏", "bus_lost": "😕", "not_sending": "ℹ️", "running": "🚌", "none_running": "😕",
    "ask_route": "🚌", "ask_stop": "🚏", "metro_no_live": "ℹ️",
    "plan": "🗺️", "plan_one": "🗺️", "plan_walk": "🚶", "plan_auto": "🛺", "plan_fare": "🎟️",
    "plan_late": "⚠️", "plan_most": "✋", "plan_unknown": "🔍", "plan_far": "😕", "ask_stops": "🗺️",
    "sight_hours": "🕒", "sight_always": "🕒", "sight_ferry": "⛴️", "sight_far": "🚕", "sight_check": "⚠️",
    "sight_closed": "⛔", "sight_shut": "⛔", "sight_opens": "🕒", "sight_closes": "⚠️", "no_sights": "😕",
    "sight_stay": "⏳", "sights_start": "📍",
}  # fmt: skip
TRAIN, METRO_TRAIN = "🚆", "🚇"
TICKET = "🎟️"
# Our own page, web/railone/index.html. It asks for the RailOne app, but on the Android phone we
# tried, RailOne took no link at all, so it leads to the Play Store, where people press "Open"
RAILONE = "https://avad05.github.io/open-railone/"
# Where each metro line sells tickets on WhatsApp. From news reports that quote the operators
METRO_CHATS = {"1": "919670008889", "2A": "918652635500", "7": "918652635500", "3": "919873016836"}

# What everyone calls them, for names the feeds spell out
SHORT_NAMES = {
    "Chhatrapati Shivaji Maharaj Terminus": "CSMT",
    "Chhatrapati Shivaji Maharaj Terminus(Csmt)": "CSMT",
    "Chhatrapati Shivaji Maharaj Terminus (Gpo)": "CSMT (GPO)",
    "छत्रपति शिवाजी महाराज टर्मिनस": "सीएसएमटी",
    "छत्रपती शिवाजी महाराज टर्मिनस": "सीएसएमटी",
    "मुंबई सीएसएमटी": "सीएसएमटी",
    "Guru Tegh Bahadur Nagar": "GTB Nagar",
    "Indian Institute of Technology Bombay": "IIT Bombay",
    "भारतीय प्रौद्योगिकी संस्थान मुम्बई": "आईआईटी बॉम्बे",
    "भारतीय तंत्रज्ञान संस्था मुंबई": "आयआयटी मुंबई",
    "गेटवे ऑफ़ इन्डिया": "गेटवे ऑफ़ इंडिया",
    "भारताचे प्रवेशद्वार": "गेटवे ऑफ इंडिया",
    "गुरु तेग़ बहादुर नगर": "जीटीबी नगर",
    "गुरू तेग बहादूर नगर": "जीटीबी नगर",
    "Diva Junction": "Diva",
    "Kalyan Junction": "Kalyan",
    "Mahim Junction": "Mahim",
    "Neral Junction": "Neral",
}

# What each part of the day is called, and the hour from which
PARTS_OF_DAY = {
    "en": ((0, "AM"), (12, "PM")),
    "hi": ((4, "सुबह"), (12, "दोपहर"), (16, "शाम"), (20, "रात")),
    "mr": ((4, "पहाटे"), (6, "सकाळी"), (12, "दुपारी"), (17, "संध्याकाळी"), (20, "रात्री")),
}
NIGHT = timedelta(hours=4)  # until then, people still call it the same night

PHONE, PHONE_BOLD = 34, 33  # letters that fit on one line of a small phone
TIME_TO_CHANGE = timedelta(minutes=2)  # needed when the first train is late
MAPS_WORDS = {"police": "police station", "fire_station": "fire station", "petrol": "petrol pump"}
SERVICE_ICONS = {
    "hospital": "🏥", "police": "👮", "fire_station": "🚒", "pharmacy": "💊", "toilet": "🚻",
    "atm": "🏧", "petrol": "⛽",
}  # fmt: skip
SIGHTS = {
    "beach": "🏖️", "seafront": "🌊", "landmark": "🏛️", "fort": "🏰", "lake": "🌊", "temple": "🛕",
    "dargah": "🕌", "church": "⛪", "buddhist": "☸️", "museum": "🖼️", "zoo": "🐘", "nature": "🌳",
    "garden": "🌳", "caves": "🪨", "market": "🛍️",
}  # fmt: skip
ALERTS = {"closed": "⛔", "delays": "🔴", "changed": "⚠️", "notice": "⚠️", "normal": "✅"}
# Where the operators post, by line
POSTS = dict.fromkeys(("2A", "2B", "7", "M"), "MMMOCL_Official")
POSTS |= {"1": "MumbaiMetro01", "3": "MumbaiMetro3"}
VEHICLES = {"train": "🚆", "metro": "🚇", "bus": "🚌"}
SHOWN_CLOSED = 3  # stations
# Whose buses they are, by how the feed's trip IDs start
OPERATORS = {"best": "BEST", "tmt": "TMT", "kdmt": "KDMT", "vvmt": "VVMT", "nmmt": "NMMT"}
SHORT_WALK = 3  # minutes; shorter walks are not worth mentioning
WORTH_SAYING = 5  # and in a plan for the day, which must stay short

RAIL_LINES = {
    "Western line": {"hi": "वेस्टर्न लाइन", "mr": "पश्चिम मार्ग"},
    "Central line": {"hi": "सेंट्रल लाइन", "mr": "मध्य मार्ग"},
    "Harbour line": {"hi": "हार्बर लाइन", "mr": "हार्बर मार्ग"},
    "Trans-Harbour line": {"hi": "ट्रांस-हार्बर लाइन", "mr": "ट्रान्स-हार्बर मार्ग"},
    "Port line": {"hi": "पोर्ट लाइन", "mr": "पोर्ट मार्ग"},
}
AC = " AC local"  # how the feed ends the name of a line, for its AC trains
METRO = {"en": "Metro line {n}", "hi": "मेट्रो लाइन {n}", "mr": "मेट्रो मार्ग {n}"}
MONORAIL = "M"
OTHER_LINES = {
    MONORAIL: {"en": "Monorail", "hi": "मोनोरेल", "mr": "मोनोरेल"},
    "NM1": {"en": "Navi Mumbai Metro", "hi": "नवी मुंबई मेट्रो", "mr": "नवी मुंबई मेट्रो"},
}


# "5 मिनिटे" but "1 मिनिट", and "5 मिनिटांत" but "1 मिनिटात"
ONE_MINUTE = re.compile(r"(?<!\d)(1 मिनिट)(?:े|(ा)ं)")


def say(key: str, language: str, **values) -> str:
    text = TEXT[language][key].format(**values)
    if language == "mr":
        text = ONE_MINUTE.sub(r"\1\2", text)
    return f"{EMOJI[key]} {text}" if key in EMOJI else text


def _width(text: str) -> float:
    """About how wide it is on a phone, in English letters."""
    wide = 0.0
    for letter in plain(text):
        kind = unicodedata.category(letter)
        if kind in ("Mn", "Cf"):  # drawn above or below the letter before it
            continue
        if kind == "So" or letter == "→":  # an emoji
            wide += 2.5
        elif "\u0900" <= letter <= "\u097f":
            wide += 0.65 if kind == "Mc" else 1.3
        else:
            wide += 0.4 if letter in " ·.,:()'" else 1
    return wide


def _fit(line: str, room: int = PHONE) -> str:
    return line.replace(MAY_BREAK, "\n" if _width(line) > room else " ")


def _heading(line: str) -> str:
    return bold(_fit(line, PHONE_BOLD))


def _note(key: str, language: str) -> str:
    """Where the times come from. Every reply with times ends with one."""
    return italic(_fit(say(key, language)))


def _dots(*parts: str) -> str:
    """With dots between them. One that doesn't fit starts a new line, or phones would split it."""
    lines = []
    for part in filter(None, parts):
        longer = f"{lines[-1]} · {part}" if lines else part
        if lines and _width(longer) <= PHONE:
            lines[-1] = longer
        else:
            lines.append(part)
    return "\n".join(lines)


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def hour(time: datetime) -> str:
    """ "6:05", where the part of the day is plain from the times around it."""
    return f"{time.hour % 12 or 12}:{time:%M}"


def _part_of_day(time: datetime, language: str) -> str:
    parts = PARTS_OF_DAY[language]
    return next((name for start, name in reversed(parts) if time.hour >= start), parts[-1][1])


def clock(
    time: datetime,
    language: str,
    day: str = "",
    after: datetime | None = None,
    about: bool = False,
) -> str:
    """ "6:05 PM" or "शाम 6:05". `day` is from _day. Hindi and Marathi don't repeat the part of the
    day if `after`, the time said just before, was in the same one."""
    shown = say("around", language, t=hour(time)) if about else hour(time)
    part, day = _part_of_day(time, language), say(day, language) if day else ""
    if language == "en":
        return " ".join(filter(None, [shown, part, day]))
    if after and _part_of_day(after, language) == part:
        part = ""
    return " ".join(filter(None, [day, part, shown]))


def _day(time: datetime, now: datetime) -> str:
    """ "tomorrow", a day of the week, or nothing for today. At 11 pm, ten past midnight is still
    tonight."""
    is_later = time.date() > now.date() and (time - NIGHT).date() > (now - NIGHT).date()
    if is_later and (time.date() - now.date()).days > 1:
        return f"day_{time.weekday()}"
    return "tomorrow" if is_later else ""


def _next(time: datetime, before: datetime, language: str) -> str:
    """A time in a list. It says AM or PM only if that is not the same as `before`."""
    same = time.date() == before.date() and (time.hour < 12) == (before.hour < 12)
    return hour(time) if same else clock(time, language)


def _times(times: list[datetime], now: datetime, language: str) -> list[str]:
    """One after another, with the first in bold."""
    first, *more = (
        _next(time, before, language) for before, time in zip([now, *times], times, strict=False)
    )
    return [bold(first), *more]


def _length(time: timedelta, language: str) -> str:
    total = round(time.total_seconds() / 60)
    hours, minutes = divmod(total, 60)
    if total <= 60:
        return say("minutes", language, n=total)
    if hours == 1:
        return say("hour", language, n=minutes)
    return say("hours" if minutes else "hours_only", language, h=hours, n=minutes)


def _between(start: datetime, end: datetime) -> timedelta:
    """Without seconds, so it agrees with the times we show."""
    return end.replace(second=0) - start.replace(second=0)


def _title(text: str, when: datetime, now: datetime, language: str) -> str:
    day = _day(when, now)
    return bold(text) + (f" ({say(day, language)})" if day else "")


def vehicle(ride: Ride | Departure) -> str:
    return VEHICLES[_kind(ride.stop)]


def _kind(stop: str) -> str:
    return "metro" if stop.startswith("metro:") else "train"


def line_name(line: tuple[str | None, str | None], language: str) -> str:
    short, long = line
    if short:
        return (
            OTHER_LINES[short][language]
            if short in OTHER_LINES
            else METRO[language].format(n=short)
        )
    name, ac, _ = (long or "").partition(AC)
    return RAIL_LINES.get(name, {}).get(language, name) + (" (AC)" if ac else "")


def line_names(lines: tuple[str, ...], language: str) -> str:
    return ", ".join(line_name((line, None), language) for line in lines)


def _short(name: str) -> str:
    return SHORT_NAMES.get(name, name)


def bus_stop(name: str) -> str:
    """As people would write it. The feed has "Dr.Ambedkar Road; 14Th Road (Bkc)"."""
    name = re.sub(r"\.(?=[A-Za-z]{2})", ". ", _short(name)).replace(";", ",")
    name = re.sub(r"(?<=\d)(St|Nd|Rd|Th)\b", lambda ending: ending[0].lower(), name)
    return name.replace("(Bkc)", "(BKC)")


def _towards(ride: Ride | Departure, stations: Stations, language: str) -> str:
    return _short(stations.translate(ride.towards, language))


def _called(ride: Ride | Departure, stations: Stations, language: str) -> str:
    """ "Borivali AC local", as on the boards at the station, or just "metro"."""
    if vehicle(ride) == METRO_TRAIN:
        return say("monorail" if ride.line[0] == MONORAIL else "metro", language)
    is_ac = AC in (ride.line[1] or "")
    return say("local_ac" if is_ac else "local", language, x=_towards(ride, stations, language))


def _line(ride: Ride | Departure, stations: Stations, language: str) -> str:
    """What its name leaves out: a train's line, or a metro's line and direction."""
    short, long = ride.line
    if vehicle(ride) == TRAIN:
        return line_name((short, (long or "").partition(AC)[0]), language)
    towards = _towards(ride, stations, language)
    if short == MONORAIL:
        return say("towards", language, x=towards)
    name = (
        line_name(ride.line, language) if short in OTHER_LINES else say("line", language, n=short)
    )
    return say("line_towards", language, line=name, x=towards)


def misses_change(journey: Journey, statuses: dict[Ride | Departure, Status]) -> bool:
    status = statuses.get(journey.rides[0])
    if len(journey.rides) == 1 or not status or not status.live or status.delay <= 0:
        return False
    arrives = journey.rides[0].arrives + timedelta(minutes=status.delay)
    walk = timedelta(minutes=journey.walks[0] if journey.walks else 0)
    return arrives + walk + TIME_TO_CHANGE > journey.rides[1].departs


def _platform(status: Status | None, language: str) -> str:
    return say("platform", language, p=status.platform) if status and status.platform else ""


def _delay(
    train: Ride | Departure, status: Status | None, language: str, short: bool = False
) -> str:
    """ "🔴 7 min late, leaves 2:30", or "🔴 7 min late (2:30)" in a list. Nothing if not live."""
    if not status or not status.live:
        return ""
    time = hour(train.departs + timedelta(minutes=status.delay))
    key = "late" if status.delay > 1 else "early" if status.delay < -1 else "on_time"
    if short and key != "on_time":
        return say(f"{key}_short", language, n=abs(status.delay), t=time)
    return say(key, language, n=abs(status.delay), t=bold(time))


def _late(train: Ride, statuses: dict[Ride | Departure, Status]) -> timedelta:
    """Nothing if we call it on time, so the times agree with the words."""
    status = statuses.get(train)
    if not status or not status.live or abs(status.delay) <= 1:
        return timedelta(0)
    return timedelta(minutes=status.delay)


def _notes(
    shown: list[Ride] | list[Departure],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Ride] | list[Departure],
    stations: Stations,
    language: str,
) -> list[str]:
    trains = [f"{hour(t.departs)} {_towards(t, stations, language)}" for t in cancelled]
    live = bool(trains) or any(t in statuses and statuses[t].live for t in shown)
    return [
        *([say("cancelled", language, trains=", ".join(trains))] if trains else []),
        _note("with_live" if live else "timetable", language),
    ]


def _ends(
    journey: Journey, statuses: dict[Ride | Departure, Status] | None = None
) -> tuple[datetime, datetime]:
    """When they set off and get there, with any walk worth mentioning."""
    rides, late = journey.rides, _late(journey.rides[0], statuses or {})
    leaves = journey.starts if journey.walk_before >= SHORT_WALK else rides[0].departs + late
    arrives = journey.ends if journey.walk_after >= SHORT_WALK else rides[-1].arrives
    return leaves, arrives + late if len(rides) == 1 else arrives


def _change_count(changes: int, language: str) -> str:
    return say(("direct", "change")[changes] if changes < 2 else "changes", language, n=changes)


def way(journey: Journey) -> tuple:
    """The same for trips on the same lines between the same stations."""
    return (
        journey.walk_before >= SHORT_WALK,
        journey.walk_after >= SHORT_WALK,
        *(
            (r.line[0], (r.line[1] or "").partition(AC)[0], r.origin, r.destination)
            for r in journey.rides
        ),
    )


def fare(rides: tuple[Ride, ...], language: str, by_bus: bool = False) -> str:
    """One line, or nothing if we don't know."""
    bought = fares.tickets(rides)
    if not bought:
        return ""

    def price(ticket: Ticket) -> str:
        return say("fare_ac", language, p=ticket.price) if ticket.ac else f"₹{ticket.price}"

    if len(bought) > 1:
        parts = " + ".join(f"{VEHICLES[ticket.kind]} {price(ticket)}" for ticket in bought)
        text = f"₹{sum(ticket.price for ticket in bought)} ({parts})"
    elif by_bus:  # keep it short: only the cheapest class
        text = price(bought[0])
    elif bought[0].ac and bought[0].ordinary:
        text = say("fare_ac_or", language, p=bought[0].price, o=bought[0].ordinary)
    elif bought[0].first_class:
        text = say("fare_classes", language, p=bought[0].price, f=bought[0].first_class)
    else:
        text = price(bought[0])
    return f"{TICKET} {say('fare_bus', language, x=text) if by_bus else text}"


@dataclass(frozen=True)
class Reach:
    """How they get between a place they named and the station we use for it."""

    place: str
    km: float  # by road
    takes: timedelta
    on_foot: bool
    is_pin: bool = False  # the location they shared


class Directions:
    """A trip as steps, each with what to do in its first line."""

    def __init__(self, start: str, stations: Stations, language: str):
        self._at = start  # where the last step brings them, which the next need not say again
        self._stations, self._language = stations, language
        self.steps: list[list[str]] = []

    def _add(self, to: str, *lines: str) -> None:
        self.steps.append([line for line in lines if line])
        self._at = to

    def _name(self, english: str) -> str:
        return _short(self._stations.translate(english, self._language))

    def walk(self, minutes: int, to: str, kind: str = "") -> None:
        """`kind` is train, metro or bus, so that they know what to look for."""
        self._add(to, say(f"walk_{kind}" if kind else "walk", self._language, n=minutes, x=to))

    def reach(self, by: Reach, to: str, kind: str = "") -> None:
        if by.on_foot:
            self.walk(round(by.takes.total_seconds() / 60), to, kind)
            return
        far, time = _far(by.km, self._language), _length(by.takes, self._language)
        go = say(f"auto_{kind}" if kind else "auto", self._language, x=to)
        self._add(to, go, say("far", self._language, far=far, t=time))

    def bus(self, bus: Bus) -> None:
        language, origin, to = self._language, bus_stop(bus.origin), bus_stop(bus.destination)
        gets_in = say("around", language, t=hour(bus.arrives))
        self._add(
            to,
            f"{VEHICLES['bus']} {say('take_bus', language, r=bus.route, t=hour(bus.departs))}",
            say("from", language, x=origin) if origin != self._at else "",
            say("towards", language, x=bus_stop(bus.towards)),
            say("live_time" if bus.live else "bus_unsure", language),
            say("get_off", language, x=bold(to), t=gets_in),
        )

    def _change(self, last: Ride, ride: Ride, minutes: int) -> None:
        origin, kind = self._name(ride.origin), _kind(ride.stop)
        if origin != self._at or (kind == "metro" and _kind(last.stop) == "train"):
            self.walk(minutes, origin, kind)
            return
        # They are at Dadar already, so "walk to Dadar" would puzzle them
        short, long = ride.line
        line = line_name((short, (long or "").partition(AC)[0]), self._language)
        self._add(origin, say("walk_line", self._language, n=minutes, x=line))

    def rides(self, journey: Journey, statuses: dict[Ride | Departure, Status]) -> None:
        """Its trains and metros, with the walks between them."""
        rides, language = journey.rides, self._language
        for i, ride in enumerate(rides):
            origin, to = self._name(ride.origin), self._name(ride.destination)
            if i:
                minutes = journey.walks[i - 1] if journey.walks else 0
                if minutes >= SHORT_WALK or ride.origin != rides[i - 1].destination:
                    self._change(rides[i - 1], ride, max(1, minutes))
            # We only know how late the first one is
            status, late = (statuses.get(ride), _late(ride, statuses)) if not i else (None, None)
            name = _called(ride, self._stations, language)
            if not ride.every:
                name = say("at_time", language, t=hour(ride.departs), x=name)
            take = say("take" if origin == self._at else "take_from", language, x=name, a=origin)
            platform = _platform(status, language)
            every = say("every", language, n=ride.every) if ride.every else ""
            self._add(
                to,
                f"{vehicle(ride)} {take}",
                _dots(platform and bold(platform), _line(ride, self._stations, language), every),
                _delay(ride, status, language),
                say("miss", language) if i == 1 and misses_change(journey, statuses) else "",
                say("get_off", language, x=bold(to), t=hour(ride.arrives + (late or timedelta(0)))),
            )

    def whole(
        self,
        journey: Journey,
        statuses: dict[Ride | Departure, Status],
        end: str,
        reach: tuple[Reach | None, Reach | None],
    ) -> None:
        """From door to door. `end` is where they want to be, and `reach` is for landmarks."""
        first, last = journey.rides[0], journey.rides[-1]
        before, after = reach
        if before:
            self.reach(before, self._name(first.origin), _kind(first.stop))
        elif journey.walk_before >= SHORT_WALK:
            self.walk(journey.walk_before, self._name(first.origin), _kind(first.stop))
        self.rides(journey, statuses)
        if after:
            self.reach(after, end)
        elif journey.walk_after >= SHORT_WALK:
            self.walk(journey.walk_after, end, _kind(journey.destination))
        elif len(self.steps) == 1 and self._name(last.destination) == end:
            self.steps[0].pop()  # the title says where to get off

    def shown(self) -> list[str]:
        """Numbered, unless there is only one."""
        numbered = len(self.steps) > 1
        return [
            "\n".join([_heading(f"{n}. {do}" if numbered else do), *map(_fit, more)])
            for n, (do, *more) in enumerate(self.steps, 1)
        ]


def mixed(
    trip: Mixed,
    titles: list[str],
    auto: datetime | None,
    now: datetime,
    stations: Stations,
    language: str,
    arrive_by: bool = False,
) -> str:
    """A trip by bus and train. `auto` is when an auto would get them there, or with `arrive_by`
    when they could set off, if that is better."""
    journey, before, after = trip.journey, trip.before, trip.after
    start, end = map(_short, titles)
    first = journey.rides[0]
    station = _short(stations.translate(first.origin, language))
    steps = Directions(start, stations, language)

    def walk(minutes: int, to: str, kind: str = "") -> None:
        if minutes >= SHORT_WALK:
            steps.walk(minutes, to, kind)

    if before:
        walk(before.walk_before, bus_stop(before.origin), "bus")
        steps.bus(before)
        walk(before.walk_after + journey.walk_before, station, _kind(first.stop))
    else:
        walk(trip.walk_before + journey.walk_before, station, _kind(first.stop))
    steps.rides(journey, {first: trip.status} if trip.status else {})
    if after:
        walk(journey.walk_after + after.walk_before, bus_stop(after.origin), "bus")
        steps.bus(after)
        walk(after.walk_after, end)
    else:
        walk(journey.walk_after + trip.walk_after, end)

    icons = [VEHICLES["bus"]] if before else []
    icons += [vehicle(ride) for ride in journey.rides] + ([VEHICLES["bus"]] if after else [])
    leaves = clock(trip.starts, language, _day(trip.starts, now))
    arrives = clock(trip.ends, language, after=trip.starts, about=bool(after))
    head = [
        f"{''.join(dict.fromkeys(icons))} {bold(f'{start} → {end}')}",
        _fit(say("leave", language, a=bold(leaves), b=bold(arrives))),
        _dots(
            _length(_between(trip.starts, trip.ends), language),
            _change_count(trip.vehicles - 1, language),
        ),
        fare(journey.rides, language, by_bus=True),
    ]
    blocks = ["\n".join(filter(None, head)), *steps.shown()]
    if auto:
        time = clock(auto, language, after=trip.starts, about=not arrive_by)
        key = "with_auto_leave" if arrive_by else "with_auto"
        blocks.append(say(key, language, t=bold(time)))
    is_live = any(bus and bus.live for bus in (before, after))
    is_live = is_live or bool(trip.status and trip.status.live)
    return "\n\n".join([*blocks, _note("near_live" if is_live else "timetable", language)])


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
    reach: tuple[Reach | None, Reach | None] = (None, None),
) -> str:
    """The best trip step by step, and cards with its other times and any other way.

    `compared` means every way we know was looked at, so the first may be called the fastest.
    `bus` is a direct bus that gets there sooner.
    `via` is the place the second way goes through, because they asked to compare it.
    `reach` is for each end that is no station.
    """
    best = found[0]
    start, end = (
        _short(side.place if side else stations.name(stop, language))
        for side, stop in zip(reach, (best.origin, best.destination), strict=True)
    )

    def ends(journey: Journey) -> tuple[datetime, datetime]:
        leaves, arrives = _ends(journey, statuses)
        before, after = (side.takes if side else timedelta(0) for side in reach)
        return leaves - before, arrives + after

    def times(journey: Journey, day: str = "") -> str:
        leaves, arrives = ends(journey)
        shown = clock(leaves, language, _day(leaves, now) or day)
        # Which train they get then, we don't know
        key = "leave_late" if misses_change(journey, statuses) else "leave"
        arrives = bold(clock(arrives, language, after=leaves))
        return _fit(say(key, language, a=bold(shown), b=arrives))

    def takes(journey: Journey) -> timedelta:
        return _between(*ends(journey))

    def length(journey: Journey) -> str:
        return _length(takes(journey), language)

    def changes(journey: Journey) -> str:
        count = len(journey.rides) - 1
        # After an auto to the station, "direct" would sound wrong
        return _change_count(count, language) if count or not any(reach) else ""

    def steps(journey: Journey) -> list[str]:
        directions = Directions(start, stations, language)
        directions.whole(journey, statuses, end, reach)
        return directions.shown()

    def others(same: list[Journey], like: Journey) -> str:
        """Other times on the same route, with what they need to know to take one instead."""
        rows, before = [bold(say("earlier" if arrive_by else "later", language))], like.rides[0]
        # By the times shown, or late trains would look mixed up
        same = sorted(same, key=lambda j: j.rides[0].departs, reverse=arrive_by)
        for journey in same:
            train = journey.rides[0]
            status, towards = statuses.get(train), ""
            if vehicle(train) == METRO_TRAIN and train.towards != like.rides[0].towards:
                towards = say("towards", language, x=_towards(train, stations, language))
            then = [
                say("then", language, x=_called(ride, stations, language))
                for ride, usually in zip(journey.rides[1:], like.rides[1:], strict=True)
                if ride.line != usually.line
            ]
            time = bold(_next(train.departs, before.departs, language))
            name, gets_in = _called(train, stations, language), hour(ends(journey)[1])
            rows.append(_fit(say("row", language, t=time, x=name, b=gets_in)))
            misses = say("miss_short", language) if misses_change(journey, statuses) else ""
            delay = _delay(train, status, language, short=True)
            if more := _dots(_platform(status, language), towards, delay, *then, misses):
                rows.append(more)
            before = train
        return "\n".join(rows)

    def icons(journey: Journey) -> str:
        return "".join(dict.fromkeys(vehicle(ride) for ride in journey.rides))

    def other(
        name: str, facts: list[str], journey: Journey, same: list[Journey], day: str = ""
    ) -> str:
        head = f"{icons(journey)} {bold(name)}\n{times(journey, day)}"
        first, *more = steps(journey)
        # Three lines show until they tap it, so none of them may be blank
        about = _capital(_dots(*facts))
        blocks = [f"{head}\n{about}", first] if about else [f"{head}\n{first}"]
        blocks += [*more, *([others(same, journey)] if same else [])]
        return fold("\n\n".join(blocks))

    routes: dict[tuple, list[Journey]] = {}
    for journey in found:
        routes.setdefault(way(journey), []).append(journey)
    (_, *same), *ways = routes.values()

    took = length(best)
    if misses_change(best, statuses):
        took = ""
    # The first to arrive is not always the one that takes the least time
    elif compared and not bus and all(takes(best) <= takes(journey) for journey in found):
        took = say("fastest", language, x=took)
    title = f"{icons(best)} {bold(f'{start} → {end}')}"
    head = [title, times(best), _dots(took, changes(best))]
    blocks = ["\n".join(filter(None, [*head, fare(best.rides, language)]))]
    if via:
        verdict = _verdict(ends(best), ends(ways[0][0]), arrive_by, via, language)
        blocks.insert(0, verdict)
    if bus:
        blocks.append(card(_faster_bus(bus, now, language)))
    blocks += steps(best)
    if same:
        blocks.append(card(others(same, best)))
    for journey, *more in ways:
        time, facts = length(journey), [changes(journey), fare(journey.rides, language)]
        name = say("another", language, x=time)
        if via:
            # Our fares are for the usual way, and a longer one can cost more
            name, facts = say("via", language, x=via, t=time), facts[:1]
        blocks.append(other(name, facts, journey, more))
    if faster:
        name, day = say("faster", language, x=length(faster)), _day(ends(best)[0], now)
        price = fare(faster.rides, language)
        blocks.append(other(name, [price], faster, [], "today" if day else ""))
    trains = [journey.rides[0] for journey in ([*found, faster] if faster else found)]
    return "\n\n".join([*blocks, *_notes(trains, statuses, cancelled, stations, language)])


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
    return _fit(say(key, language, x=via, t=bold(_length(worse, language))))


def _faster_bus(bus: Bus, now: datetime, language: str) -> str:
    departs = bold(_next(bus.departs, now, language))
    gets_in = say("around", language, t=hour(bus.arrives))
    lines = [
        say("bus_times", language, a=departs, b=gets_in),
        say("live_time" if bus.live else "bus_unsure", language),
        say("from_to", language, a=bus_stop(bus.origin), b=bus_stop(bus.destination)),
    ]
    return "\n".join([bold(say("bus_faster", language, r=bus.route)), *map(_fit, lines)])


def access(reach: Reach, station: str, language: str) -> str:
    """How far a landmark, or the location they shared, is from the station we used for it."""
    return say(
        f"away_{'pin_' if reach.is_pin else ''}{'walk' if reach.on_foot else 'auto'}",
        language,
        x=_short(reach.place),
        station=bold(_short(station)),
        far=_far(reach.km, language),
        t=_length(reach.takes, language),
    )


def board(
    station: str,
    found: list[Departure],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Departure],
    now: datetime,
    stations: Stations,
    language: str,
    note: str = "",
) -> str:
    """`note` goes under the title."""
    icons = dict.fromkeys(vehicle(d) for d in found)
    title = _title(say("board", language, a=_short(station)), found[0].departs, now, language)
    # Each train has a delay and a platform of its own, but a metro line's times go together
    groups: dict[object, list[Departure]] = {}
    for d in found:
        groups.setdefault(d if vehicle(d) == TRAIN else (d.line, d.towards), []).append(d)
    lines = {_line(d, stations, language) for d in found if vehicle(d) == TRAIN}
    blocks, before = [], now
    for first, *more in groups.values():
        icon = f"{vehicle(first)} " if len(icons) > 1 else ""
        if vehicle(first) == METRO_TRAIN:
            towards = say("towards", language, x=_towards(first, stations, language))
            every = [say("every", language, n=first.every)] if first.every else []
            times = every or _times([d.departs for d in (first, *more)], now, language)
            blocks.append(
                f"{bold(icon + towards)}\n{_dots(line_name(first.line, language), *times)}"
            )
            continue
        status, time = statuses.get(first), _next(first.departs, before, language)
        line = _line(first, stations, language) if len(lines) > 1 else ""
        more = _dots(_platform(status, language), line, _delay(first, status, language, short=True))
        name = bold(f"{icon}{time} {_called(first, stations, language)}")
        blocks.append(f"{name}\n{more}".rstrip())
        before = first.departs
    head = "\n".join(filter(None, [f"{''.join(icons)} {title}", note]))
    return "\n\n".join([head, *blocks, *_notes(found, statuses, cancelled, stations, language)])


def buses(
    places: list[str], found: list[Bus], now: datetime, language: str, walk: bool = False
) -> str:
    """Buses of the same route and stops together, with all their times on one line.

    `walk` says how far each stop is, for someone who shared their location."""
    places = [_short(place) for place in places]
    title = say("bus_board", language, a=places[0])
    if len(places) == 2:
        title = f"{VEHICLES['bus']} {' → '.join(places)}"
    title = _title(title, found[0].departs, now, language)
    groups: dict[tuple, list[Bus]] = {}
    for bus in found:
        # Without a destination, buses the other way must stay apart
        way = bus.destination or bus.towards
        groups.setdefault((bus.route, bus.origin, way), []).append(bus)

    def origin(bus: Bus) -> str:
        name = bus_stop(bus.origin)
        if walk and bus.walk_before >= SHORT_WALK:
            return _fit(say("walk_bus", language, n=bus.walk_before, x=name))
        return say("from", language, x=name) if name != places[0] else ""

    def times(same: list[Bus]) -> list[str]:
        live = [f" {say('live_short', language)}" if bus.live else "" for bus in same]
        shown = _times([bus.departs for bus in same], now, language)
        return [time + mark for time, mark in zip(shown, live, strict=True)]

    # Said once if they all leave from the same stop
    shared = len({bus.origin for bus in found}) == 1
    blocks = ["\n".join(filter(None, [title, origin(found[0]) if shared else ""]))]
    for (route, _, way), same in groups.items():
        name = f"{bold(TEXT[language]['bus'].format(r=route))} → {bus_stop(way)}"
        takes = ""
        if same[0].arrives:
            ride = max(timedelta(minutes=1), _between(same[0].departs, same[0].arrives))
            takes = say("around", language, t=_length(ride, language))
        lines = [_dots(name, takes), "" if shared else origin(same[0]), _dots(*times(same))]
        blocks.append("\n".join(filter(None, lines)))
    live = any(bus.live for bus in found)
    return "\n\n".join([*blocks, _note("bus_live" if live else "bus_timetable", language)])


def follow_label(bus: Bus, language: str) -> str:
    return say("btn_where", language, r=bus.route, t=hour(bus.departs))


def _seen_ago(seen: Sighting, now: datetime, language: str) -> str:
    minutes = round((now - seen.seen).total_seconds() / 60)
    return say("seen_ago", language, n=minutes) if minutes >= 1 else say("seen_now", language)


def _live_source(seen: list[Sighting], language: str) -> str:
    """The feed asks for this credit wherever its positions are shown."""
    whose = dict.fromkeys(one.trip.partition("_")[0] for one in seen)
    names = ", ".join(OPERATORS.get(name, name.upper()) for name in whose)
    source = link("reclaim.city", "https://reclaim.city")
    return italic(say("live_from", language, x=names, y=source))


def whereabouts(found: list[Sighting], now: datetime, language: str) -> str:
    """Where each bus was seen last, and when it reaches the stop where they wait."""
    blocks = []
    for seen in found:
        away = ""
        if seen.left is not None:
            key = ("at_your_stop", "one_stop_left")[seen.left] if seen.left < 2 else "stops_left"
            away = say(key, language, n=seen.left)
        name = TEXT[language]["bus"].format(r=seen.route)
        lines = [
            f"{VEHICLES['bus']} {bold(name)} → {bus_stop(seen.towards)}",
            _fit(say("last_near", language, x=bold(bus_stop(seen.near)))),
            _dots(_seen_ago(seen, now, language), away),
        ]
        if seen.arrives:
            time = bold(hour(seen.arrives))
            lines.append(_fit(say("comes_at", language, x=bus_stop(seen.stop), t=time)))
        blocks.append("\n".join(lines))
    return "\n\n".join([*blocks, _live_source(found, language)])


def running(route: str, found: list[Sighting], most: int, now: datetime, language: str) -> str:
    """Every bus of a route, by where it goes. Then we ask for their stop."""
    ask = say("ask_stop", language)
    if not found:
        return f"{say('none_running', language, r=route)}\n\n{ask}"
    ways: dict[tuple[str, str], list[Sighting]] = {}
    for seen in found:
        ways.setdefault((seen.route, seen.towards), []).append(seen)
    blocks = [bold(say("running", language, r=route))]
    for (number, towards), some in ways.items():
        lines = [f"{bold(number)} → {bold(bus_stop(towards))}"]
        for seen in some[:most]:
            near = _fit(say("last_near", language, x=bus_stop(seen.near)))
            lines.append(f"{near}\n{_seen_ago(seen, now, language)}")
        blocks.append("\n".join(lines))
    return "\n\n".join([*blocks, _live_source(found, language), ask])


def metro_whereabouts(
    coming: list[tuple[Departure, str]], stations: Stations, language: str
) -> str:
    rows = [
        say(
            "should_be",
            language,
            t=bold(hour(train.departs)),
            x=_towards(train, stations, language),
            y=bold(_short(stations.name(station, language))),
        )
        for train, station in coming
    ]
    return "\n\n".join([say("metro_no_live", language), *rows])


def place_name(spot: Spot, language: str) -> str:
    return bus_stop(spot.name(language)) if spot.rank == 1 else _short(spot.name(language))


def leg_label(number: int, leg: Leg, language: str) -> str:
    return f"🧭 {number}. {leg.end.name}"


def leg_code(leg: Leg) -> str:
    """What the button does: Google Maps on foot or by road, and our own steps for the rest."""
    a, b, way = leg.start.spot, leg.end.spot, leg.way
    if way.on_foot or way.by_auto:
        mode = "walking" if way.on_foot else "driving"
        ends = f"origin={a.lat},{a.lon}&destination={b.lat},{b.lon}"
        return f"https://www.google.com/maps/dir/?api=1&{ends}&travelmode={mode}"
    minutes, digits = int(way.leaves.timestamp()) // 60, ""
    while minutes:
        minutes, digit = divmod(minutes, 36)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"[digit] + digits
    return f"{a.lat:.5f},{a.lon:.5f};{b.lat:.5f},{b.lon:.5f}@{digits}"


def _stay(time: timedelta, language: str) -> str:
    return say("one_hour", language) if time == timedelta(hours=1) else _length(time, language)


def _way(way: Way, stations: Stations, language: str) -> list[str]:
    """One line for each vehicle. The steps between them are behind the button."""

    def by_auto(takes: timedelta) -> str:
        return say("plan_auto", language, t=_length(takes, language))

    def bus(one: Bus) -> str:
        name = say(
            "bus_at_time",
            language,
            x=TEXT[language]["bus"].format(r=one.route),
            t=hour(one.departs),
        )
        return _fit(
            f"{VEHICLES['bus']} {say('plan_to', language, x=name, a=bus_stop(one.destination))}"
        )

    if way.on_foot:
        return [say("plan_walk", language, t=_length(way.arrives - way.leaves, language))]
    if way.by_auto:
        return [by_auto(way.arrives - way.leaves)]

    def walk(minutes: int) -> list[str]:
        time = _length(timedelta(minutes=minutes), language)
        return [say("plan_walk", language, t=time)] if minutes >= WORTH_SAYING else []

    lines = [by_auto(way.auto_before)] if way.auto_before else walk(way.walk_before)
    lines += [bus(way.before)] if way.before else []
    for ride in way.rides:
        name = _called(ride, stations, language)
        if ride.every:
            name = f"{_capital(name)}, {say('every', language, n=ride.every)}"
        else:
            name = say("at_time", language, t=hour(ride.departs), x=name)
        to = _short(stations.translate(ride.destination, language))
        lines.append(_fit(f"{vehicle(ride)} {say('plan_to', language, x=name, a=to)}"))
    lines += [bus(way.after)] if way.after else []
    return lines + ([by_auto(way.auto_after)] if way.auto_after else walk(way.walk_after))


def plan(plan: Plan, now: datetime, stations: Stations, language: str) -> str:
    """The whole day, place by place."""
    first, ends = plan.legs[0].way, plan.legs[-1].done
    visits = sum(leg.visit for leg in plan.legs)
    starts = clock(first.leaves, language, _day(first.leaves, now))
    finish = clock(ends, language, _day(ends, first.leaves))
    head = [
        bold(say("plan" if visits > 1 else "plan_one", language, n=visits)),
        _fit(say("plan_times", language, a=bold(starts), b=bold(finish))),
        say("plan_from", language, x=plan.legs[0].start.name),
        say("plan_fare", language, p=plan.fare) if plan.fare else "",
    ]
    blocks = ["\n".join(filter(None, head))]
    if plan.too_late_for:
        blocks.insert(0, say("plan_late", language, t=clock(plan.too_late_for, language)))
    for number, leg in enumerate(plan.legs, 1):
        leaves, arrives = leg.way.leaves, leg.way.arrives
        reach = say("plan_reach", language, t=bold(clock(arrives, language)))
        stay = ""
        if leg.visit:
            stay = say("plan_stay", language, t=_stay(leg.end.stays, language))
        lines = [
            _heading(f"{number}. {leg.end.name}"),
            say("plan_leave", language, t=clock(leaves, language)),
            *_way(leg.way, stations, language),
            _dots(reach, stay),
            _opening(leg, language),
        ]
        blocks.append("\n".join(filter(None, lines)))
    visited = [leg.end for leg in plan.legs if leg.visit]
    unsure = [stop.name for stop in visited if not (stop.sight and stop.sight.sure)]
    order = ""
    if plan.chose_order:
        order = say("plan_order_open" if plan.for_hours else "plan_order", language)
    notes = [
        say("plan_unknown", language, x=", ".join(plan.unknown)) if plan.unknown else "",
        say("plan_far", language, x=", ".join(plan.too_far)) if plan.too_far else "",
        say("plan_most", language, n=visits, x=", ".join(plan.left_out)) if plan.left_out else "",
        say("plan_picked", language, x=visited[-1].name) if plan.picked else order,
        say("plan_hour", language, x=plan.guessed_stay) if plan.guessed_stay else "",
        say("sight_check", language, x=", ".join(unsure)) if unsure else "",
    ]
    blocks += [card("\n".join(filter(None, notes))), say("plan_tap", language)]
    return "\n\n".join([*blocks, _note("timetable", language)])


def _opening(leg: Leg, language: str) -> str:
    """What is in the way when they get there."""
    if not leg.problem:
        return ""
    if leg.problem == "closed" and leg.end.sight.shut:
        return bold(say("sight_shut", language))
    if leg.problem == "closed":
        day = say(f"day_{leg.way.arrives.weekday()}", language)
        return bold(say("sight_closed", language, d=day))
    time = clock(datetime.combine(leg.way.arrives, leg.limit), language)
    text = say(f"sight_{leg.problem}", language, t=time)
    return bold(text) if leg.problem == "closes" else text


@dataclass
class Idea:
    """A famous place they may want to visit."""

    sight: Sight
    km: float | None  # by road, from the place they named
    reachable: bool
    by_ferry: bool


def ideas(
    place: str | None,  # None for all of Mumbai, and "" for the location they shared
    interest: str | None,
    found: list[Idea],
    when: datetime,
    now: datetime,
    asks: bool,  # where they start from
    language: str,
) -> str:
    """Famous places, with what people want to know before they choose."""
    what = say(f"sights_{interest or 'any'}", language)
    key = "sights" if place is None else "sights_near" if place else "sights_near_you"
    title = say(key, language, w=what, x=place)
    blocks = [f"🏛️ {_title(title, when, now, language)}"]
    for idea in found:
        sight = idea.sight
        fee = ""
        if sight.fee is not None:
            fee = f"₹{sight.fee}" if sight.fee else say("sight_free", language)
        away = say("sight_away", language, d=_far(idea.km, language)) if idea.km else ""
        lines = [
            _heading(f"{SIGHTS[sight.kind]} {sight.spot.name(language)}"),
            *_open_hours(sight, when, language),
            _dots(say("sight_stay", language, t=_stay(sight.stay, language)), fee, away),
        ]
        if not idea.reachable:
            lines.append(_fit(say("sight_ferry" if idea.by_ferry else "sight_far", language)))
        blocks.append("\n".join(lines))
    unsure = [idea.sight.spot.name(language) for idea in found if not idea.sight.sure]
    if unsure:
        blocks.append(card(say("sight_check", language, x=", ".join(unsure))))
    return "\n\n".join([*blocks, *([say("sights_start", language)] if asks else [])])


def _open_hours(sight: Sight, when: datetime, language: str) -> list[str]:
    if sight.always:
        return [say("sight_always", language)]
    spans = [
        say(
            "sight_hours",
            language,
            a=clock(datetime.combine(when, opens), language),
            b=clock(datetime.combine(when, closes), language),
        )
        for opens, closes in sight.hours_on(when) or ()
    ]
    return [_fit(span) for span in spans]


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
    """Short on purpose, with no platforms or line names."""
    blocks, live = [], False
    for near in around:
        away = _away(near, language) if near.km > 0.05 else ""  # not the station they asked about
        lines = [_dots(f"{VEHICLES[near.kind]} {bold(_place(near))}", away)]
        before = now
        for leaving in near.found:
            time, before = bold(_next(leaving.departs, before, language)), leaving.departs
            if isinstance(leaving, Bus):
                name = TEXT[language]["bus"].format(r=leaving.route)
                mark = say("live_short", language) if leaving.live else ""
                lines += [_dots(f"{time} {name}", mark), f"→ {bus_stop(leaving.towards)}"]
            else:
                if leaving.every:
                    time = bold(_capital(say("every", language, n=leaving.every)))
                mark = _delay(leaving, statuses.get(leaving), language, short=True)
                lines.append(_dots(f"{time} → {_towards(leaving, stations, language)}", mark))
            live = live or bool(mark)
        if not near.found:
            lines.append(say("down" if near.down else "no_more", language))
        blocks.append("\n".join(lines))
    note = _note("near_live" if live else "timetable", language)
    return "\n\n".join([_near_title(place, language), *blocks, note, say("where_to", language)])


def _place(near: Nearby) -> str:
    return bus_stop(near.name) if near.kind == "bus" else _short(near.name)


def _near_title(place: str | None, language: str) -> str:
    return bold(say("near", language, x=_short(place)) if place else say("near_you", language))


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
            *more,
            italic(say("from_map", language)),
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
    return f"🗺️ {VEHICLES[near.kind]} {_place(near)}"


def directions(lat: float, lon: float) -> str:
    """Opens the way there from where they are, in their maps app."""
    return f"https://www.google.com/maps/dir/?api=1&destination={lat},{lon}"


def leaving(
    what: Ride | Departure | Bus, set_off: datetime, stations: Stations, language: str
) -> Leaving:
    """A departure as we keep it for a reminder."""
    if isinstance(what, Bus):
        name = TEXT[language]["bus"].format(r=what.route)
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
    kind = _kind(what.stop)
    towards = _towards(what, stations, language)
    route = what.line[0] or "" if kind == "metro" else ""
    place = _short(place)
    return Leaving(
        kind, line, towards, place, what.departs, set_off, what.number, what.stop, route=route
    )


def _what(what: Leaving, language: str, platform: str = "") -> str:
    """ "🚆 6:17 Thane local from Kanjur Marg", with its line below."""
    line, _, every = what.line.partition(", ")
    place, towards, at = what.place, what.towards, "at_time"
    if what.kind == "bus":
        place, name, at = bus_stop(place), line, "bus_at_time"
        below = say("towards", language, x=bus_stop(towards))
    elif what.kind == "metro":
        name = say("monorail" if what.route == MONORAIL else "metro", language)
        below = say("line_towards", language, line=line, x=towards)
    else:
        below = line.removesuffix(" (AC)")
        name = say("local" if below == line else "local_ac", language, x=towards)
    name = say(at, language, t=hour(what.departs), x=name)
    name = _heading(f"{VEHICLES[what.kind]} {say('called_from', language, x=name, a=place)}")
    return f"{name}\n{_dots(platform and bold(platform), below, every)}"


def _needs_door(what: Leaving) -> bool:
    return what.departs - what.set_off >= timedelta(minutes=1)


def reminder_set(reminder: Reminder, now: datetime) -> str:
    language, what, before = reminder.language, reminder.what, reminder.before
    at = clock(reminder.at, language, _day(reminder.at, now))
    title = _heading(say("remind_set", language, t=at))
    if _needs_door(what):
        when = say("remind_door", language, n=before, t=bold(clock(what.set_off, language)))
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
        return f"{say('train_cancelled', language)}\n\n{_what(what, language)}"
    if gone:
        return f"{say('missed', language)}\n\n{_what(what, language)}"
    door = _needs_door(what)
    left = departs - now - (what.departs - what.set_off if door else timedelta(0))
    minutes = round(left.total_seconds() / 60)
    key = "leaves_now" if minutes < 1 and not door else "set_off_in" if door else "leaves_in"
    lines = [_what(what, language, _platform(status, language))]
    if status and status.live:
        train = Departure((None, None), "", what.departs)
        lines.append(_delay(train, status, language))
    elif live:
        lines.append(say("leaves_live", language, t=bold(hour(departs))))
    else:
        lines += ["", _note("timetable", language)]
    text = f"{bold(say(key, language, n=max(0, minutes)))}\n\n" + "\n".join(lines)
    return f"{text}\n\n{notice}" if notice else text


def cancel_label(reminder: Reminder) -> str:
    what = reminder.what
    towards = bus_stop(what.towards) if what.kind == "bus" else what.towards
    return f"❌ {clock(what.departs, reminder.language)} → {towards}"


def my_reminders(found: list[Reminder], now: datetime, language: str) -> str:
    if not found:
        return say("no_reminders", language)
    rows = [
        f"{_what(r.what, r.language)}\n"
        + say("remind_at", language, t=clock(r.at, language, _day(r.at, now)))
        for r in found
    ]
    return "\n\n".join([bold(say("your_reminders", language)), *rows])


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
        time = clock(starts, language, _day(starts, now))
        if (starts.date() - now.date()).days > 1:
            time = f"{starts:%d/%m}, {clock(starts, language)}"
        title += f"{MAY_BREAK}({say('al_from', language, t=time)})"
    lines = [_heading(f"{ALERTS[alert.kind]} {title}")]
    words = (
        alert.words.get(language) or alert.words.get("en") or next(iter(alert.words.values()), "")
    )
    if words and (full or key not in ("al_closed", "al_line")):
        lines.append(card(words))
    source = say("al_via", language, x=link("reclaim.city", "https://reclaim.city"))
    post = link(say("al_post", language), alert.url) if alert.url else ""
    return "\n".join([*lines, _dots(post, source)])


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
    return f"{known}\n\n{say('their_posts', language, x=_dots(*links))}"


def privacy(language: str) -> str:
    parts = [bold(f"🔒 {say('privacy', language)}")]
    for key in ("priv_words", "priv_place", "priv_kept", "priv_delete"):
        title, text = say(key, language).split(": ", 1)
        parts.append(f"{bold(title)}\n{text}")
    return "\n\n".join(parts)


def deleted(language: str) -> str:
    return f"{say('deleted', language)}\n\n{say('deleted_not', language)}"


def ticket_buttons(needed: list[str], language: str) -> list[tuple[str, str]]:
    """A label and a link for each ticket that is sold in an app or chat. We never handle the money
    ourselves. `needed` is from Fares.to_buy, and "bus", which is paid on board."""
    found = {}
    for name in needed:
        chat = METRO_CHATS.get(name.split("/")[0])
        if name == "train":
            found.setdefault(RAILONE, say("ticket_train", language))
        elif chat:
            url = f"https://wa.me/{chat}?text=Hi"
            found.setdefault(url, say("ticket_metro", language, n=name))
    if len(set(needed)) == 1:  # it covers the whole trip
        found = dict.fromkeys(found, say("btn_ticket", language))
    return [(label, url) for url, label in found.items()]
