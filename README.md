# Owedlight

![Pull the plug. Owedlight counts the hours your house has no electricity and writes the complaint to your power company.](owedlight/static/card.png)

An old phone sits on a charger in the kitchen. At 13:00 the power goes and the charger dies. The phone tells an agent, and the agent writes down 13:00. At 22:00 the power is back, and it writes that down too.

At 9 pm every day it adds up the hours. If the electricity company gave less than it promised over the last week, there is a letter waiting with every date and time in it. You read it and press Send.

## Try it now

Open https://owedlight-home-cams3.sprites.app/

- **Sample house** is a house in Lagos with made-up days. Pull the plug, say why the light went, bring it back after 9 hours and read the letter.
- **Real test** uses your own device. It asks first, and Stop deletes what it wrote down. In Chrome, Edge or Opera it watches the charger: take it out. Firefox, Safari and iPhones do not let a page see the charger, so there it watches the internet, which stops when the router loses power: turn off Wi-Fi. There is also a button to say the light went off. Your device signs the time, the server checks the signature, and the line appears in your record. Press **The power went** and the letter opens right away. When the light is back, that time goes into it by itself. Type your name and your account or meter number, and open the letter in your own email or copy it.
- **Try to cheat** has six buttons that try to fake a power cut, change the letter or send an email. The code answers each one.
- **Sign in** is for the owner of the site. It leads to the real record, the letters and the settings.

Everything except **Sign in** works without an account.

## Why

In Nigeria, homes on Band A pay the highest price for electricity because they are promised at least 20 hours a day. In August 2026, [46 of 247 Band A lines run by Eko and 52 of 165 run by Ikeja Electric missed the standard](https://nigeriacurrently.com/lagos-customers-endure-outages-as-band-a-feeders-fail/). Companies do credit some customers, but the company counts the hours itself, and most homes keep no count.

It also knows two rules in Great Britain and one in New York.

## How it uses Fly.io Sprites

| What the job needs | What does it |
| - | - |
| No messages for hours, then one | The Sprite sleeps, and a web request wakes it |
| A record that lasts for months | The files on the Sprite's disk are kept while it sleeps |
| A count at 9 pm local time | An automation with a time zone, which lets the Sprite sleep again afterwards |
| Pages for everyone, and private pages for the owner | Two addresses on one Sprite. One is the public site. The other is private and only does the sign-in |
| Email, files, speech, search and wording without keys in the code | Connectors for AgentMail, Box, Deepgram, Pinecone and OpenRouter |

It is one site, one program and one Sprite.

```
visitor ───────── sample house, real test ──> kept in memory for that visitor, then dropped

phone or laptop ── signed message ──┐
                                    ├──> record on disk ── 9 pm count ── letter
owner ─────────── Fly.io sign-in ───┘                                      │
                                                    owner presses Send ── AgentMail
```

Visitors never touch the owner's record. Each one gets a sample home and a test record in memory, with a stand-in where the connectors would be, so nothing a visitor does can send an email.

When the owner presses **Sign in**, Fly.io checks who they are at the private address. That address hands over a pass that works once, for one minute, and the site swaps it for a cookie. Only fingerprints of both are saved.

## What it will not do

- It does not guess. When the phone stops charging, it asks you whether the power went or someone unplugged it. Two phones that lose their charger within three minutes agree without a question. Two that only watch the Wi-Fi do not, because one router can stop both. An hour nobody can confirm is counted as light.
- AI does not decide anything. The rules are ordinary code in `owedlight/rules`, each with its source and the date it was checked. A language model may reword a letter, without seeing your name or customer number. If it changes, adds or moves one number, its version is thrown away.
- It does not send anything by itself. You approve one exact letter to one exact address. If a character changes afterwards, it is not sent. If the connection breaks while sending, it asks you to look instead of sending twice.
- It does not follow instructions in emails. Replies are saved for you to read.
- It stops if an old page is changed. Each day's page has a fingerprint of the page before it. If one does not match, no more letters are written.

## Languages

Every page, including the one on the phone, is in English, Spanish, French, Portuguese and Swahili. The phone keeps all five, so changing language needs no internet. Letters to the company stay in English.

Each language is one file in `owedlight/words`. A test fails if a sentence is missing or loses a number. Native speakers have not read the translations yet, so corrections are welcome.

## Limits

- The phone only knows whether its charger has power. Use a socket that goes off in a power cut, not one on an inverter or generator.
- The phone page has to stay open. On an iPhone or in Firefox it watches the Wi-Fi, so the router must be on a socket that goes off in a power cut and mobile data must be off. A Windows, Mac or Linux laptop works with `laptop/watch.py`.
- In Nigeria, compensation is worked out for a whole line from the company's figures. This record can back up a complaint, but it does not set the amount.

## Run it on your computer

Python 3.10 or later. Nothing to install. On Windows, run `pip install tzdata` once.

```
python -m owedlight --mine
```

Open http://localhost:8080. `--mine` opens the owner's pages without a sign-in, and no other computer can reach it.

Tests:

```
pip install pytest
python -m pytest
```

There are 189 of them. They run against stand-ins for the five services in `tests/fake_services.py`.

## Put it on Fly.io

Install [flyctl](https://fly.io/docs/flyctl/install/) and run `fly auth login`. Then, in PowerShell:

```
.\deploy\setup.ps1 -Org your-org
```

It creates the Sprite `owedlight-home`, starts the site, locks the sign-in address, sets a monthly spending limit of $2 and prints the address. Visitors use the same $2, so raise it with `-Dollars` if many people will come. `-Update` sends new code later.

Then add the connectors in the Fly.io dashboard, under Sprites and then Connectors: AgentMail, Box, Deepgram, Pinecone and OpenRouter. Allow only `owedlight-home` to use them. Owedlight finds each one by itself, and `python -m owedlight doctor` on the Sprite says which ones work. All five are optional. Without AgentMail nothing can be sent, without Box there is no second copy, without Deepgram the browser reads the count aloud, without Pinecone the search on the Letters page only finds exact words, and without OpenRouter the plain letter is used.

Pinecone gets the text of your letters and the answers, without your name and numbers, and keeps only the meaning of each one as a list of numbers. That is how a word in Swahili finds a letter in English.

The company finds a customer by number, so no letter can be sent until Settings has your name and an account or meter number.

To disconnect a phone, press **Disconnect this phone** on its page, or **Disconnect** next to its name in Settings. For a laptop, run `python laptop/watch.py --leave`. The hours it saved stay in the record.

To receive replies, make a webhook in AgentMail for `message.received` that points to `/mail` on your site, and paste its signing secret in Settings.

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
| `owedlight/static/live.js` | Watches a visitor's own charger or internet on the public page |
| `owedlight/static/phone.js` | Watches the charger or the Wi-Fi in a real house |
| `owedlight/words/` | The languages |
| `owedlight/site.py` | Puts the parts below together |
| `owedlight/showroom.py` | The sample house and the real test |
| `owedlight/door.py` | What phones and laptops talk to |
| `owedlight/home.py`, `signin.py` | The owner's pages and the sign-in |
| `laptop/watch.py` | The laptop sensor |

## Colours and letters

The colours are number 284 in Sanzo Wada's *A Dictionary of Color Combinations*: sea green, Eugenia red, apricot yellow and dusky green. The headings are set in [Unbounded](https://fonts.google.com/specimen/Unbounded) and the text in [Onest](https://fonts.google.com/specimen/Onest).

## Others who count hours

[WetinNERCSay](https://github.com/phoenix-2203/wetinnercsay) publishes what the Nigerian regulator reports for each line. Owedlight counts from inside one house.

MIT licence.
