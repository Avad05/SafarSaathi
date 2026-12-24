# Sprint 0 results

Measured on 22 December 2026, on the 8 GB laptop (i3-10110U, no graphics card). To repeat any of it, see [SETUP.md](SETUP.md).

| Test | Result |
|---|---|
| 1. Route planner | **Passed.** All of Mumbai runs on this laptop |
| 2. WhatsApp | **Waiting** for a Meta account. The code is ready and tested locally. We are starting on Telegram instead |
| 3. Live bus data | **Passed.** Live times reach the planner and change its answers |
| 4. Gemini | **Typed: passed** on Flash-Lite. **Voice: waiting** for our recordings. Helium not tested |
| 5. Live trains | **Passed.** A free RailRadar key returns live Mumbai locals |

## Decisions

- **Where OTP runs:** on our own laptops while building, and on a cloud VM with at least 4 GB of memory for the demo.
- **Text model:** `gemini-3.5-flash-lite`.
- **Voice route:** still open. Both routes work; the recordings will decide.

## 1. Route planner

| | Metro and trains only | Everything, with buses |
|---|---|---|
| Time to build | 52 s | 3 min 32 s, about half of it an optional report that is now off |
| Peak memory while building | 1.25 GB | 2.1 GB |
| Memory while serving | 0.5 GB | 1.1 to 1.9 GB |
| Time to start | 12 s | 28 s |

Time to plan a journey, over 40 different journeys with buses included:

| | Median | 95th percentile |
|---|---|---|
| One at a time | 0.3 s | 1.2 s |
| Four at once | 1.0 s | 3.8 s |

Every journey got a route. Andheri to Churchgate gives a direct Western line train, 34 to 36 minutes on board.

Windows was down to 0.4 GB of free memory during the full build. Close the browser and editor first.

## 2. WhatsApp

The app starts, answers through Docker's network as the tunnel will, and refuses unsigned messages and wrong verify tokens. It has not exchanged a message with WhatsApp.

## 3. Live bus data

At 11 pm, at 303 stops, over the next 30 minutes:

- 2,993 arrivals, of which 785 were live. 784 of those differed from the timetable.
- Of the 599 we could match to the live feed, 564 (94%) agreed within a minute.
- OTP accepts about 84% of the live updates. Nearly all the rest are extra buses that aren't in the timetable, with times OTP considers invalid. It leaves those buses out, so we will miss some that are really running.

## 4. Gemini

30 typed questions, 10 per language, written by Claude. This is a smoke test, **not** the evaluation in section 7 of the plan.

| Run on `gemini-3.5-flash-lite` | Fully right | Median | 95th percentile |
|---|---|---|---|
| All 30, sent quickly | 29 of 30 | not fair, rate-limited | |
| All 30, 10 a minute | 27 of 28, 2 gave up after 10 s (our voice test overlapped) | 1.7 s | 9.1 s |
| 10 of them, nothing else running | 10 of 10 | 2.3 s | 8.9 s (the slowest one) |

- The one mistake, both times: "Sion hospital la dadar pasun konti bus jate" returned `दादर`, not `dadar`. The place is right but the script is wrong. The stop resolver matches both scripts, so it should not matter.
- **Some replies take about 9 s**, even with no rate limiting. That breaks our 5 s target by itself.
- **`gemini-helium` is limited to 20 requests a day on the free tier**, so it has no score yet. That needs the paid key.
- **Voice:** both routes answered a computer-spoken English clip correctly. That only proves the code works. It says nothing about Hindi, Marathi, noise or real WhatsApp recordings.

## 5. Live trains

Added on 24 December, using [RailRadar](https://railradar.in/docs) with a free key at 1:28 pm.

| | Andheri | Thane |
|---|---|---|
| Locals on the two-hour live board | 143 | 123 |
| At the station, approaching or departed | 46 | 35 |
| Not started yet | 35 | 57 |
| Timetable only | 59 | 30 |
| Cancelled | 3 | 1 |

- Replies took 0.1 to 0.2 s, and station and train names come in Marathi when asked.
- Train numbers match our timetable, so delays can be attached to our trips. At Thane, 1,083 of our 1,085 locals are within a minute of RailRadar's times.
- **Not tested:** whether the delays are right. Someone has to stand at a station and compare.

## What we learned that changes the plan

### The bus timetable is about twice as fast as real buses

| BEST buses | Median speed, straight line between stops |
|---|---|
| Timetable, about the same at every hour | 36 km/h |
| Live predictions, 425 buses at 11 pm | 17 km/h |
| Measured from positions a minute apart, 93 buses at 11 pm | 14 km/h |

That leaves out the worst part: **4 in 10 BEST trips in the timetable finish their whole route in 5 minutes or less**, typically 12 stops in 3 minutes.

So a planned bus journey looks far too quick, and OTP picks buses over trains that would win in real life. Example: it suggests Bandra to Chembur by bus in 15 minutes at 9 am. We measured this late at night, so the daytime gap is probably wider.

**What to do:** correct the bus times in the nightly pipeline, before building the graph (Sprint 2). To know by how much, record average speeds by route and hour from the live feed, starting in Sprint 1. Store the averages only, not bus positions, which belong to the operators.

### Dadar is two stations

The Western and Central stations are separate stops with no link. Starting from a map point between them gave a 25-minute walk to a platform next door; starting from the station's stop ID gave the right answer. So the bot must send OTP a **stop ID** whenever it knows the stop, and must treat stations like Dadar as one place with several stops.

### Gemini's library hides rate limits

When we go over the limit it waits and retries for 25 seconds or more without an error. Our code now gives up after 10 seconds, and the evaluation script reports rate limiting.

## Still to do

- [ ] Blank the Gemini key in `.env.example`, which git would publish. It belongs in `.env` only.
- [ ] Meta developer account, test number and the four `WHATSAPP_` values ([SETUP.md](SETUP.md), step 6)
- [ ] Record the 30 questions as WhatsApp voice notes, then compare the two voice routes ([SETUP.md](SETUP.md), step 4)
- [ ] Paid Gemini key, then score `gemini-helium`
- [ ] All three of us read and agree section 4 of the plan
