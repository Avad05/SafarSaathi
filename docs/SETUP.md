# Setup

You need Git, [uv](https://docs.astral.sh/uv/) and Docker Desktop (running). Run everything from the project folder.

## 1. Install and test

```powershell
uv sync
uv run pytest
```

## 2. Keys

Copy `.env.example` to `.env` and put your keys in **`.env` only**. Git ignores `.env`; it does not ignore `.env.example`, so keys must never go there.

## 3. Transit data and route planner

```powershell
uv run python -m pipeline.download
uv run python -m pipeline.build_graph full
docker compose --profile otp up -d otp
uv run python -m pipeline.check_graph
```

The planner's own map is then at http://localhost:8080.

On a laptop that struggles, build the small graph (metro and trains, no buses):

```powershell
uv run python -m pipeline.build_graph small metro rail
$env:OTP_GRAPH = "small"
docker compose --profile otp up -d otp
uv run python -m pipeline.check_graph --no-bus
```

If Docker is short on memory, stop the planner first and add `--heap 1100m --limit 1500m` to the small build. It takes about 2½ minutes.

Walking times between stations are in `otp/interchanges.csv`. If you time one yourself, change it there, write `walked` as its source, and build the graph again.

Stop it with `docker compose --profile otp down` to get the memory back.

**Updates.** The bot looks for new timetables by itself while it is running: between 1 and 5 at night, or at any time if the last check was over 3 days ago. If there is something new, or the planner's graph is over 21 days old, it builds and checks everything, then swaps it in. Docker must be running for the planner's part. What happened is in `data/update.log`. If anything fails, the bot keeps the data it has.

To turn that off, put `AUTO_UPDATE=false` in `.env`. To update right now:

```powershell
uv run python -m pipeline.update
```

It warns everyone in `TELEGRAM_TESTERS` once a day when a timetable has less than two weeks left.

## 4. Gemini test

Typed questions:

```powershell
uv run python -m eval.run_eval
```

Backups for when Gemini is slow are optional: put a key from console.groq.com in `.env` as `GROQ_API_KEY`, and one from openrouter.ai as `OPENROUTER_API_KEY`. Groq allows only 100 questions a day, so test it on a few at a time:

```powershell
uv run python -m eval.run_eval --service groq --per-minute 6
```

Voice notes: record the 30 questions in `eval/questions/smoke.jsonl` as WhatsApp voice notes. Share the recording between the three of you, so there are different voices, and do some of them in a noisy place. Save each one from WhatsApp as `data/clips/01.ogg` for line 1, `02.ogg` for line 2, and so on. Then compare the two routes:

```powershell
uv run python -m eval.run_eval --clips data/clips
uv run python -m eval.run_eval --clips data/clips --transcribe
```

## 5. Telegram bot

1. In Telegram, open **@BotFather**, send `/newbot`, and choose a name and a username ending in `bot`. Each teammate needs their own bot, because only one laptop can run a bot at a time.
2. Put the token in `.env` as `TELEGRAM_TOKEN`. Anyone who has it controls your bot.
3. Start Docker Desktop, then the route planner. The small graph from step 3 is enough, because the bot looks up buses in its own file:

   ```powershell
   $env:OTP_GRAPH = "small"
   docker compose --profile otp up -d otp
   ```

   Make the bus file, `data/buses.sqlite`. It takes about 25 seconds. Updates make it again by themselves. If yours is from before 24 December, make it again, or the bot can't find bus stops near a location:

   ```powershell
   uv run python -m pipeline.build_buses
   ```

   Make the lists of landmarks and of hospitals, police stations and other services (`data/places.csv` and `data/services.csv`), once. It takes about 10 seconds. If you made them before 24 December evening, make them again, or the bot finds no services:

   ```powershell
   uv run python -m pipeline.build_places
   ```

   Then start the bot:

   ```powershell
   uv run python -m app.channels.telegram
   ```

4. Open your bot in Telegram, press **Start**, and send it any question. It replies with your Telegram ID.
5. Put the team's IDs in `.env`, separated by commas, as `TELEGRAM_TESTERS`. Stop the bot with Ctrl+C and start it again.
6. Ask about trains, the metro or buses, typed or by voice, such as "When is the next train from Kanjurmarg to Kalyan". Or share your location (📎, then Location) to see what is near you.

Reminders are only sent while the bot is running. If it was off, it says so when it starts again. They are kept, encrypted, in `data/reminders.sqlite`, and a new bot token makes old ones unreadable.

**Privacy.** The bot adds `/location`, `/privacy` and `/delete` to its menu in Telegram each time it starts. One person can ask 10 questions a minute and 100 a day. For a long test, raise `QUESTIONS_A_MINUTE` and `QUESTIONS_A_DAY` in `.env`. If you change what the bot stores or which AI gets the messages, change the privacy notice in `app/replies/render.py` too.

The bot's picture is `docs/brand/bot.png`. Upload it by sending `/setuserpic` to @BotFather.

Add only teammates to `TELEGRAM_TESTERS`: their messages go to Google with the free key.

## 6. WhatsApp test

1. At [developers.facebook.com](https://developers.facebook.com), create an app and add WhatsApp to it. Meta gives you a test number.
2. Under **WhatsApp > API Setup**, add your own phone as a recipient. The limit is 5.
3. Fill in the four `WHATSAPP_` lines in `.env`. The verify token is any random text you choose.
4. Start the app:

   ```powershell
   uv run uvicorn app.main:app --port 8000
   ```

5. In a second terminal, open a temporary public address to it:

   ```powershell
   docker run --rm cloudflare/cloudflared tunnel --url http://host.docker.internal:8000
   ```

6. Under **WhatsApp > Configuration**, enter the `https://….trycloudflare.com` address from step 5 followed by `/webhook`, and your verify token. Subscribe to `messages`.
7. Send a text, a voice note and a location pin to the test number. Each should get a reply describing what arrived.

The public address changes every time step 5 is restarted, so update it in Meta's settings when it does.
