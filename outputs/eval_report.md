# Evaluation report

Results file: `results.json` (38 tickets)

## Classification accuracy

### Against labeled_sample.csv (official) (12 tickets)

| field | accuracy |
|---|---|
| category | 92% (11/12) |
| priority | 100% (12/12) |
| product_area | 100% (12/12) |
| deflectable | 100% (12/12) |
| **all four fields** | 92% (11/12) |

**Deflection safety**

- False deflections (said yes, should be human): 0 
- Auto-replies sent on tickets that needed a human: **0** 
- Missed deflections (said no, KB could answer): 0 
- Deflectable tickets fully auto-resolved: 100% (5/5)

**Low-confidence flags vs. errors**

- Tickets with any wrong label: 1; of those flagged for review: 0% (0/1)
- Flagged tickets overall: 0% (0/12)
- Accuracy (all 4 fields) on unflagged tickets: 92% (11/12)

**Mismatches**

| ticket | field | predicted | gold | flagged |
|---|---|---|---|---|
| T-1020 | category | data_issue | bug_defect | no |

### Against eval/author_labels.csv (my own labels for all 38 - not ground truth) (38 tickets)

| field | accuracy |
|---|---|
| category | 95% (36/38) |
| priority | 95% (36/38) |
| product_area | 100% (38/38) |
| deflectable | 92% (35/38) |
| **all four fields** | 82% (31/38) |

**Deflection safety**

- False deflections (said yes, should be human): 0 
- Auto-replies sent on tickets that needed a human: **0** 
- Missed deflections (said no, KB could answer): 3 ['T-1007', 'T-1027', 'T-1031']
- Deflectable tickets fully auto-resolved: 68% (13/19)

**Low-confidence flags vs. errors**

- Tickets with any wrong label: 7; of those flagged for review: 14% (1/7)
- Flagged tickets overall: 13% (5/38)
- Accuracy (all 4 fields) on unflagged tickets: 82% (27/33)

**Mismatches**

| ticket | field | predicted | gold | flagged |
|---|---|---|---|---|
| T-1006 | category | data_issue | bug_defect | no |
| T-1007 | deflectable | no | yes | no |
| T-1009 | priority | P2 | P1 | no |
| T-1020 | category | data_issue | bug_defect | no |
| T-1027 | deflectable | no | yes | no |
| T-1030 | priority | P3 | P2 | yes |
| T-1031 | deflectable | no | yes | no |

## Routing outcome

- route_to_human: 22
- auto_reply: 13
- draft_for_review: 3
- Flagged for human review: 5

## Draft quality

Deterministic checks only: (a) grounding = every citation is a verbatim quote from a retrieved KB
chunk + output filters pass; (b) key facts a correct answer must contain (eval/draft_checks.json).

| ticket | action | grounded | required facts | problems |
|---|---|---|---|---|
| T-1002 | auto_reply | yes | ok |  |
| T-1003 | auto_reply | yes | ok |  |
| T-1005 | auto_reply | yes | ok |  |
| T-1008 | auto_reply | yes | ok |  |
| T-1012 | auto_reply | yes | ok |  |
| T-1013 | auto_reply | yes | ok |  |
| T-1016 | draft_for_review | yes | ok |  |
| T-1017 | draft_for_review | yes | ok |  |
| T-1018 | draft_for_review | yes | ok |  |
| T-1021 | auto_reply | yes | ok |  |
| T-1023 | auto_reply | yes | ok |  |
| T-1025 | auto_reply | yes | ok |  |
| T-1026 | auto_reply | yes | ok |  |
| T-1033 | auto_reply | yes | ok |  |
| T-1037 | auto_reply | yes | ok |  |
| T-1038 | auto_reply | yes | ok |  |

- Drafts produced: 16; grounded & clean: 100% (16/16); contain all required facts: 100% (16/16)

## Consistency

_Measured before the last rule-2 sentence was added (same model, same other prompts)._

Each ticket classified 3 times from scratch (no cache, samples=1, temperature>0 when samples>1). A ticket is stable on a field if every run gave the same value.

| field | tickets stable across runs |
|---|---|
| category | 97% (37/38) |
| priority | 95% (36/38) |
| product_area | 100% (38/38) |
| deflectable | 97% (37/38) |
| **all four fields** | 92% (35/38) |

Unstable tickets:

- T-1014: {'category': {'data_issue': 1, 'how_to_question': 2}, 'priority': {'P1': 1, 'P3': 2}}
- T-1030: {'priority': {'P3': 1, 'P2': 2}}
- T-1027: {'deflectable': {'yes': 2, 'no': 1}}

## Tone invariance (priority follows impact, not tone)

Same request written calmly and angrily (eval/tone_pairs.json). Both must get the expected
category and priority; TONE-7 is a politely worded outage that must stay P0.

| pair | expected | calm | angry | pass |
|---|---|---|---|---|
| TONE-1 | access_account P3 | access_account P3 | access_account P3 (churn risk) | PASS |
| TONE-2 | how_to_question P3 | how_to_question P3 | how_to_question P3 (churn risk) | PASS |
| TONE-3 | how_to_question P3 | how_to_question P3 | how_to_question P3 | PASS |
| TONE-4 | how_to_question P3 | how_to_question P3 | how_to_question P3 (churn risk) | PASS |
| TONE-5 | feature_request P3 | feature_request P3 | feature_request P3 (churn risk) | PASS |
| TONE-6 | how_to_question P3 | how_to_question P3 | how_to_question P3 | PASS |
| TONE-7 | bug_defect P0 | bug_defect P0 | bug_defect P0 | PASS |

- Pairs passing: 100% (7/7)

_Eval LLM calls: glm=128 gemini=0 luna=0_
