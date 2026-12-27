<p align="center">
  <img src="docs/brand/bot.png" alt="SafarSaathi" width="120">
</p>

<h1 align="center">SafarSaathi</h1>

<p align="center">
  Ask how to get around Mumbai by train, metro or bus, in English, Hindi or Marathi.<br>
  Type it, send a voice note, or share your location.
</p>

<p align="center">
  <a href="https://github.com/Avad05/SafarSaathi/actions/workflows/ci.yml"><img src="https://github.com/Avad05/SafarSaathi/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</p>

SafarSaathi is a chat assistant for Mumbai's public transport, built as a final-year major project by three students. It runs on Telegram today. WhatsApp is the goal: that side can receive messages, but doesn't answer questions yet.

![The same trip from Dadar to Versova, answered in English, Hindi and Marathi](docs/brand/replies.png)

## What it can do

- **Plan a trip** by train, metro and bus, with a change where that is faster: "Dadar to Versova"
- **Next departures** from a station or bus stop: "next train from Kanjurmarg to Kalyan"
- **Where the bus is now:** "where is bus 332?", or a button that shows the bus moving on Telegram's own map
- **Famous places:** "what can I see near Colaba in half a day?" lists places that are open then, by type if you like: beaches, temples, museums, markets, or somewhere for children
- **Plan a day out:** name up to six places, or let it pick them, and it finds the best order, plans every ride between them and says if one is closed
- **Live information** where it exists: bus times and positions, and delays, platforms and cancellations for many local trains. Every reply says what is live and what is only from the timetable. No metro in Mumbai shares where its trains are, so the bot says so and uses the timetable
- **Follow-ups** such as "after that?", "and back?" or "via Thane", or the buttons under each reply
- **What is near you:** stations, bus stops, hospitals, police stations, pharmacies and more, from a shared location or `/location`
- **Reminders** before a train, metro or bus leaves, checked again for delays
- **Fares** for trains and the metro, and buttons that lead to RailOne in the app store, or to the metro's WhatsApp chat, to buy a ticket
- **Metro notices** about closures and delays, and trips planned around them
- **Privacy:** `/privacy` says what happens to people's messages, and `/delete` removes what the bot has stored about them

## How it works

**The AI only reads the question. It never writes a time, a route or a fare.** Those come from timetables, a route planner and live feeds, and are put into fixed replies.

```mermaid
flowchart LR
    user([Text, voice note<br>or location]) --> channel[Telegram]
    channel --> reader["Gemini reads the question<br>(Groq and OpenRouter as backups)"]
    reader --> brain[Orchestrator]
    brain --> stops[Station and<br>place names]
    brain --> otp[OpenTripPlanner:<br>trains and metro]
    brain --> buses[Bus timetable<br>and live buses]
    brain --> live[RailRadar delays,<br>metro notices]
    brain --> reply[Fixed replies in<br>3 languages]
    reply --> channel
```

Built with Python 3.11, [OpenTripPlanner](https://www.opentripplanner.org/) 2.10 in Docker, and the Gemini API.

## Run it yourself

You need Git, [uv](https://docs.astral.sh/uv/) and Docker Desktop. An 8 GB laptop is enough with the small graph used here.

1. Get the code and check that it works. This needs no keys, no data and no Docker:

   ```
   git clone https://github.com/Avad05/SafarSaathi.git
   cd SafarSaathi
   uv sync
   uv run pytest
   ```

2. Copy `.env.example` to `.env` and fill in two keys. Never commit `.env`.
   - `GEMINI_FREE_KEY` from [Google AI Studio](https://aistudio.google.com/)
   - `TELEGRAM_TOKEN` from [@BotFather](https://t.me/BotFather)

   The RailRadar, Groq and OpenRouter keys are optional.

3. With Docker running, download the timetables and build the data:

   ```
   uv run python -m pipeline.download
   uv run python -m pipeline.build_graph small metro rail
   uv run python -m pipeline.build_buses
   uv run python -m pipeline.build_places
   ```

4. Start the route planner. In PowerShell:

   ```powershell
   $env:OTP_GRAPH = "small"
   docker compose --profile otp up -d otp
   ```

   On Linux or macOS:

   ```bash
   OTP_GRAPH=small docker compose --profile otp up -d otp
   ```

5. Start the bot:

   ```
   uv run python -m app.channels.telegram
   ```

6. Send your bot a message. It replies with your Telegram ID. Put that in `.env` as `TELEGRAM_TESTERS` and start the bot again: it only answers people on that list.

[docs/SETUP.md](docs/SETUP.md) has the details, including less memory, updates, voice tests and WhatsApp.

## Project layout

| Folder | What is in it |
|---|---|
| `app/channels/` | Telegram and WhatsApp |
| `app/understanding/` | Turning a message into a question the code can use |
| `app/stops/` | Matching names, spellings and landmarks to stations and stops |
| `app/transit/` | Trips, buses, delays, fares and metro notices |
| `app/replies/` | Every reply, in three languages |
| `app/sessions/` | Follow-ups, reminders and limits |
| `app/orchestrator.py` | Connects all of these |
| `pipeline/` | Downloads timetables and maps, and builds the data |
| `otp/` | Route planner settings, and walking times between stations |
| `eval/` | Test questions, and a script that scores the AI on them |
| `tests/` | Automatic tests |
| `docs/` | [Plan and progress](docs/PLAN.md), [setup](docs/SETUP.md), [first measurements](docs/SPRINT0.md) |

## Contributing

1. Fork the repository and make a branch.
2. Make your change, with a test for it.
3. Run the same checks as GitHub:

   ```
   uv run ruff check .
   uv run ruff format .
   uv run pytest
   ```

4. Open a pull request to `main`. The checks run by themselves on Linux and Windows and need no keys. If it is your first one here, a maintainer has to approve the run first.

Please keep to these:

- No keys, phone numbers, locations or people's messages in the code, tests or questions.
- Never let the AI write a time, route or fare.
- Every text in `app/replies/render.py` must exist in all three languages. Corrections to the Hindi and Marathi are very welcome.
- Tests must not use the network or the files in `data/`.

## Data and credits

- Timetables, live buses and metro notices: [India_GTFS](https://github.com/reclaimchennai/India_GTFS) and [reclaim.city](https://reclaim.city), a community project. The train and metro timetables are under the Open Database License (ODbL)
- Maps and places: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL
- Train delays and platforms: [RailRadar](https://railradar.in), estimates from an independent service

The data itself is not in this repository. SafarSaathi is a student project and is not connected to Indian Railways, BEST or any metro operator. Times can be wrong, so check before a trip that matters.
