"""Fixed replies in three languages, filled in by code. No LLM writes any of this."""

from datetime import datetime, timedelta

from app.replies.markup import bold, italic
from app.stops.resolver import Stations
from app.transit.buses import Bus
from app.transit.otp import Departure, Journey, Ride
from app.transit.railradar import Status

TEXT = {
    "en": {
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
        "ask_origin": 'Where are you starting from? Send a station name, such as "Dadar".',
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
        "ask_origin": "आप कहाँ से जा रहे हैं? स्टेशन का नाम भेजें, जैसे “दादर”।",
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
        "ask_origin": "तुम्ही कुठून निघणार आहात? स्थानकाचे नाव पाठवा, उदा. “दादर”.",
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
    "unknown": "🔍", "unknown_stop": "🔍", "same": "🤔", "no_route": "😕", "no_bus": "😕",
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
    hours, minutes = divmod(round(time.total_seconds() / 60), 60)
    return say("hours" if hours else "minutes", language, h=hours, n=minutes)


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
) -> str:
    """Each way to get there as its own option, step by step, with its other times under it.

    `compared` means every way we know was looked at, so the first may be called the fastest.
    `bus` is a direct bus that gets there sooner.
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
            if ride.towards != same.towards:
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
            heading = f"{bold(say('option', language, n=number))}\n{heading}"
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
    shown = [*found, faster] if faster else found
    notes = _notes([j.rides[0] for j in shown], statuses, cancelled, stations, language)
    apart = f"\n\n{DIVIDER}\n\n"
    start_with = apart if len(options) > 1 else "\n"
    text = f"{vehicles} {title}{start_with}{apart.join(options)}"
    return "\n\n".join([text, *([DIVIDER] if len(options) > 1 else []), *notes])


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
        rows.append("\n".join([f"{bold(f'{d.departs:%H:%M}')}  {line}", *late]))
    notes = _notes(found, statuses, cancelled, stations, language)
    return "\n\n".join([f"{vehicles} {title}", "\n".join(rows), *notes])


def buses(places: list[str], found: list[Bus], now: datetime, language: str) -> str:
    """Buses of the same route and stops together, with all their times on one line."""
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
        if same[0].arrives:
            minutes = round((same[0].arrives - same[0].departs).total_seconds() / 60)
            lines[1] += f", {say('ride', language, n=max(1, minutes))}"
        times = []
        for bus in same:
            time = f"{bus.departs:%H:%M}"
            time = time if times else bold(time)
            times.append(say("live_time", language, t=time) if bus.live else time)
        blocks.append("\n".join([*lines, ", ".join(times)]))
    live = any(bus.live for bus in found)
    return "\n\n".join([*blocks, italic(say("bus_live" if live else "bus_timetable", language))])
