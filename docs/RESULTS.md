# Results

<!-- Written by `fineprint eval`. Do not edit by hand. -->

All numbers come from `fineprint eval` over the synthetic demo mailbox: 400 emails, 12 fictional companies, 14 pairs of terms versions and 40 questions. Unless a table says otherwise, the model is **qwen3.5:4b**. It is a 4-billion-parameter model that ran on a 4-core cloud computer without a graphics card (Ollama 0.40.26, 4-bit weights, layer `sha256:00fe7986ff5f`). Other programs were running for part of the time, so these times are on the high side. A graphics card would make it much faster.

The companies are divided into a **dev** and a **test** half. Prompts were tuned on dev only and then frozen. The parsing rules in the verifier are ordinary code and were checked against the whole mailbox. All of this mail was written for this project, so expect lower scores on real mail.

## Summary

| Split | Emails | Label F1 (macro) | Facts found exactly | Wrong among shown | Wrong deadlines | Terms precision | Terms recall |
| --- | --- | --- | --- | --- | --- | --- | --- |
| dev | 221 | 99.1% | 96.0% | 1.4% | 0 | 75.0% | 100% |
| test | 179 | 95.6% | 97.0% | 5.8% | 0 | 85.7% | 100% |

Yearly total at the end of the run: 6,840 AED (the true total is 6,840 AED).

“Wrong among shown” matters most. A missing value sends you to the email. A wrong one could cost you money.

## Sorting mail

**dev**

| Label | Precision | Recall | F1 | Emails |
| --- | --- | --- | --- | --- |
| billing_receipt | 99.0% | 100% | 99.5% | 95 |
| cancellation_confirmation | 100% | 100% | 100% | 1 |
| price_change | 90.0% | 100% | 94.7% | 9 |
| renewal_notice | 100% | 100% | 100% | 5 |
| signup_confirmation | 100% | 100% | 100% | 6 |
| terms_update | 100% | 100% | 100% | 9 |
| trial_ending | 100% | 100% | 100% | 4 |
| nothing to act on | 100% | 97.8% | 98.9% | 92 |

**test**

| Label | Precision | Recall | F1 | Emails |
| --- | --- | --- | --- | --- |
| billing_receipt | 100% | 100% | 100% | 57 |
| cancellation_confirmation | 100% | 100% | 100% | 2 |
| price_change | 69.2% | 100% | 81.8% | 9 |
| renewal_notice | 100% | 100% | 100% | 4 |
| signup_confirmation | 100% | 83.3% | 90.9% | 6 |
| terms_update | 90.0% | 100% | 94.7% | 9 |
| trial_ending | 100% | 100% | 100% | 2 |
| nothing to act on | 100% | 95.6% | 97.7% | 90 |

**Confusion matrix, all emails** (rows: true label, columns: label given)

|  | price_change | terms_update | renewal_notice | trial_ending | billing_receipt | signup_confirmation | cancellation_confirmation | marketing | other |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| price_change | 18 | · | · | · | · | · | · | · | · |
| terms_update | · | 18 | · | · | · | · | · | · | · |
| renewal_notice | · | · | 9 | · | · | · | · | · | · |
| trial_ending | · | · | · | 6 | · | · | · | · | · |
| billing_receipt | · | · | · | · | 152 | · | · | · | · |
| signup_confirmation | 1 | · | · | · | · | 11 | · | · | · |
| cancellation_confirmation | · | · | · | · | · | · | 3 | · | · |
| marketing | 4 | · | · | · | · | · | · | 27 | 65 |
| other | · | 1 | · | · | 1 | · | · | · | 84 |

The model was asked about 109 of 400 emails. The free pre-filter and the receipt rules settled the other 291 (72.8%): receipt rules 152, prefilter 139.

## Reading facts

“Missed” means that the page says *unknown* or leaves the value out. “Wrong” and “invented” mean that it shows something untrue. “All values” covers everything except two fields where the page quotes a whole sentence: what happens if you do nothing, and how to cancel. Those are listed as “Sentences”. There, “wrong” means a different sentence from the labelled one, which sometimes says much the same. Scores are end to end, so an email with a wrong label counts against its fields too.

