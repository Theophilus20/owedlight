# Owedlight

![Pull the plug. Owedlight counts the hours your house has no electricity and writes the complaint to your power company.](owedlight/static/card.png)

An old phone sits on a charger in the kitchen. At 13:00 the power goes and the charger dies. The phone tells an agent, and the agent writes down 13:00. At 22:00 the power is back, and it writes that down too.

At 9 pm every day it adds up the hours. If the electricity company gave less than it promised over the last week, there is a letter waiting with every date and time in it. You read it and press Send.

## Try it now

Open https://owedlight-showroom-cams3.sprites.app/

- **Sample house** is a house in Lagos with made-up days. Pull the plug, say why the light went, bring it back after 9 hours and read the letter.
- **Real test** uses your own device. It asks first, and Stop deletes what it wrote down. Open it in Chrome or Edge on a laptop, or in Chrome on an Android phone, and take the charger out. Your device signs the time, the server checks the signature, and the line appears in your record.
- **Try to cheat** has six buttons that try to fake a power cut, change the letter or send an email. The code answers each one.

No account is needed.

## Why

In Nigeria, homes on Band A pay the highest price for electricity because they are promised at least 20 hours a day. In August 2026, [46 of 247 Band A lines run by Eko and 52 of 165 run by Ikeja Electric missed the standard](https://nigeriacurrently.com/lagos-customers-endure-outages-as-band-a-feeders-fail/). Companies do credit some customers, but the company counts the hours itself, and most homes keep no count.

It also knows two rules in Great Britain and one in New York.

## How it uses Fly.io Sprites

| What the job needs | What does it |
| - | - |
| No messages for hours, then one | The Sprite sleeps, and a web request wakes it |
| A record that lasts for months | The files on the Sprite's disk are kept while it sleeps |
| A count at 9 pm local time | An automation with a time zone, which lets the Sprite sleep again afterwards |
| A public address for the phone and a private page for the owner | Two services on one Sprite. Only `door` is public |
| Email, files, speech and wording without keys in the code | Connectors for AgentMail, Box, Deepgram and OpenRouter |
| A page anyone can try | A second Sprite with no connectors |

There are two Sprites. `owedlight-home` is yours. `owedlight-showroom` gives each visitor a sample home and a charger record of their own, both in memory, and has no way to send anything.

```
phone or laptop ── signed message ──> door (public)  ──┐
                                                       ├── record on disk ── 9 pm count ── letter
you ───────────── Fly.io sign-in ──> pages (private) ──┘                                     │
                                                                    you press Send ── AgentMail
```

## What it will not do

- It does not guess. When the phone stops charging, it asks you whether the power went or someone unplugged it. An hour nobody can confirm is counted as light.
- AI does not decide anything. The rules are ordinary code in `owedlight/rules`, each with its source and the date it was checked. A language model may reword a letter, without seeing your name or customer number. If it changes, adds or moves one number, its version is thrown away.
- It does not send anything by itself. You approve one exact letter to one exact address. If a character changes afterwards, it is not sent. If the connection breaks while sending, it asks you to look instead of sending twice.
- It does not follow instructions in emails. Replies are saved for you to read.
- It stops if an old page is changed. Each day's page has a fingerprint of the page before it. If one does not match, no more letters are written.

## Languages

Every page, including the one on the phone, is in English, Spanish, French, Portuguese and Swahili. The phone keeps all five, so changing language needs no internet. Letters to the company stay in English.

Each language is one file in `owedlight/words`. A test fails if a sentence is missing or loses a number. Native speakers have not read the translations yet, so corrections are welcome.

## Limits

- The phone only knows whether its charger has power. Use a socket that goes off in a power cut, not one on an inverter or generator.
- The phone page needs Chrome on Android and has to stay open. iPhones do not let a web page see the charger. A Windows, Mac or Linux laptop works with `laptop/watch.py`.
- In Nigeria, compensation is worked out for a whole line from the company's figures. This record can back up a complaint, but it does not set the amount.

## Run it on your computer

Python 3.10 or later. Nothing to install. On Windows, run `pip install tzdata` once.

```
python -m owedlight showroom --port 8080
```

Open http://localhost:8080. For the real one, start `python -m owedlight home --port 8080` and `python -m owedlight door --port 8081`.

Tests:

```
pip install pytest
python -m pytest
```

There are 176 of them. They run against stand-ins for the four services in `tests/fake_services.py`.

## Put it on Fly.io

Install [flyctl](https://fly.io/docs/flyctl/install/) and run `fly auth login`. Then, in PowerShell:

```
.\deploy\setup.ps1 -Org your-org -What home
.\deploy\setup.ps1 -Org your-org -What showroom
```

Each run creates one Sprite, starts it, sets a monthly spending limit of $2 and prints its address. `-Update` sends new code later.

Then, in the Sprites dashboard, add connectors for Box, AgentMail, Deepgram and OpenRouter and allow only `owedlight-home` to use them. All four are optional. Without Box there is no second copy, without Deepgram the browser reads the count aloud, and without OpenRouter the plain letter is used. Without AgentMail nothing can be sent.

The company finds a customer by number, so no letter can be sent until Settings has your name and an account or meter number.

To disconnect a phone, press **Disconnect this phone** on its page, or **Disconnect** next to its name in Settings. For a laptop, run `python laptop/watch.py --leave`. The hours it saved stay in the record.

To receive replies, make a webhook in AgentMail for `message.received` that points to `/mail` on your door address, and paste its signing secret in Settings.

## Files

| | |
| - | - |
| `owedlight/events.py` | Pairing and signed messages |
| `owedlight/record.py` | Turns messages into hours of light and dark |
| `owedlight/chain.py` | One page a day, each tied to the last |
| `owedlight/rules/` | What each company owes |
| `owedlight/letters.py` | Writing, checking, approving and sending |
| `owedlight/evening.py` | The 9 pm count |
| `owedlight/hours.py` | Draws a day as 24 squares |
| `owedlight/static/live.js` | Watches a visitor's own charger on the public page |
| `owedlight/static/phone.js` | Watches the charger in a real house |
| `owedlight/words/` | The languages |
| `owedlight/home.py`, `door.py`, `showroom.py` | The three sites |
| `laptop/watch.py` | The laptop sensor |

## Colours and letters

The colours are number 284 in Sanzo Wada's *A Dictionary of Color Combinations*: sea green, Eugenia red, apricot yellow and dusky green. The headings are set in [Unbounded](https://fonts.google.com/specimen/Unbounded) and the text in [Onest](https://fonts.google.com/specimen/Onest).

## Others who count hours

[WetinNERCSay](https://github.com/phoenix-2203/wetinnercsay) publishes what the Nigerian regulator reports for each line. Owedlight counts from inside one house.

MIT licence.
