# Merchant Settlement and Dispute Agent

An AI agent for a payments company, built for the Paytm Build for India AI Hackathon. It does two jobs for small shops:

1. **Payout check.** A shop sells ₹20,000 but only ₹17,000 reaches the bank. The agent adds up the day's records, explains every rupee of the gap in plain words, and raises a support ticket if something is actually wrong.
2. **Dispute agent.** When a customer disputes a payment, the shop has a deadline to send proof. The agent collects the proof and replies on its own, but only if 7 safety checks all pass. Anything unclear goes to a person, earliest deadline first.

The two jobs are one pipeline: when a payout check finds a chargeback, it hands it to the dispute agent.

**All data is made up. Paytm systems and support tickets are simulated. Fee rates are demo values, not Paytm pricing.**

## Screenshots

![A payout case: ₹457.00 is missing from the bank payment, with the money bridge](docs/screenshots/01-payout-case.png)

*A payout case: one sentence, one number, and a money bridge from sales to what reached the bank, with the gap in red.*

![A dispute the agent answered on its own, with 7 green dots](docs/screenshots/02-dispute-agent-replied.png)

*A dispute the agent replied to on its own: all 7 safety checks passed.*

![A dispute blocked because the customer text tried to give the agent orders](docs/screenshots/03-dispute-blocked.png)

*A dispute handed to a person: the customer's text tried to give the agent orders, so one check failed.*

![The Trust page with three headline numbers and the known gaps](docs/screenshots/04-trust-page.png)

*The Trust page: three headline numbers, then the known gaps and the full results and audit log.*

## The app

One inbox of cases. A case is a payout day with a problem, or a customer dispute.

- **Cases inbox.** The list on the left has three groups. **Needs you** (red) shows the top 5, with a button to show all; **Done by agent** (green) holds what the agent already handled; **All fine** (grey) holds clean payout days.
- **Every case has three layers.** A verdict (one sentence, one number, one button), one picture (a money bridge for a payout, 7 dots for a dispute), and a Details drawer with the proof, the full explanation, this case's audit steps and the Measured / Assumption / Needs testing labels.
- **Guided demo.** A slim strip at the top steps through three cases: the Lakshmi Stores payout, a clean dispute, and a blocked injection attempt.
- **Trust page.** Three headline numbers, the known gaps, and the full results and audit log.

## The 7 safety checks

The agent replies on its own only if every one of these passes. An AI model can only say no to a reply, never force one through.

1. The evidence checklist is complete.
2. The amount is under the limit (₹5,000 in this demo).
3. There is enough time before the deadline for a person to step in (48 hours in this demo).
4. The records agree with each other and with the dispute.
5. Every claim in the reply cites a record that exists.
6. The customer's own text contains nothing that tries to instruct the agent.
7. The AI model raises no objection.

The ₹5,000 limit and the 48-hour buffer are demo choices, not Paytm rules.

## Results

Every number below was measured by running the code on the made-up data, with the offline stand-in (no AI model) on 15 Dec 2026. The app shows the same figures with their labels.

**Payout check:** 84 shop-days, 18 with a planted error.
- 18 of 18 errors caught.
- 0 false alarms on the 66 clean days.
- The amount owed was worked out correctly on all 18.
- 13 chargebacks were handed to the dispute agent: 3 replied to, 10 sent to a person.

**Dispute agent:** 57 disputes.
- 20 replied to by the agent, 37 handed to a person.
- 0 of the 20 replies were wrong.

**Trick cases:** 32 cases built to find gaps in my own rules. 6 are gap types and 2 are controls, 4 cases each.
- **First run (21 Nov 2026): all 24 gap cases got past the agent.** It replied when a person should have, for example when the delivery proof was for a different address or part of the money was already refunded.
- **After changing the rules (15 Dec 2026): 0 of the 24 get past.** All 8 control cases are still caught.
- **0 getting through is not independent evidence.** The same person (me) wrote the trick cases and the fixes, and the rules were changed to close exactly these gaps. I added new variants and legitimate look-alike cases to the tests alongside the fixes, but I wrote those too.
- **The filter for instructions hidden in customer text is still easy to get past.** It matches patterns. After finishing it I tried 6 new wordings, including one with a look-alike letter, and all 6 got through. It is a warning signal, not a control.

The zeros above only cover the situations the rules were written for. Gaps nobody has thought of are not measured. The offline stand-in follows the rules, so these results describe the rules, not an AI model.

**One more measured result:** the check that every number in an explanation comes from the records rejected 5 of 16 honest sentences I wrote (for example "GST at 18%" or a rounded amount). It is strict by design, and it means a real AI model's text would be rejected more often than it should be.

## What is not tested yet

Nothing on this list has a number, because none can be honestly claimed yet. The Trust page lists each one with how to test it.

- How a real AI model (Gemini) behaves on the same cases, including the 24 gap cases.
- Whether "complete evidence" actually predicts a won dispute.
- How many escalations a real support team clears per day.
- Why shop owners would say an explanation did not make sense. There are no real users yet.
- Hindi and Tamil explanation quality. The app offers English only.
- Cost per case when a real model is used.
- How the app performs when hosted.
- How realistic the made-up scenario mix is.

## Known limitations

- **No login.** This is a demo only. Anyone who can open the app can use it.
- **Money is stored as floating-point numbers.** That is acceptable for this demo. A production system would use whole paise or `Decimal`.
- **The instruction filter can still be bypassed.** It matches patterns, and new wording gets past it.
- **No real AI model has been evaluated yet.** Nothing here has been measured with Gemini or Groq.

## Run it on your computer (Windows Command Prompt)

```
python -m venv venv
venv\Scripts\activate.bat
pip install -r requirements.txt
streamlit run app.py
```

No API key is needed. With none set, the app runs entirely offline. It opens on a saved measurement that is only used while it is still true. If the rules, data or thresholds change, the app measures again from scratch.

To run the tests: `python -m pytest tests -q` (177 tests).

If you change the rules or thresholds, rebuild the saved measurement with `python snapshot.py`. A test fails until you do.

## How it is built

- **Payout pipeline:** reconcile the day, hand any chargeback to the dispute agent, look for errors, write the explanation, check every number in it, draft tickets.
- **Dispute pipeline:** read the notice, collect the records, assess the case, draft a reply, verify it, run the 7 checks, then reply or hand to a person.
- **AI model layer:** Gemini first, then Groq, then an offline stand-in, all on free tiers. Answers are cached.
- **Every figure in the app** is labelled **Measured** (with the mode and date that produced it), **Assumption** (with its source) or **Needs testing** (no number shown).
- **Stack:** Python 3.11, Streamlit, LangGraph, SQLite, pandas, pytest.

## Folders

- `app.py` and `screens/`: the app.
- `disputes/` and `payouts/`: the two pipelines and their metrics.
- `product/`: the assumptions, the not-tested list and the guardrail measures.
- `snapshot/` and `snapshot.py`: the saved measurement and the check that it is still true.
- `tests/`: the test suite.