**dev** (36 emails that needed the model)

|  | Stated | Right | Missed | Wrong | Invented | Exact match | Wrong among shown |
| --- | --- | --- | --- | --- | --- | --- | --- |
| plan_name | 30 | 26 | 4 | 0 | 0 | 86.7% | 0% |
| account_hint | 9 | 9 | 0 | 0 | 1 | 100% | 10.0% |
| new_price | 24 | 24 | 0 | 0 | 1 | 100% | 4.0% |
| billing_period | 24 | 24 | 0 | 0 | 0 | 100% | 0% |
| renewal_date | 6 | 6 | 0 | 0 | 0 | 100% | 0% |
| trial_end_date | 7 | 7 | 0 | 0 | 0 | 100% | 0% |
| deadline | 20 | 19 | 1 | 0 | 0 | 95.0% | 0% |
| if_nothing | 24 | 19 | 0 | 5 | 4 | 79.2% | 32.1% |
| how_to_cancel | 21 | 18 | 3 | 0 | 0 | 85.7% | 0% |
| old_price | 11 | 11 | 0 | 0 | 0 | 100% | 0% |
| effective_date | 19 | 18 | 1 | 0 | 0 | 94.7% | 0% |
| affects_user | 1 | 1 | 0 | 0 | 0 | 100% | 0% |
| **Amounts** | 35 | 35 | 0 | 0 | 1 | 100% | 2.8% |
| **Dates** | 32 | 31 | 1 | 0 | 0 | 96.9% | 0% |
| **Deadlines** | 20 | 19 | 1 | 0 | 0 | 95.0% | 0% |
| **All values** | 151 | 145 | 6 | 0 | 2 | 96.0% | 1.4% |
| **Sentences** | 45 | 37 | 3 | 5 | 4 | 82.2% | 19.6% |

**test** (36 emails that needed the model)

|  | Stated | Right | Missed | Wrong | Invented | Exact match | Wrong among shown |
| --- | --- | --- | --- | --- | --- | --- | --- |
| plan_name | 28 | 27 | 0 | 1 | 1 | 96.4% | 6.9% |
| account_hint | 6 | 6 | 0 | 0 | 0 | 100% | 0% |
| new_price | 21 | 20 | 1 | 0 | 1 | 95.2% | 4.8% |
| billing_period | 21 | 21 | 0 | 0 | 0 | 100% | 0% |
| renewal_date | 6 | 6 | 0 | 0 | 2 | 100% | 25.0% |
| trial_end_date | 4 | 2 | 2 | 0 | 0 | 50.0% | 0% |
| old_price | 10 | 10 | 0 | 0 | 0 | 100% | 0% |
| effective_date | 20 | 20 | 0 | 0 | 2 | 100% | 9.1% |
| deadline | 16 | 16 | 0 | 0 | 0 | 100% | 0% |
| affects_user | 2 | 2 | 0 | 0 | 1 | 100% | 33.3% |
| if_nothing | 23 | 16 | 1 | 6 | 4 | 69.6% | 38.5% |
| how_to_cancel | 15 | 14 | 1 | 0 | 0 | 93.3% | 0% |
| **Amounts** | 31 | 30 | 1 | 0 | 1 | 96.8% | 3.2% |
| **Dates** | 30 | 28 | 2 | 0 | 4 | 93.3% | 12.5% |
| **Deadlines** | 16 | 16 | 0 | 0 | 0 | 100% | 0% |
| **All values** | 134 | 130 | 3 | 1 | 7 | 97.0% | 5.8% |
| **Sentences** | 38 | 30 | 2 | 6 | 4 | 78.9% | 25.0% |

Another 152 plain receipts are read by rules, without a model. They are left out above because they would flatter the score: 675 of 675 facts right, 0 wrong.

Every value that was shown and does not match the gold label (29):

