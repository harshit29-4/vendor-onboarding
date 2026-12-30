# Vendor Onboarding

Takes a new vendor from an uploaded form and documents to a clear result: ready for approval, back to the vendor, to a reviewer, or frozen. The AI reads the documents, plain code runs the checks and decides, and a named person approves.

With Gemini 3.5 Flash-Lite, one full run on the made-up samples read all 73 documents without a mistake and gave the right result for all 19 vendors and one reply. The code tests use a pretend AI.

## Look at the sample vendors

Open `samples/files/review.html` in a browser. It lists all 19 vendors with their documents, their form and the result the app should give.

All names and numbers are made up, and every document is marked SAMPLE.

## Run the app

    pip install -r requirements.txt
    python -m uvicorn app.web:app

Then open http://127.0.0.1:8000. The start page has two entrances: "I'm a vendor" (send details, answer a message, change a bank account) and "I'm on the accounts team" (past runs, runs and decisions). Every other page says whose side it is on. There are no logins, so anyone can open both. For a quick try, pick a sample vendor and press Send: the case moves through the nine stages on screen and stops when a person has to act. The screen shows a stage only after the server has finished it, and holds it long enough to follow. On Windows you can double-click `start.bat` instead; it starts the app and opens the page. One program serves both the pages and the back end. Closing its window stops it. It needs a key in `.env` (see "Test the AI reader").

## See the rules at work

    python samples/show_rules.py

This runs the sample vendors through the rules and prints each result with its reason. It uses typed-in values, so no AI is involved yet.

## Test the AI reader

1. Put a free Gemini API key in the `.env` file, after `GEMINI_API_KEY=`. A Claude key works too, after `ANTHROPIC_API_KEY=`. If both are set, Gemini is used. The model is Gemini 3.5 Flash-Lite. To try another, add `GEMINI_MODEL=` and its name.
2. Run `pip install -r requirements.txt`.
3. Run `python samples/check_reader.py` for the four demo vendors, or add `--all` for all 19.

It compares what the AI read with the right answers. On the free Gemini tier only a few requests a minute are allowed, so it waits when it has to.

Google may use what is sent on the free tier to improve its products. Only use made-up documents.

## Is a run real or saved?

Real. The AI reads the documents again in every new run, and the run page names the model, the time and the seconds it took. The checks always run again too. There are two exceptions, and the page says so when one applies:

- **A reply to the same case:** files that did not change are not read twice.
- **The AI is not available:** a server error is tried twice more. If it still fails and the same files were read before, that earlier reading stands in. Otherwise the run stops and nothing is guessed.

## Score the assistant (evals)

    python samples/run_evals.py search     policy search only, needs no key
    python samples/run_evals.py            all five evals, about 35 AI requests

It prints a score for the policy search, blurred scans, safety, drafted messages and answers. Reading accuracy comes from `check_reader.py`.

## Send every sample through the whole app

    python samples/run_app.py

It sends all 19 vendors, and Saltpan's reply, through the app with the real AI, about 35 requests, and compares each result with the right one. It uses a temporary folder, so your dashboard is not touched.

## Make the past runs the app starts with

    python samples/make_seed.py

It really runs the samples, about 30 requests, and saves 16 cases in `seed/`. The app loads them when it starts empty and when someone presses Reset. Mahua, Saltpan and Kumar are only read in advance, so they are still new on the dashboard. The four demo vendors work even if the AI is down.

## Put it online (Render)

1. Put this folder in a GitHub repository. `.env` and `data/` are left out by `.gitignore`; check that the key is not in it.
2. On render.com choose New, then Blueprint, and pick the repository. It reads `render.yaml`.
3. Paste the Gemini key when it asks for `GEMINI_API_KEY`.

The free plan sleeps after 15 minutes without visitors, takes about a minute to wake, and then starts again with the saved runs. A free uptime checker that opens the link every 5 minutes keeps it awake, and one app fits in the 750 free hours a month. The app stops asking the AI after 300 requests a day; change this with `AI_REQUESTS_PER_DAY`.

## Send real email (optional)

Messages normally stay in a simulated outbox. To send them as real email through Gmail:

1. Turn on 2-Step Verification for the Google account, then create an app password at https://myaccount.google.com/apppasswords. Never use the normal password.
2. Put these lines in `.env`. No restart is needed.

        GMAIL_ADDRESS=the address that sends
        GMAIL_APP_PASSWORD=the 16 letters from Google
        TEST_INBOX=the address that receives (leave empty to use the same one)

Every email goes only to the test inbox, never to a vendor's address, because the sample addresses are made up. Render's free plan blocks email ports, so the live site keeps the simulated outbox.

## Guardrails against people, not only against the AI

- **Two people:** whoever asked for a vendor, accepted a finding or made the confirming call cannot approve that case. Names are typed in this demo, so this shows the rule. A login would enforce it.
- **The phone call:** the vendor reads out the last four digits of the new account and the app compares them. A plain "yes" does not release a frozen case.
- **Honest mistakes:** correcting a number to the one on the first cheque, from the email on file, is not treated as a new account.
- **Unclear scans:** a scan that disagrees with the form is read a second time in a sharper picture. If the readings differ, the vendor is asked for a clearer copy.
- **Missing values:** when a value is missing from a PDF with real text, the file is read once more. A value still counts only if the PDF's own text has it.
- **Links between cases:** a bank account, email or phone that another waiting vendor also gave, or that appears in a rejected or frozen case, goes to a reviewer.
- **Our own emails:** the finished email is checked, with the names the vendor typed already in it. A contact name with a sentence, a number or a link is refused on the form.

## What the app assumes

- **Not checked, and said so beside the approve button:** whether the GST number and PAN are active, who the bank says owns the account, and whether the papers are genuine.

- **GST numbers:** the app checks a GST number's format: its length, state code and check digit. It also compares the number with the vendor's documents and state. It does not look the number up on the GST portal. Whether the number is active is assumed, not checked. In real life some of these numbers would turn out to be cancelled or false, so a live portal lookup would be the first thing to add.

## What is in the folder

- `app/prompts.py`: Mira's name, tone and limits, and the prompt for each of her three jobs
- `policy/vendor_policy.md`: the made-up company policy she may quote
- `app/policy.py`: finds the policy sections that matter (RAG)
- `app/assistant.py`: drafts vendor messages and answers a reviewer's questions
- `app/permissions.py`: who may do what
- `app/guardrails.py`: checks on what goes into and comes out of the AI
- `app/notices.py`: the messages, with the reason, for vendors who are held or rejected
- `app/mail.py`: sends a message as a real email to the test inbox
- `app/web.py`: the web server and its API
- `app/pipeline.py`: runs the nine stages
- `app/static/`: the pages. `player.js` plays a run, `case.js` draws each stage, `simulate.js` sends a sample like a real vendor would
- `app/ai.py`: talks to Gemini, or to Claude when only its key is set
- `app/reader.py`: what to read, and the checks on what the AI returns
- `app/checks.py`: all 15 checks
- `app/review.py`: what a reviewer may answer, and the phone call that releases a freeze
- `app/decide.py`: turns the checks into one status
- `app/numbers.py`: formats of PAN, GSTIN, IFSC and account numbers
- `app/store.py`: the database, the reading cache and the log of AI requests
- `samples/vendors.py`: the details of each vendor and its expected result
- `samples/documents.py`: draws the PDFs
- `samples/generate.py`: creates everything in `samples/files`
- `tests/`: tests for the samples, the rules and the database

## Create the samples again

    pip install -r requirements.txt
    python samples/generate.py
    python -m pytest

Never put a real API key in a file that gets shared or uploaded.
