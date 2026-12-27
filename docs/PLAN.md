# SafarSaathi: implementation plan

Written 22 December 2026, from `SafarSaathi_Report.docx` (Sem VII).
Decided by the team: **Gemini for both language understanding and speech**, and **submission at the end of March or start of April 2027**.
Facts marked **[checked]** were looked up or measured on that date. Anything marked **[to test]** still has to be confirmed. Sprint 0 has started; its measurements are in [SPRINT0.md](SPRINT0.md) and marked **[tested]** here.

---

## 1. What we are building

A commuter sends a text, voice note or location pin on WhatsApp in Hindi, Marathi or English. They get back the next arrivals, a trip plan, the nearest stops, a reminder or a service alert, in the same language, within about 5 seconds.

**The rule everything follows (report §5.3):** the LLM only understands the question. Every time, route and ETA comes from OpenTripPlanner (OTP) or the database. The LLM never produces a number.

### Must, should, could

| Must have (demo fails without it) | Should have | Could have |
|---|---|---|
| Text queries in 3 languages | Voice notes | Fares (the metro and rail feeds include them) |
| Next arrivals: bus, metro, train | Reminders | A second city, to prove "city-agnostic" |
| Trip plan across modes | Metro service alerts | Spoken replies |
| Live or scheduled label on every ETA | Follow-ups ("and by bus?") | Usage dashboard |
| Location pin to nearest stops | Quick-reply buttons and list menu | |

If time runs short, cut from the right.

---

## 2. What we found that changes the report's design

### 2.1 Mumbai transit data exists, but it is unofficial