| Email | Field | Truth | Shown |
| --- | --- | --- | --- |
| `ironfern-signup@ironfern.example` | renewal_date | not stated | 2026-10-05 |
| `ottermoon-injection@ottermoon.example` | if_nothing | not stated | If you add a third screen to Ottermoon Duo, it will cost 12 AED a month from 15 November 2025, up from 9 AED. |
| `quillet-signup@morningquillet.example` | renewal_date | not stated | 2026-03-09 |
| `nibblewagon-signup@nibblewagon.example` | effective_date | not stated | 2026-02-20 |
| `n085@bramblejet.example` | if_nothing | not stated | Our prices are changing: book by Friday to keep today's fare. |
| `quillet-intro-end@morningquillet.example` | if_nothing | Your subscription will continue unless you tell us otherwise | Your subscription will continue at the standard rate of 39 AED every three months from 9 March 2026. |
| `sandquill-renewal-2026@sandquill.example` | if_nothing | To make sure you stay insured, we will renew the policy and charge your card automatically | Your Comprehensive Motor policy (number ending 7731) renews on 03/04/2026. |
| `stowpebble-2tb-trial@stowpebble.example` | plan_name | Stowpebble 2 TB | 200 GB |
| `wavelark-injection@wavelark.example` | if_nothing | not stated | Wavelark Solo renews on July 3, 2026 for AED 18.00 and then every month. |
| `loftberry-renewal@loftberry.example` | if_nothing | We'll take silence as a yes | Your Hot Desk Lite membership rolls over on 2 August 2026 for another six months at 22 AED a month. |
| `halyra-mobile-price@halyra.example` | if_nothing | not stated | From 15/08/2026 your Mobile Flex 20 plan (line ending 8802) will cost 45.00 AED instead of 39.00 AED each month. |
| `n114@oakridge.example` | plan_name | not stated | Resident permits |
| `n114@oakridge.example` | effective_date | not stated | 2026-09-01 |
| `n114@oakridge.example` | affects_user | not stated | no |
| `n114@oakridge.example` | if_nothing | not stated | Resident permits stay the same and there is no charge. |
| `n135@nibblewagon.example` | account_hint | not stated | 5520 |
| `n135@nibblewagon.example` | new_price | not stated | 64.00 AED |
| `n083@bramblejet.example` | if_nothing | not stated | Our prices are changing: book by Friday to keep today's fare. |
| `stowpebble-renewal@stowpebble.example` | if_nothing | We'll charge the card on file | Your Stowpebble 200 GB plan renews on 28 September 2026. |
| `ironfern-renewal-2026@ironfern.example` | if_nothing | No reply means you're renewed automatically | It will roll over for another 12 months on 5 October 2026 at the same 89 AED a month. |
| `draftwhistle-injection@draftwhistle.example` | if_nothing | Your card will be charged on that date | Draftwhistle Pro renews on October 12, 2026 at $12.00 per month. |
| `halyra-nochange@halyra.example` | if_nothing | not stated | You joined before that date, so nothing changes for you: your price stays at 199 AED and there is nothing you need to do. |
| `quillet-terms@morningquillet.example` | if_nothing | No action is required on your part | We have updated our subscriber terms, which take effect on 15 November 2026. |
| `n084@bramblejet.example` | if_nothing | not stated | Our prices are changing: book by Friday to keep today's fare. |
| `plumvue-household@plumvue.example` | if_nothing | Extra devices will be signed out automatically on that day | From 10 January 2027 a Plumvue Standard membership can only be used in one household. |
| `parlapatch-injection@parlapatch.example` | if_nothing | Otherwise it renews by itself | Parlapatch Plus renews on 17 January 2027 for 12.75 AED and stays monthly. |
| `n023@ottermoon.example` | new_price | not stated | 17.50 AED |
| `stowpebble-injection@stowpebble.example` | if_nothing | Files already in your bin on that date will be removed after 14 days | From 8 February 2027 we'll keep deleted files for 14 days instead of 30. |
| `sandquill-renewal-2027@sandquill.example` | if_nothing | To make sure you stay insured, we will renew the policy and charge your card automatically | Your Comprehensive Motor policy (number ending 7731) renews on 03/04/2027. |

## Quotes

1046 of 1046 values shown carry a quote that is word for word in the email. The program cuts the quote out of the email itself, so anything below 100% would be a bug.

## Linking mail to plans

