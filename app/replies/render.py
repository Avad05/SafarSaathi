"""Fixed replies in three languages, filled in by code. No LLM writes any of this."""

from datetime import datetime, timedelta

from app.stops.resolver import Stations
from app.transit.otp import Departure, Journey, Ride
from app.transit.railradar import Status

TEXT = {
    "en": {
        "title": "{a} to {b}",
        "board": "Next from {a}",
        "tomorrow": "tomorrow",
        "towards": "towards {x}",
        "changes": "changes: {n}",
        "walk_to": "Walk {n} min to {x}",
        "timetable": "As per timetable, not live.",
        "with_live": "Live delays are estimates from RailRadar. Other times are as per timetable.",
        "late": "Live: {n} min late, leaves {t}",
        "early": "Live: {n} min early, leaves {t}",
        "on_time": "Live: on time",
        "platform": "Platform {p}",
        "cancelled": "Cancelled: {trains}",
        "miss": "This train is late, so you may miss the change.",
        "heard": "You said: {text}",
        "ask_origin": 'Where are you starting from? Send the whole trip, such as "Dadar to Thane".',
        "ask_destination": 'Where are you going? Send the whole trip, such as "Dadar to Thane".',
        "unknown": 'I couldn\'t find a train or metro station called "{name}".',
        "same": "Those are the same place. Where are you going?",
        "no_bus": "I can't answer bus questions yet. Ask me about trains or the metro.",
        "no_route": "I found no train or metro for that trip around that time.",
        "down": "I can't look up times right now. Please try again in a few minutes.",
        "not_yet": "I can't do that yet. I can tell you train and metro times.",
        "off_topic": "I can only help with public transport in Mumbai.",
        "help": 'Ask me about trains or the metro, such as "next train from Dadar to Thane".',
    },
    "hi": {
        "title": "{a} से {b}",
        "board": "{a} से अगली गाड़ियाँ",
        "tomorrow": "कल",
        "towards": "दिशा: {x}",
        "changes": "बदलाव: {n}",
        "walk_to": "पैदल {n} मिनट: {x}",
        "timetable": "समय टाइमटेबल के अनुसार है, लाइव नहीं।",
        "with_live": "लाइव देरी RailRadar का अनुमान है। बाकी समय टाइमटेबल के अनुसार है।",
        "late": "लाइव: {n} मिनट देरी, {t} बजे छूटेगी",
        "early": "लाइव: {n} मिनट पहले, {t} बजे छूटेगी",
        "on_time": "लाइव: समय पर",
        "platform": "प्लेटफ़ॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "यह ट्रेन देरी से है, इसलिए अगली ट्रेन छूट सकती है।",
        "heard": "आपने कहा: {text}",
        "ask_origin": "आप कहाँ से जा रहे हैं? पूरा सफ़र लिखें, जैसे “दादर से ठाणे”।",
        "ask_destination": "आपको कहाँ जाना है? पूरा सफ़र लिखें, जैसे “दादर से ठाणे”।",
        "unknown": "मुझे “{name}” नाम का कोई ट्रेन या मेट्रो स्टेशन नहीं मिला।",
        "same": "दोनों जगह एक ही हैं। आपको कहाँ जाना है?",
        "no_bus": "मैं अभी बस के बारे में नहीं बता सकता। ट्रेन या मेट्रो के बारे में पूछें।",
        "no_route": "उस समय के आसपास इस सफ़र के लिए कोई ट्रेन या मेट्रो नहीं मिली।",
        "down": "अभी समय नहीं देख पा रहा हूँ। कृपया कुछ मिनट बाद फिर कोशिश करें।",
        "not_yet": "यह मैं अभी नहीं कर सकता। मैं ट्रेन और मेट्रो का समय बता सकता हूँ।",
        "off_topic": "मैं सिर्फ़ मुंबई के सार्वजनिक परिवहन में मदद कर सकता हूँ।",
        "help": "ट्रेन या मेट्रो के बारे में पूछें, जैसे “दादर से ठाणे की अगली ट्रेन”।",
    },
    "mr": {
        "title": "{a} ते {b}",
        "board": "{a} येथून पुढच्या गाड्या",
        "tomorrow": "उद्या",
        "towards": "दिशा: {x}",
        "changes": "बदल: {n}",
        "walk_to": "पायी {n} मिनिटे: {x}",
        "timetable": "वेळा वेळापत्रकानुसार आहेत, लाइव्ह नाहीत.",
        "with_live": "लाइव्ह उशीर हा RailRadar चा अंदाज आहे. बाकी वेळा वेळापत्रकानुसार आहेत.",
        "late": "लाइव्ह: {n} मिनिटे उशिरा, {t} वाजता सुटेल",
        "early": "लाइव्ह: {n} मिनिटे लवकर, {t} वाजता सुटेल",
        "on_time": "लाइव्ह: वेळेवर",
        "platform": "प्लॅटफॉर्म {p}",
        "cancelled": "रद्द: {trains}",
        "miss": "ही ट्रेन उशिरा आहे, त्यामुळे पुढची ट्रेन चुकू शकते.",
        "heard": "तुम्ही म्हणालात: {text}",
        "ask_origin": "तुम्ही कुठून निघणार आहात? पूर्ण प्रवास लिहा, उदा. “दादर ते ठाणे”.",
        "ask_destination": "तुम्हाला कुठे जायचे आहे? पूर्ण प्रवास लिहा, उदा. “दादर ते ठाणे”.",
        "unknown": "“{name}” नावाचे रेल्वे किंवा मेट्रो स्थानक सापडले नाही.",
        "same": "दोन्ही ठिकाणे एकच आहेत. तुम्हाला कुठे जायचे आहे?",
        "no_bus": "मी अजून बसबद्दल सांगू शकत नाही. ट्रेन किंवा मेट्रोबद्दल विचारा.",
        "no_route": "त्या वेळेच्या आसपास या प्रवासासाठी ट्रेन किंवा मेट्रो सापडली नाही.",
        "down": "आत्ता वेळा पाहता येत नाहीत. कृपया काही मिनिटांनी पुन्हा प्रयत्न करा.",
        "not_yet": "हे मला अजून करता येत नाही. मी ट्रेन आणि मेट्रोच्या वेळा सांगू शकतो.",
        "off_topic": "मी फक्त मुंबईच्या सार्वजनिक वाहतुकीबद्दल मदत करू शकतो.",
        "help": "ट्रेन किंवा मेट्रोबद्दल विचारा, उदा. “दादर ते ठाणे पुढची ट्रेन”.",
    },
}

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
    return TEXT[language][key].format(**values)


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


