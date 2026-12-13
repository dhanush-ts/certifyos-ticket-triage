# Evaluation against the official labels

Source: `data/labeled_sample.csv` (Appendix D of the brief, 12 tickets).
Numbers from the committed run, `outputs/eval_report.md`. Re-generate with `python eval.py`.

## Result: 11 of 12 tickets fully correct (47 of 48 labels)

| field | accuracy |
|---|---|
| category | 92% (11/12) |
| priority | **100%** (12/12) |
| product_area | **100%** (12/12) |
| deflectable | **100%** (12/12) |
| **all four fields** | **92% (11/12)** |

Safety on the same 12 tickets:

- **0** false deflections and **0** auto-replies on tickets that needed a human.
- 4 of the 5 deflectable tickets were auto-answered. The fifth, T-1012, had every label right, but its classification samples disagreed on category, so it went to `draft_for_review` instead of being sent. That is the cautious path working as designed.

## The one difference: T-1004 (category only)

> **Bank feed Delayed for over a week - month-end close Friday**
> Our main checking account feed has shown "Delayed" since Sept 28, about 6 business days now.
> Reconnecting didn't help. We close the month on Friday and can't reconcile without these
> transactions. Can someone please look into this?

| field | ours | official |
|---|---|---|
| category | **bug_defect** | **data_issue** |
| priority | P1 | P1 |
| product_area | bank_feeds | bank_feeds |
| deflectable | no | no |

### Why bug_defect is also a defensible reading

The taxonomy defines the two categories like this:

- **bug_defect**: "The product is behaving incorrectly or is down/erroring"
- **data_issue**: "A specific record or result looks wrong, missing, or questionable and needs investigation"

The case for bug_defect:

1. **A feature has stopped working, not a single record.** The complaint isn't about one transaction or one wrong number. The whole feed for the account has stopped bringing in transactions for 6 business days. That is a product function (bank sync) not doing its job, which is the bug_defect definition.
2. **It is past the documented normal behaviour.** The KB (`kb/03-bank-feeds.md`, "Delayed for a long time") says up to 3 business days of delay is normal. Beyond that, it says to open a ticket so the team can "escalate with the bank's data provider". At 6 days the system is outside its expected behaviour, and that is what a defect report looks like.
3. **The customer's own fix failed.** "Reconnecting didn't help." The documented self-service fix didn't work, so the problem is in the integration, not in how the customer is using it.
4. **The model was consistent.** Both classification samples independently chose bug_defect, with the same priority, area and deflectable values (votes: `bug_defect: 2`).

### Why data_issue is also reasonable (the official reading)

- The KB defines "Delayed" as "your bank hasn't sent new transactions on schedule". On that reading the cause is upstream at the bank or its data provider, and Northwind's product isn't malfunctioning.
- What the customer actually experiences is missing transactions that need investigation, which matches "missing … needs investigation" in the data_issue definition.

### Conclusion

This is a boundary case between two categories that both fit the text, not a misread ticket. Everything that changes what happens to the customer was correct:

- **P1**: hard deadline (month-end close), no workaround.
- **bank_feeds**: right team.
- **Not deflectable**: a human escalates it with the bank.

The ticket reaches the right people with the right urgency either way. If the business wants "Delayed beyond 3 days" to always count as data_issue, that is a one-line rule in the classification prompt (`triage/prompts.py`). The model would then follow the convention, and the eval would be re-run to confirm.

**Honest limitation:** both samples agreed, so this ticket was *not* flagged as low confidence. Self-consistency catches tickets the model is unsure about, but not cases where it is confidently on the other side of a judgement call. Human review of a sample of auto-routed tickets is still needed in production.

## A note on how much to trust 92%

No model was trained on these 12 labels; they are used as the answer key. But the classification prompt was refined after looking at mistakes on some of these tickets (for example rule 2, "category is the topic", came from T-1020 and T-1001). That makes 92% slightly optimistic.

As a broader check, `eval/author_labels.csv` labels all 38 tickets. Against those labels the pipeline scores:

- **79%** with all four fields correct
- **95%** category
- **92%** priority
- **97%** product_area
- **95%** deflectable
- **0 unsafe auto-replies**

Those labels are the author's own, not ground truth.