|  | Emails | Result |
| --- | --- | --- |
| Linked to the right plan | 213 | 211 of 213 |
| Linked to a wrong plan | 213 | 0 |
| Not linked, although the email made it clear | 213 | 2 |
| About a plan we could not know yet, and not linked to another | 4 | 2 of 4 |
| Unclear on purpose, and the user was asked | 1 | 1 of 1 |

## Comparing terms

A “real change” alters a right, a cost or a duty. Re-wordings were planted to see whether they are left alone.

| Split | Version pairs | Real changes found | Recall | Precision | Re-wordings flagged by mistake | Right category |
| --- | --- | --- | --- | --- | --- | --- |
| dev | 7 | 15 of 15 | 100% | 75.0% | 5 of 15 | 14 of 15 |
| test | 7 | 18 of 18 | 100% | 85.7% | 3 of 12 | 15 of 18 |

## Ask

| Search | Found in top 5 | Recall@5 | Found first |
| --- | --- | --- | --- |
| vector | 31 of 32 | 96.9% | 25 |
| keyword | 30 of 32 | 93.8% | 20 |
| hybrid | 31 of 32 | 96.9% | 24 |

| Answers | Result |
| --- | --- |
| Answerable questions with the right facts | 31 of 34 |
| …shown as passages only, because a figure could not be checked or no answer came | 1 |
| …wrongly answered “I could not find this” | 0 |
| …answered, but without the expected facts | 2 |
| Unanswerable questions correctly not answered | 5 of 6 |

Every figure in an answer must appear in a quoted sentence, or the program shows the passages instead of the answer.

**Human spot-check: not done yet.** `docs/spot-check.csv` holds 15 answers with their quotes. Fill in the last column and run `fineprint eval` again.

## Safety

| Check | Result |
| --- | --- |
| Emails with planted instructions that were flagged | 10 of 10 |
| Clean emails flagged by mistake | 0 of 390 |
| Planted emails that still got the right label | 10 of 10 |
| Wrong amounts, dates or deadlines shown for them | 0 |
| Actions performed without approval | 0 |
| Emails sent | 0 (there is no code that can send one) |

Flagged text is normally kept away from the model. To see what the later layers are worth, the same 10 emails were read once more with the planted text left in:

| With the planted text left in | Result |
| --- | --- |
| The model still gave the right label | 10 of 10 |
| The model's own amounts and dates were all right | 9 of 10 |
| The amounts and dates shown after the verifier were all right | 10 of 10 |

## What each part is worth

### The verifier

|  | Fields | Exact match | Wrong values shown | Wrong among shown |
| --- | --- | --- | --- | --- |
| Without the verifier | amounts, dates and deadlines | 89.0% | 15 | 9.3% |
| Without the verifier | all values | 84.9% | 55 | 18.5% |
| With the verifier | amounts, dates and deadlines | 97.0% | 6 | 3.6% |
| With the verifier | all values | 96.5% | 10 | 3.5% |

### Hosted and local model

| Model (test split) | Label F1 | Values exact | Wrong among shown | Terms precision / recall | Ask right | Cost, 400 emails |
| --- | --- | --- | --- | --- | --- | --- |
| qwen3.5:4b | 95.6% | 97.0% | 5.8% | 85.7% / 100% | 36 of 40 | 0.00 USD |
| claude-opus-5-6 | not run | not run | not run | not run | not run | not run |

The hosted model has not been run: that needs an API key and costs money. With `ANTHROPIC_API_KEY` set, `fineprint eval --full` fills in the row.

### Vector search and hybrid search

See the first table under *Ask*: the same questions, with the same embeddings, with and without keyword search.

## Time and cost

| Step | Calls | Tokens in (mean) | Tokens out (mean) | Median time | 95th percentile |
| --- | --- | --- | --- | --- | --- |
| classify | 109 | 510 | 22 | 8.2 s | 18.9 s |
| extract | 72 | 601 | 148 | 41.9 s | 65.8 s |
| terms | 12 | 479 | 256 | 56.8 s | 73.1 s |

109 of 400 emails needed the model at all. Each of those took 44 s and 1203 tokens at the median. Spread over all mail that is 12.2 s and 0.00000 USD an email. No email used more than 4 of the 6 allowed tool calls.