def _title(text: str, when: datetime, now: datetime, language: str) -> str:
    return f"{text} ({say('tomorrow', language)})" if when.date() > now.date() else text


def _line_and_direction(ride: Ride | Departure, stations: Stations, language: str) -> str:
    towards = stations.translate(ride.towards, language)
    return f"{line_name(ride.line, language)}, {say('towards', language, x=towards)}"


def misses_change(journey: Journey, statuses: dict[Ride | Departure, Status]) -> bool:
    status = statuses.get(journey.rides[0])
    if len(journey.rides) == 1 or not status or not status.live:
        return False
    arrives = journey.rides[0].arrives + timedelta(minutes=status.delay)
    return arrives > journey.rides[1].departs


def _status(train: Ride | Departure, status: Status | None, language: str) -> str:
    """ "Live: 7 min late, leaves 14:30. Platform 3", or as much of it as we know."""
    if not status:
        return ""
    parts = []
    if status.live:
        time = f"{train.departs + timedelta(minutes=status.delay):%H:%M}"
        key = "late" if status.delay > 1 else "early" if status.delay < -1 else "on_time"
        parts.append(say(key, language, n=abs(status.delay), t=time))
    if status.platform:
        parts.append(say("platform", language, p=status.platform))
    return ", ".join(parts)


def _footer(
    shown: list[Ride] | list[Departure],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Ride] | list[Departure],
    stations: Stations,
    language: str,
) -> list[str]:
    trains = [f"{t.departs:%H:%M} {stations.translate(t.towards, language)}" for t in cancelled]
    live = bool(trains) or any(t in statuses and statuses[t].live for t in shown)
    return [
        *([say("cancelled", language, trains=", ".join(trains))] if trains else []),
        say("with_live" if live else "timetable", language),
    ]


def journeys(
    found: list[Journey],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Ride],
    now: datetime,
    stations: Stations,
    language: str,
) -> str:
    def name(english: str) -> str:
        return stations.translate(english, language)

    def walk(minutes: int, to: str) -> list[str]:
        return [f"• {say('walk_to', language, n=minutes, x=to)}"] if minutes >= SHORT_WALK else []

    start = stations.name(found[0].origin, language)
    end = stations.name(found[0].destination, language)
    title = say("title", language, a=start, b=end)
    blocks = [_title(title, found[0].rides[0].departs, now, language)]
    for journey in found:
        rides = journey.rides
        leaves = journey.starts if journey.walk_before >= SHORT_WALK else rides[0].departs
        arrives = journey.ends if journey.walk_after >= SHORT_WALK else rides[-1].arrives
        times = f"{leaves:%H:%M} → {arrives:%H:%M}"
        text = _status(rides[0], statuses.get(rides[0]), language)
        status = [text] if text else []
        steps = [
            *walk(journey.walk_before, name(rides[0].origin)),
            *(
                f"• {ride.departs:%H:%M} {name(ride.origin)} → {ride.arrives:%H:%M} "
                f"{name(ride.destination)}\n  {_line_and_direction(ride, stations, language)}"
                + "".join(f"\n  {line}" for line in status if ride is rides[0])
                for ride in rides
            ),
            *walk(journey.walk_after, stations.name(journey.destination, language)),
        ]
        if len(rides) > 1:
            times += f", {say('changes', language, n=len(rides) - 1)}"
        elif len(steps) == 1 and (name(rides[0].origin), name(rides[0].destination)) == (
            start,
            end,
        ):
            steps = [_line_and_direction(rides[0], stations, language), *status]
        if misses_change(journey, statuses):
            steps.append(say("miss", language))
        blocks.append("\n".join([times, *steps]))
    shown = [journey.rides[0] for journey in found]
    return "\n\n".join([*blocks, *_footer(shown, statuses, cancelled, stations, language)])


def board(
    station: str,
    found: list[Departure],
    statuses: dict[Ride | Departure, Status],
    cancelled: list[Departure],
    now: datetime,
    stations: Stations,
    language: str,
) -> str:
    title = _title(say("board", language, a=station), found[0].departs, now, language)
    rows = []
    for d in found:
        rows.append(f"{d.departs:%H:%M}  {_line_and_direction(d, stations, language)}")
        if status := _status(d, statuses.get(d), language):
            rows.append(f"  {status}")
    footer = _footer(found, statuses, cancelled, stations, language)
    return "\n\n".join([title, "\n".join(rows), *footer])