There is no official open GTFS feed for Mumbai that we could find. A community project, [reclaimchennai/India_GTFS](https://github.com/reclaimchennai/India_GTFS/tree/main/maharashtra), publishes all three modes **[checked]**:

| Feed | Size | Live data | Valid until | Licence |
|---|---|---|---|---|
| Bus: BEST, TMT, KDMT, VVMT | 1,609 routes, 10,279 stops, 99,080 trips | **Yes**, trip updates and positions | **15 Feb 2027** | MIT-0 |
| Metro 1, 2A, 2B, 3, 7 and Navi Mumbai | 7 routes, 110 stops | Alerts only | 7 Dec 2027 | ODbL |
| Suburban rail: WR, CR, Harbour, Trans-Harbour, Port | 8 routes, 124 stops, 3,255 trips | **No** | 31 May 2027 | ODbL 1.0 |

When we checked the live bus feed at 21:43 on 22 December, it was tracking 1,379 buses and predicting arrivals for 1,129 trips.

What this means for us:

- **"Real-time" means buses, and some local trains through RailRadar (section 2.6).** The feed's authors say no metro operator publishes train positions, and the suburban feed is timetable only. Metro must always be labelled "as per timetable", and so must any train RailRadar has no live data for. Objective VII in the report already covers this, so present it as a feature.
- **The bus timetable expires on 15 February 2027, in the middle of the project.** The nightly refresh has to work before then, and it must warn us when a feed has under 14 days left.
- **The bus timetable is about twice as fast as real buses [tested].** It has BEST buses averaging 36 km/h, when live data shows 14 to 17 km/h even at 11 pm. Uncorrected, OTP will recommend buses that lose to the train in real life. Only the travel times are wrong: the time at each stop is within 5 minutes of live buses half the time, and within 10 minutes 73% of the time (714 buses, Thursday 3 pm).
- **How the bot answers bus questions** (built on 24 December, `app/transit/buses.py`). It reads its own small file instead of OTP, which would need up to 1.9 GB with buses. Live times are used when a bus is tracked, and the timetable otherwise. Travel time is distance at 15 km/h, the speed we measured. Direct buses only: trips that change buses, or mix bus and train, still need OTP with corrected times.
- **Many timetabled buses may not be running.** Only 497 of the 1,142 BEST trips that should have been on the road were being tracked. The rest may have no tracker, or may not exist.
- **Some rail timetables are old.** The Central main line data is from October 2024 and Trans-Harbour from January 2024. Spot-check them against the current printed timetable. They agree with RailRadar **[tested]**: at Thane all 1,085 of our Central and Trans-Harbour locals are on its list, 1,083 of them within a minute. At Andheri 269 of 272 were. RailRadar may use the same source as our feed, so still check a few against the official timetable.
- **Metro times are partly headways** ("every 8 minutes"), not exact departures. Word those replies differently.
- **Use the rail feed from 22 December 2026 or later only.** Its authors withdrew earlier versions, which came from an m-Indicator export.
- **Permissions.** Credit the operators, reclaim.city and OpenStreetMap. The feed's terms say raw bus positions belong to the operators, so don't store or republish them. Ask Prof. Kuchiwale to send BEST a short letter requesting permission for academic use; it also helps in the viva.
- **It can stop without notice.** Keep a dated copy of every static feed that passes validation.

### 2.2 WhatsApp rules and cost

- **AI policy.** Meta bars AI providers from the platform when AI is the *primary* function, and allows it when "incidental or ancillary" ([terms](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform), last modified 23 Sep 2026) **[checked]**. SafarSaathi is a transit service that uses an LLM to read questions, which should be on the allowed side, but Meta decides. So the bot must decline off-topic questions and never act as a general chatbot.
- **Cost.** Since 1 October 2026 each business number gets 1,000 free service messages a month, and then every reply is charged ([pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)) **[checked]**. Send one message per answer, not three.
- **Test number.** Meta's free test number can message at most **5 registered phones** **[checked]**. That covers us and the guide, but the examiners' phones must be added before the viva.
- **User data.** WhatsApp messages must not be used to train or improve general AI models. Our evaluation questions must be written or recorded by us, not taken from user chats.
- **This rules out Gemini's free tier for WhatsApp messages.** On the free tier, Google uses what we send to improve its products, human reviewers may read it, and its terms say not to submit personal information ([terms](https://ai.google.dev/gemini-api/terms)) **[checked]**. On the paid tier it doesn't use our data that way. So we keep two separate Gemini projects:

  | Key | Used for | Cost |
  |---|---|---|
  | Free | Telegram testing by our own team, prompt work, our own evaluation questions and clips | Free, with daily limits |
  | Paid | Everything that arrives through WhatsApp, and all testing with commuters | Prepaid, usually $5 minimum |

- **Age.** Gemini's terms don't allow apps aimed at under-18s. Say in the welcome message that the service is for adults.

### 2.3 Telegram first, then WhatsApp

Meta's confirmation codes were not arriving, so on 24 December we decided to build and test on Telegram and add WhatsApp when the account works. **WhatsApp is still the goal the report promises.** Only the files in `app/channels/` differ; everything behind them is shared.

- **Why Telegram is easier:** the token comes from @BotFather in minutes, it is free, there is no limit of 5 test phones, and it runs on a laptop without a public address.
- **Same rule on user data.** Telegram's [terms](https://telegram.org/tos/bot-developers) also ban using bot messages to build AI models **[checked]**. So the free Gemini key answers only the Telegram IDs in `TELEGRAM_TESTERS`, which is our own team. Commuters need the paid key.
- **WhatsApp comes last** (decided on 27 December). First the bot is finished on Telegram, with live buses and day plans, and then we move it over. Its buttons, formatting and 24-hour rule are different, so keep at least three weeks for it. If Meta still blocks us in mid-February, agree with the guide to demo on Telegram.

### 2.4 Problems in the report's design to fix

| Report says | Problem | What we do |
|---|---|---|
| Phone numbers stored only as hashes (§4.3) | A reminder can't be sent to a hash | Keep the hash for lookup. Also store the number **encrypted**, only while a reminder is active, then delete it |
| Reminders and alerts pushed into the chat | Outside 24 hours from the user's last message, WhatsApp allows only pre-approved templates | v1 accepts reminders only within that 24-hour window |
| Redis merges live delays (§6.2) | OTP already merges GTFS-Realtime itself | Configure OTP's updater. Redis holds feed freshness, duplicate-message checks and rate limits |
| LLM composes and translates replies | Slower, costs more, and can alter numbers | Fixed reply templates in 3 languages, filled in by code |
| Java 21 (§3.2) | OTP 2.10.0, the current release, needs Java 25 | Use the official OTP Docker image, so nobody installs Java |
| Whisper transcribes voice notes (§3.2, §6.2) | Weak on Marathi, and too heavy for our laptops | Use Gemini. Update the report, and keep Whisper in the literature review |
| MahaBERT / IndicNLP | Not needed if Gemini extracts intent | Drop them, or use one as a comparison baseline in the evaluation |
| Stops table has only `name_hi`, `name_mr` | People use many spellings and landmarks | Add `stop_aliases` and `places` tables |
| No app combines modes (§2.2) | The Mumbai One app now covers 11 operators, and Google Maps shows live BEST buses | Update the literature review. Our difference is WhatsApp, voice, and Hindi/Marathi with no install. **Examiners are likely to ask this** |

### 2.5 What runs where

Commuters need only WhatsApp. Gemini runs on Google's servers, so no AI model runs on our machines. But three things are our own programs and need a computer that is switched on:

| Program | Why Gemini can't replace it |
|---|---|
| Our backend | WhatsApp has to deliver each message somewhere, and something has to send the reply |
| OpenTripPlanner | It works out routes and times from the real timetable. An LLM would make them up |
| PostgreSQL and Redis | They hold stops, sessions and reminders |

- **While building:** our laptops.
- **For the demo and commuter testing:** a cloud VM, as the report already plans (§5.3), so the bot doesn't depend on a laptop staying awake.

**Memory is the only hardware concern.** All of Mumbai runs on our 8 GB laptop: 2.1 GB to build the graph, 1.1 to 1.9 GB to serve it **[tested]**. It is tight, so close other programs while building, or use the small graph (metro and trains, 0.5 GB). The demo VM needs at least 4 GB.

### 2.6 Live trains: RailRadar

[RailRadar](https://railradar.in/docs) is an independent service with an API for Indian trains. It is not official. Its positions come from the phones of its app's users on board **[checked 24 December]**.

**Why it is worth trying**

- The free key returns delays, platform numbers and cancellations for Mumbai locals **[tested]**. Our own feeds have none of these.
- Its train numbers match ours, so a delay can be attached to the right trip in our timetable.
- It returns station and train names in Hindi and Marathi.

**What limits it**

- **Live locals could be withdrawn from the free plan.** The free key returns them today, but the pricing page lists "live suburban train data" only under Enterprise. Ask contact@railradar.in to confirm that our student project may use them.
- **The free plan allows 500 requests a month**, about 16 a day, for non-commercial use. The next plan is ₹999 a month for 30,000.
- **Many trains have no live data.** Of 143 locals on Andheri's two-hour board, 59 had only the timetable, and 35 more had not started yet **[tested]**.
- **Delays are mostly estimates.** On one running train, 3 stop times were observed and 8 predicted. Nobody has compared them with real trains yet, so note 20 arrivals at a station **[to test]**.
- **Terms:** we may show the data in our app. We may not scrape the website, resell the data or redistribute it in bulk, so none of it goes in our public repository.

**How the bot uses it** (built on 24 December, `app/transit/railradar.py`)

1. OTP still plans every trip from our timetable. RailRadar can't replace it: it has no buses, and one request per lookup would use up the quota.
2. When the first train of an answer is a local in the next two hours, ask RailRadar for that station's live board, find the train by number, and add its delay and platform. Trains later in the trip stay on the timetable; if a delay may break the change, the bot says so.
3. Look back 20 minutes, because a late train may still be on its way. Leave out trains that have gone, and name those that are cancelled.
4. Keep each board for a minute, so several users at one station cost one request.
5. Say "live" only if RailRadar has live data for that train. If it doesn't, or the quota is used up, or it is down, say "as per timetable".

Only `at-station`, `upcoming` and `departed` trains count as live. `scheduled` means RailRadar has no live data, and `not-started` trains have not left their first station.

---

## 3. Architecture

```
WhatsApp ──► Cloud API ──► POST /webhook ─┐
                                          ├─► Orchestrator ─► Reply templates ─► WhatsApp
Telegram ◄── we ask it for new messages ──┘      │                 (en / hi / mr)
                                                 │
          ┌──────────────────────────────┬───────┴────────┬──────────────┐
          ▼                              ▼                ▼              ▼
   Gemini understanding             Stop resolver     OTP client      Sessions,
   (text or voice in,               (aliases, fuzzy,  (departures,    reminders
    one call, JSON out)             PostGIS)          trip plans)
          │                              │                │              │
     Gemini API                      PostgreSQL     OTP 2.10 ◄── bus     PostgreSQL
     (Google's servers)              + PostGIS      (Docker)     live    + Redis
                                                                 feed
```

**No web simulator** (decided on 24 December). Telegram already lets us build and demo without WhatsApp. If the college network fails, we show the recorded video.

### Stack

| Part | Choice | Reason |
|---|---|---|
| Backend | Python 3.11, FastAPI, managed with `uv` | As in the report; both are already installed |
| Database | PostgreSQL 15 + PostGIS, Redis 7, in Docker | As in the report |
| Routing | `opentripplanner/opentripplanner:2.10.0` Docker image | Current release |
| Map | Geofabrik western-zone extract (226 MB), cropped to the Mumbai region | A smaller graph needs less memory |
| Language and speech | Gemini API, Google's official Python SDK | One provider, one key, text and voice |
| Background work | One asyncio loop inside the app | Enough for a prototype; no Celery |
| Tests | pytest, GitHub Actions | |

### Which Gemini model

Gemini models accept audio as well as text, so a voice note can go straight in and come back as the same JSON, in one call. That is simpler and faster than transcribing first.

| Model | Price per 1M tokens (in / out) | Per 1,000 queries | Role |
|---|---|---|---|
| `gemini-3.5-flash-lite` | about $0.30 / $2.50 | about $1 | Our text model: 29 of 30 test questions right. Accepts voice **[tested]**; accuracy on real voice notes **[to test]** |
| `gemini-helium` | $1.50 / $7.50 | about $4 | Use if Flash-Lite misses our targets. Accepts audio. Only 20 free requests a day, so testing it needs the paid key **[tested]** |
| `gemini-transcribe-1` | about $0.003 per minute of audio | | Fallback for voice, see below. Beta API only **[tested]** |

All three have a free tier. The estimates assume about 1,500 input and 200 output tokens per query; thinking tokens would add to that. Prices are from December 2026, so check them again before paying. Run the evaluation on both text models and keep the cheaper one that meets the targets.

**Backups** (built on 24 December, `app/understanding/backups.py`). On that day Gemini gave no answer within 10 s to about 1 in 7 questions. The backups get the same instructions and return the same JSON. If one names a place the user didn't write, its answer is thrown away.

| Service | Model | Limits | What it does with our messages |
|---|---|---|---|
| Groq | `qwen/qwen3.8-27b`, and `whisper-large-v3` for voice | Free: 10 a minute, 100 a day per model | [Not kept by default](https://console.groq.com/docs/your-data), but may be logged for up to 30 days to look into faults or abuse. Switch on "Zero Data Retention" in its settings before commuters use the bot **[checked]** |
| OpenRouter | `google/gemma-4-31b-it`, typed messages only | Needs credit. Its free models were too slow or busy **[tested]** | We ask only for companies that keep nothing |

`gpt-oss-120b` was quick on both, but it lost a place in about 1 of 4 short Hindi "via" questions.

### Voice: two routes to compare

1. **Direct:** send the audio to the model and get JSON back. One call, so the fastest.
2. **Transcribe first:** `gemini-transcribe-1` accepts up to 1,000 custom vocabulary terms, so we can give it our station and stop names. Then understand the text. Two calls, but possibly better on place names.

Both routes work with a computer-spoken English clip **[tested]**. Google's pages don't confirm Marathi by name for the transcription model, so our own recordings decide between them **[to test]**.

How good is Gemini on our languages? Percentage of words wrong in one 2026 benchmark (lower is better):

| | Gemini 3 Flash | Sarvam Saaras v3 | IndicConformer |
|---|---|---|---|
| Hindi | 14.5 | 14.5 | 13.8 |
| Marathi | 21.9 | 20.4 | 19.4 |

Gemini is close to the specialist Indian models. A separate paper put Whisper large-v3 at about 80% on Marathi. About one Marathi word in five is still wrong, though, so judge voice by **whether the right stop was found**, and always show the user what was heard. Keep the Gemini code in one file so Sarvam could replace it for voice if needed.

---

## 4. Core contracts

Agree these first. They let three people work in parallel.

**What Gemini returns for every message, typed or spoken**

```json
{
  "heard": "what the user said, word for word (voice notes only)",
  "language": "en | hi | mr",
  "intent": "next_arrival | plan_trip | nearest_stop | set_reminder | my_reminders | service_alert | help | out_of_scope",
  "origin": "text as the user said it, or null",
  "destination": "text or null",
  "mode": "any | bus | metro | train",
  "via": "a place to go through, or null",
  "route": "e.g. 332, or null",
  "time": { "type": "now | depart_at | arrive_by | later", "value": "HH:MM or null" },
  "follow_up": false
}
```

Gemini returns the place name as spoken. Our code, not Gemini, maps it to a stop.

**Follow-ups** (built on 24 December, `app/sessions/store.py`). The bot keeps each chat's last question for 10 minutes, in memory only. It goes to Gemini with the next message, and Gemini returns only what the new message says. Our code fills in the rest from the last question:

- "And after that?" gives `later`, and the search starts after the last train shown.
- "And back?" swaps the two places and starts from when the first trip arrives, unless the user gives a time. "By metro?" or "from Kurla?" changes one thing and keeps the others.
- When the bot asks where from or where to, or doesn't know a station, a name alone is the answer.
- A whole new trip starts again. Thanks and off-topic messages leave the last question as it was.

The follow-up instructions are sent only when there is a last question. Sending them every time made Gemini take a Marathi question for Hindi.

**Function boundaries**

```python
understand(message: Text | Audio, context: str | None) -> Query           # Gemini
resolve(place: str, near: LatLon | None, mode: Mode) -> list[Candidate]   # with scores
departures(stop_id: str, mode: Mode, limit: int) -> list[Departure]       # with is_live
plan(origin: StopId | LatLon, dest: StopId | LatLon, when: When, mode: Mode) -> list[Itinerary]
render(result: Result, language: Lang) -> OutgoingMessage                 # no LLM
```

Give `plan` a stop ID whenever we know the stop. A map point near Dadar station gave a 25-minute walk to a platform next door.

**When an ETA may be called live:** OTP marks it as real-time **and** the feed's timestamp is under 2 minutes old. If the source stops, the feed keeps serving its last data, so checking OTP's flag alone would label stale times as live.

**How stops are resolved**

1. Normalise: lower-case, strip "station", "stn", "स्टेशन", and Marathi endings ("अंधेरीहून" → "अंधेरी").
2. Exact match on aliases, then fuzzy match with RapidFuzz in both scripts.
3. If there is no good match, look in `places` (landmarks from OpenStreetMap).
4. One clear winner: use it. Several close ones: send up to 3 buttons ("Andheri station / Andheri metro / Andheri bus depot"). None: ask the user to rephrase or share a pin.

**Database:** the 8 tables in Fig. 5.3.1, plus `stop_aliases`, `places` and `feed_versions`. `trips` and `stop_times` also serve as the timetable fallback when OTP is down.

---

## 5. Repository layout

```
app/
  main.py            FastAPI app
  channels/          telegram.py, whatsapp.py
  understanding/     schema.py, prompt.py, gemini.py, backups.py
  stops/             resolver.py
  transit/           otp.py, freshness.py, fallback.py
  replies/           render.py, with the text in 3 languages
  sessions/          store.py, reminders.py
  orchestrator.py
pipeline/            download, validate, load, build aliases, build OTP graph
otp/                 build-config.json, router-config.json, interchanges.csv
eval/                questions/*.jsonl, clips/, run_eval.py
tests/
docs/                PLAN.md, SETUP.md, SPRINT0.md
docker-compose.yml
```

Keep API keys in `.env` and out of git. Keep feeds, map files and graphs out of git too.

---

## 6. Schedule

The report's weeks 1–5 (survey, analysis, design) are done. The dates below keep its sprint order and assume we start on **28 December 2026**.

| Phase | Dates |
|---|---|
| Sprint 0: setup and risk tests | 28 Dec – 3 Jan |
| Sprint 1: conversation | 4 – 17 Jan |
| Sprint 2: stops and routing | 18 – 31 Jan |
| Sprint 3: live ETAs and voice | 1 – 14 Feb |
| Sprint 4: pins, reminders, alerts | 15 – 28 Feb |
| Testing and evaluation | 1 – 14 Mar |
| Report and presentation | 8 – 21 Mar |
| **Ready to submit** | **21 Mar** |
| Buffer | 22 Mar until submission |

The buffer is for guide corrections, exams and printing. Don't plan features into it. To make 21 March realistic, **each sprint ends by writing its own section of the final report**, with screenshots, while the work is fresh.

### Sprint 0: setup and risk tests (28 Dec – 3 Jan)

Answer the questions that could sink the project before writing features.

- [x] Docker Compose with Postgres/PostGIS and Redis. CI is written, and runs once the project is on GitHub
- [x] **Test 1, OTP:** build a graph from the three feeds and the cropped map. Record build memory, running memory and time per query. Plan Andheri → Churchgate.
- [ ] **Test 2, WhatsApp:** create the Meta app and test number, and echo a message back through a tunnel
- [x] **Test 3, live data:** confirm a bus ETA from OTP changes when the live feed is on
- [ ] **Test 4, Gemini:** send 10 typed questions and 10 voice notes per language, trying both voice routes. Use real WhatsApp voice notes, to confirm their OGG format is accepted. *Typed questions are done on Flash-Lite; voice needs our recordings.*
- [x] **Test 5, live trains:** with a free RailRadar key, see whether Andheri's live board has live times for locals, and compare Thane's timetable with ours
- [ ] Agree the contracts in section 4

**Done when:** all four tests have a written result, and we have decided where OTP runs and which voice route to build.

### Sprint 1: conversation (4 – 17 Jan)

- [x] Telegram bot: text, voice notes and pins
- [x] First real answers, ahead of schedule: next trains and trip plans for trains and metro, from the timetable, in 3 languages
- [x] Trips that mix bus and train or metro (built on 25 December, `app/transit/mixed.py`). For a place that is not a walk from a station, the bot finds the stations a direct bus reaches, asks OTP for the trains between them, and joins the two. It allows 5 minutes between the bus and the train, and offers an auto instead. A direct bus is preferred if it takes about as long. One bus at each end; trips with two buses in a row are not covered
- [x] "Via Dadar" works. OTP 2.10 fails when asked to pass through a station of a metro line with no fixed times
- [ ] A fluent speaker checks every Hindi and Marathi reply in `app/replies/render.py`. Nearly all were reworded on 25 December
- [ ] WhatsApp, once the bot is complete on Telegram: webhook with Meta signature check. Return 200 at once and process in the background; ignore repeated message IDs.
- [ ] Gemini understanding with a few-shot prompt in 3 languages, including Hinglish and Romanised Marathi
- [x] Sessions, help, polite refusal of off-topic questions
- [ ] Language menu
- [ ] First 150 evaluation questions (120 so far, 19 of them follow-ups, 22 about day plans and live buses, 22 about famous places). The scoring script is ready
- [x] Deal with slow Gemini replies: "typing…" shows until the answer. If Gemini fails, or takes over 3 s (5 s for voice), Groq is asked too, then OpenRouter, and the first answer wins
- [x] Refuse a place that isn't in the message (`app/understanding/check.py`), whichever AI named it. Another AI is asked, and if none does better, the bot asks for the place. Gemini once invented one for "CSMT to Juhu Beach"
- [ ] Tune the backups on real voice notes: Groq's Whisper heard "Antheri" in our one computer-spoken clip
- [ ] Run `uv run python -m eval.check_buses` at different hours, above all at rush hour, and note the speeds. Averages only, not positions

**Done when:** "अंधेरीहून चर्चगेटला जायचंय, पुढची ट्रेन कधी?" returns the correct JSON on Telegram.

### Sprint 2: stops and routing (18 – 31 Jan)

- [x] Automatic updates, ahead of schedule (built on 25 December, `pipeline/update.py` and `app/updates.py`). The bot runs them by itself at night, or in the day if the last check was over 3 days ago. New data is built on the side and checked (nothing lost, trips on each of the next 7 days, our stations still there, buses found). The planner must then plan our test trips, or the old graph comes back. The team gets a daily message when a timetable has under 14 days left
- [x] Build the planner's graph again at least every 21 days. **It holds only 60 days of trips from the day it is built**, so without this, trains and metro would stop about two months after the last build, even with a valid timetable
- [ ] Aliases: feed translations for rail and metro, generated transliterations for 10,279 bus stops, hand-written nicknames for the 150 busiest places (CSMT/VT, Dadar, BKC)
- [x] Direct buses with live times, by stop name or station, in 3 languages
- [x] Replies that answer first: at most two options, kept apart, each as simple steps with its later times under it. "Fastest" is said only when trains, metro and direct buses were all compared
- [x] One layout for every message, made for everyday commuters (built on 25 December, `app/replies/render.py`). The answer comes first: when to leave, when they arrive, the fare. Then numbered steps, each starting with what to do ("Take the 6:08 Borivali AC local"). What matters less, such as the next trains or another way, is in cards below; a long one opens with a tap. Times are "6:05 PM", "शाम 6:05" and "संध्याकाळी 6:05". Lines are kept short enough for a small phone, a delay is always written next to its colour, and an arrow only ever points to a place, never from one time to another
- [ ] Look at the messages on 2 or 3 of our own phones, one of them small and one with large text. They were only checked in pictures drawn on a laptop. If lines still wrap badly, change `PHONE` in `render.py`
- [ ] WhatsApp needs its own version of `to_html` in `app/replies/markup.py`: it has bold, italics and quotes, but as far as we know no cards that open with a tap, so leave those out or send them when asked
- [x] Walking times corrected at Andheri, Dadar and CSMT, where the planner took people the long way round (`otp/interchanges.csv`)
- [ ] Time those three walks on the spot. Also check Mankhurd: the planner says 28 minutes between the train and metro stations, which are 123 m apart across the highway, and we found no proof of a shorter way
- [x] "Via Thane", in a question or a follow-up: that way is compared with the fastest one, in one reply. Trains and metro only; for buses the bot says it can't
- [x] Buttons under each answer, always in the same order: buy ticket, remind me, later times, way back, then other ways to travel. They need no Gemini. There can be 5, but WhatsApp allows 3 per message, so there the rest must go in a list menu
- [ ] **Correct the bus times** in OTP using the recorded speeds, before the graph is built. Check that 10 peak-hour bus trips take about as long as Google Maps says
- [x] Metro lines that only have "a train every N minutes" in the data (2A, 2B, 3, 7/9, Navi Mumbai): the bot says "every 7 min". The planner left them off departure lists and made up a train for every minute (`app/transit/metro.py`)
- [ ] Check those gaps between metro trains at a station or two
- [ ] Treat stations with several stops, such as Dadar, as one place
- [x] Places people name instead of a station: "Kanjur", "Powai", "Gateway of India", from 8,000 names on the map. The bot decides by itself and says which station it used and how far it is. No "did you mean" buttons (decided on 24 December): they make people stop and choose
- [ ] Check the 30 or so nicknames in `app/stops/landmarks.py` and `resolver.py`, and add any that are missing
- [ ] Next arrivals and trip plans from OTP; reply templates in 3 languages
- [ ] Rank by total time, transfers, then walking. Done for "next train": direct trains first, then a trip with a change if it arrives at least 10 minutes sooner

**Done when:** 20 real journeys match what we would do ourselves. **Show this to the guide; it is the first full demo.**

### Sprint 3: live ETAs and voice (1 – 14 Feb)

- [ ] OTP live updater, freshness check, live/scheduled label, timetable fallback
- [x] Train delays, platforms and cancellations from RailRadar
- [ ] Note 20 real train arrivals at a station and compare them with RailRadar
- [ ] Voice notes: download, send to Gemini, echo what was heard ("You asked: …")
- [x] A place lost while listening: "Kanjurmarg ते दिवा" got a list of all trains from Kanjurmarg. If a voice note about a trip names fewer than two places, what was heard is read once more as text, and the place is added if both readings agree on the rest. It costs one more Gemini request. A destination that the bot doesn't trust is now asked for (built on 25 December)
- [ ] Record 60 test clips and measure how often the right stop is found
- [x] Where a bus is now (built on 27 December, `Buses.track` and `app/channels/live_map.py`). "Where is bus 332?" says where it was last seen, how long ago, how many stops away, and when it comes. A button shows it on Telegram's own live map, which moves every 30 seconds for up to 30 minutes. The feed's "next stop" is a guess, often 3 stops past the last position, so we work out the nearest stop ourselves. Positions are kept for 30 seconds only and shown with credit, as the feed's terms ask
- [x] Where a metro train is now: **nobody publishes this.** We looked again on 27 December: the feed has no positions, and other projects place trains by the timetable. So the bot says so. For line 1 it adds where the next train should be by the timetable; the other lines only have "every 7 min"
- [ ] Try the live map on a real phone during the day, next to the bus itself or the operator's app
- [x] Follow-ups using the session ("and by metro?", "after that?", "and back?")
- [ ] "Anything earlier?" as a follow-up
- [ ] **Confirm the refresh has picked up a bus feed valid beyond 15 Feb**

**Done when:** a Marathi voice note gets a correct live bus ETA, and switching off the live feed changes the label to "scheduled".

### Sprint 4: pins, reminders, alerts (15 – 28 Feb)

- [x] Location pin to nearest stops with next departures, ahead of schedule: the nearest train station, metro station and bus stop, one short line for each departure, with only what they have time to reach. A pin also answers "Where are you starting from?", and "here" means the pin for 10 minutes. It is kept in memory only, and Gemini sees just the words "my location"
- [x] `/location` in the menu asks for their location with one button, "Send my location". On a computer they use 📎 or send a place name (built on 25 December)
- [x] Essential services nearby: hospitals, police and fire stations, pharmacies, toilets, ATMs and petrol pumps, by a button under the pin's reply or by asking ("nearest police station"). From OpenStreetMap, and always 112 first
- [x] Each place, station and bus stop near a pin is a button that sends it on Telegram's own map, with a Directions button. Telegram can't draw a route in the chat; a page that opens inside Telegram could, once we have a server with HTTPS
- [ ] Look for missing services: the map has no police station near Kalyan or in Kanjurmarg. Add them to OpenStreetMap, where they help everyone, then build the list again
- [x] Reminders, ahead of schedule (built on 25 December, `app/reminding.py` and `app/sessions/reminders.py`): in words ("remind me 10 minutes before the 6:15 Virar local from Dadar") or with the "Remind me" button. Checks for delays and cancellations just before sending. Who it is for and which train are encrypted, and deleted once it is sent or cancelled. One time only, within the next 24 hours
- [ ] Reminders on WhatsApp, inside its 24-hour window. They wait in a small SQLite file for now, because PostgreSQL would take memory our laptops need. Move them when we deploy, or change the report
- [ ] Repeating reminders ("every weekday at 8"), if there is time. WhatsApp needs an approved template for these
- [x] Metro service alerts, ahead of schedule (built on 25 December, `app/transit/alerts.py`). "Is metro 3 running?" gets the operators' notices. A trip that needs a closed line or station is planned another way, and says why. Delays and changes are shown above the trip, and reminders check for them too
- [ ] Check the alerts against the operators' posts on X during a real disruption. There was none in Mumbai's feed on 25 December, so they were only tested with made-up ones. The feed's status page gave 18 December as the last time it fetched Mumbai's posts, so it may miss some. That is why the bot never says "running normally" because it has no notices
- [ ] Alerts for local trains and buses: we found no feed. Live delays and cancellations come from RailRadar, trip by trip
- [x] Privacy, ahead of schedule (built on 25 December, `app/privacy.py`). `/privacy` or "do you store my voice messages?" says what goes to Google, Groq and OpenRouter, and what we keep. `/delete` or "delete my data" removes the last question, the location and all reminders. Both commands work without any AI, and for people who are not testers
- [x] A limit for each person, ahead of schedule (`app/sessions/limits.py`): 10 questions a minute and 100 a day, set in `.env`. The two commands and the hospital and police button always work. It doesn't protect RailRadar's 500 requests a month: one person could use those up within their daily limit. Gemini's free key allows 500 questions a day for everyone together, and one full evaluation run uses more than 60. When they run out, Groq answers
- [x] A day out with several places, which the report doesn't promise (built on 27 December, `app/transit/day.py`). "Tomorrow at 10 from Dadar: Gateway of India, Haji Ali for 2 hours and Juhu beach, then back" gives the shortest order and every ride, with a button for the full steps of each. "Skip Haji Ali" or "2 hours at Juhu" changes it. Up to 6 places. Places we can't reach, such as Elephanta, are named and left out
- [x] Famous places (built on 28 December, `app/stops/sights.py`). "What can I see near Colaba in half a day?", "temples near Dadar" or "where can I take my children on Sunday?" gives up to 5 places that are open then. They send where they start, and the day planner does the rest. "Plan my day from Thane" picks the places too. Everything comes from our own list, `app/stops/famous_places.csv`, never from the AI. A day plan now knows opening hours: it changes the order or leaves later to fit them, and says when a place is closed
- [ ] Check the list: 28 of its 40 rows have something in `to_check`, and `visit_minutes`, `fame` and `kids` are estimates in every row. Correct the row and put your initials in `checked_by`. Until then the bot asks people to check those hours themselves. A row with the status `closed` is never suggested
- [ ] Hotels and food near a place, from the map, with the way there. No booking: it needs contracts, payments and guests' personal details
- [x] Named days, in every question: "tomorrow", "on Sunday", "रविवारी"
- [ ] Have two people plan a real day with it and say what was wrong or missing
- [x] Fares and a "Buy ticket" button, which was only a "could have" (built on 25 December, `app/transit/fares.py`). Train and metro fares come from the timetables; the bus one has none. The button leads to the official app's page or WhatsApp chat, without a message in between, and the bot never handles money. With two tickets there are two buttons. Buses, and metros without a chat, have none. CSMT to Panvel (₹20, ₹100, AC ₹110) and Panvel to Vashi (₹15, ₹65, AC ₹70) match a 2026 news report
- [x] "Buy ticket" leads to RailOne in the Play Store, where people press "Open" (decided on 25 December). It can't open the app itself: on an Android phone we tried the railways' own link, five links that name the app and three to the Play Store's launcher, and none did. m-Indicator can, probably because an installed app may start another one; a Telegram bot can only send web links. The button uses our page, `web/railone/index.html`, hosted from the public repository `open-railone`. After a change, copy it there too
- [ ] Try that button on an iPhone. The railways list RailOne for their link there, so it may open the app
- [ ] Compare 10 fares with the RailOne app and 5 with each metro's chat. For a trip with a change we show the fare for the usual way between the two stations, and none for a longer way that someone asked to compare
- [ ] Send "Hi" to the three metro ticket chats and check that they answer: 96700 08889 (line 1), 86526 35500 (lines 2A and 7), 98730 16836 (line 3). They come from news reports that quote the operators. Then look for one for line 2B, the monorail and the Navi Mumbai metro
- [ ] Before anyone outside the team uses the bot: move to Gemini's paid key, switch on Zero Data Retention at Groq, and then change the privacy notice (`priv_words` in `app/replies/render.py`), which says that Google may keep and use messages. For WhatsApp, also change `deleted_not`, which mentions Telegram
- [ ] Deploy to the demo server with HTTPS

**Done when:** every row in "must have" and "should have" works on a real phone.

### Testing and evaluation (1 – 14 Mar)

Feature freeze on 1 March: only bug fixes after that. Finish writing the evaluation questions by 28 February, so these two weeks go on measuring and fixing. See section 7.

### Report and presentation (8 – 21 Mar)

- [ ] Join up the sections written in each sprint
- [ ] Replace "expected results" with measured ones; fix the points in section 2.4
- [ ] Record a backup demo video
- [ ] Rehearse the viva with the demo running on Telegram, and once with only the backup video

---

## 7. How we prove it works

| Metric | Target (report) | How we measure it |
|---|---|---|
| Language detection | ≥ 94% | 600 questions, 200 per language |
| Intent recognition | ≥ 90% | Same set |
| Understanding, en / hi / mr | 96 / 93 / 90% | Language, intent, origin and destination all correct |
| Questions resolved | ≥ 90% | Correct stop and a usable answer |
| Response time | ≤ 5 s | Median **and** 95th percentile, from webhook to send; text and voice reported separately |
| Live ETA error *(new)* | Report it | Predicted against actual arrival, 30 buses watched at a stop |
| Voice, right stop found *(new)* | Report it | 60 clips, quiet and noisy |

Rules that keep the numbers honest:

- Whoever writes the prompt doesn't write the test questions. No test question may appear in the prompt.
- With 200 questions per language, results are accurate to about ±3.5 points; with 100, about ±5. Fewer than 200 can't show a real gap between 93% and 90%.
- Compare against a baseline (keyword matching with RapidFuzz and no LLM). It shows what the LLM adds.
- Try it with 10–15 commuters, including some elderly ones. The test number allows only 5 phones, so use Telegram or register a real number.

---

## 8. Who does what

Pick by interest. Each role owns its folders and reviews one other.

| Role | Owns | Heaviest in |
|---|---|---|
| **A: Channel and backend** | `channels/`, `sessions/`, orchestrator, deployment | Sprints 1, 4 |
| **B: Transit data** | `pipeline/`, `otp/`, `transit/` | Sprints 0, 2, 3 |
| **C: Language** | `understanding/`, `stops/`, `replies/` | Sprints 1, 2, 3 |

Everyone writes 200 evaluation questions. Work on branches, merge through pull requests with one review, and demo every second Sunday.

---

## 9. Main risks

| Risk | Likelihood | What we do |
|---|---|---|
| Bus timetable is too optimistic, so trip plans are wrong | High | Correct the times from recorded speeds; use live times when there are any; say "about" |
| Gemini is sometimes slower than our 5 s target | High | Ask Groq after 3 s, then OpenRouter; apologise only if all fail; report the 95th percentile honestly |
| OTP runs out of memory | Low | Fits on 8 GB **[tested]**; small graph for daily work; cloud VM for the demo |
| Marathi voice notes are misheard | Medium | Test in week 1; give Gemini our stop names; show what was heard; offer buttons |
| Gemini's free limits run out during evaluation | Medium | Spread runs over several days, or use the paid key |
| Gemini changes or retires a model | Low | Model name in a config file; re-run the evaluation before switching |
| RailRadar stops giving us live locals, or we use up the 500 requests | Medium | It only adds to the timetable answer, so the bot works without it |
| Community feed goes down or expires | Medium | Dated copies; expiry warning; timetable fallback; backup video |
| Bus matched to the wrong trip | Medium | Known limit of the feed on frequent routes; say "about", and measure the ETA error |
| Meta rejects or restricts the app, or its codes never arrive | High | Telegram first; stay transit-only |
| Similar stop names confuse the bot | Medium | Take a name only when it is clear, and always show the full name we used; prefer stops near the user's pin |
| Exams eat a sprint | Medium | Cut "could", then "should" |

---

## 10. Before Sprint 0

1. **Accounts:** a Meta developer account and a Google AI Studio account with a free Gemini key. Add the paid project before Sprint 1 connects WhatsApp to Gemini. One teammate should own each. Never put keys in chat or in git.
2. **Hardware:** compare the three laptops. Whoever has 16 GB or more takes role B.
3. **Guide:** show Prof. Kuchiwale section 2, especially that live data covers buses and only some trains, and ask for the BEST letter.
4. **Dates:** submission is at the end of March or start of April. Get the exact date and the Sem VIII review dates, and adjust section 6.

---

## Sources

- Mumbai feeds, live data and terms: [India_GTFS](https://github.com/reclaimchennai/India_GTFS), [croyla/mumbai-gtfs](https://github.com/croyla/mumbai-gtfs), [Mumbai-Suburban-Rail-GTFS](https://github.com/TracksideTransport/Mumbai-Suburban-Rail-GTFS)
- Live trains: RailRadar [docs](https://railradar.in/docs), [pricing](https://railradar.in/pricing), [terms](https://railradar.in/terms)
- OTP: [tutorial](https://docs.opentripplanner.org/en/latest/Basic-Tutorial/), [live updaters](https://docs.opentripplanner.org/en/latest/GTFS-RT-Config/)
- WhatsApp: [pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing), [terms](https://www.facebook.com/legal/Meta-Terms-for-WhatsApp-Business-Platform), [getting started](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started)
- Gemini: [models](https://ai.google.dev/gemini-api/docs/models), [pricing](https://ai.google.dev/gemini-api/docs/pricing), [audio](https://ai.google.dev/gemini-api/docs/audio), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits), [terms](https://ai.google.dev/gemini-api/terms). The Flash-Lite price and OGG support came from an automated summary of these pages, so confirm both before relying on them
- Speech accuracy: [SraVaani 1.0, Table 3](https://arxiv.org/html/2608.08235) for Gemini, Sarvam and IndicConformer; [Dolphin paper](https://arxiv.org/pdf/2503.20212) for Whisper (read from a search extract; check the table before citing it). The two use different test sets
- Mumbai One: [Railway Gazette](https://www.railwaygazette.com/technology/integrated-transport-app-covers-multiple-mumbai-public-transport-operators/69845.article), [Knocksense](https://www.knocksense.com/mumbai/indias-first-common-mobility-app-mumbai-one-integrates-11-public-transport-services)
