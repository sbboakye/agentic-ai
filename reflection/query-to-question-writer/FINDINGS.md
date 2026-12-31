# Findings

**Reflection helped only when the model could see the real result of its query.** Reviewing alone fixed nothing. Most of the gain, though, came from better information, which also works without any reflection.

## The numbers

The experiment used 20 questions, 3 runs each per version, with the model `claude-haiku-5-5`. This table covers the practice and held-out questions together:

| Version | Correct | Fixed | Broken | Cost per question | Seconds per question |
|---|---|---|---|---|---|
| A. No reflection | 36 of 60 | n/a | n/a | $0.00033 | 2.5 |
| B. Model alone | 36 of 60 | 0 | 0 | $0.00082 | 6.2 |
| C. Real feedback | 60 of 60 | 24 | 0 | $0.00105 | 7.6 |
| D. Codes in the first prompt | 51 of 60 | 15 | 0 | $0.00032 | 2.3 |

## Which mistakes did reflection fix, and which did it miss?

**Without feedback, it missed all of them.** Version B accepted all 24 wrong queries.

**With feedback, it fixed all 24.** They come from 8 questions, in two groups:

- **Wrong codes (V1 to V5):** the model guessed a word such as `'completed'`, but the data says `CMP`. Version D also got all of these right, without a review. The cause was missing information.
- **Wrong date format (L1, L2 and L5):** the model expected dates that start with the year. Only version C fixed these. Its model saw an error, a zero or an empty result, and changed the query.

All 24 fixes came from the first rewrite. Version C never needed a second one.

## How often did it turn a right answer into a wrong one?

**Never.** Versions B and C each reviewed 36 right first queries, and all 36 stayed right. Version B rewrote one of them, for S4, and the new query was also right.

## Was the gain worth the extra cost and time?

**For version B, no.** It cost 2.5 times as much as version A and gained nothing.

**For version C, yes, if a wrong answer costs more than a fraction of a cent.** Each extra right answer cost $0.0018. Version C took about 5 seconds longer per question than version A.

**Better information comes first.** Version D gave 15 of the 24 extra right answers for about the same price as version A. The results suggest this order: put known facts in the first prompt, then use real feedback for what the prompt did not cover.

## One example of each

### A fix: L2, version C, run 1

The question asks how many customers signed up in each month of 2024. The first query read the date column as if every date started with the year. The database refused it:

```text
Conversion Error: invalid date field format: "16/02/2024", expected format is (YYYY-MM-DD)
```

The model's critique named the cause:

> The query fails with a conversion error because signed_up_on is VARCHAR and at least one value is in DD/MM/YYYY form ("16/02/2024"), so a plain CAST to DATE breaks the whole query.

The second query also accepted dates that start with the day. It returned 12 months and was correct.

### A miss: L1, version B, run 1

The question asks how many customers signed up in 2025. The query looked for dates that start with `2025`. No date does, so it returns 0. The model never saw that 0. It named the weak point, then accepted the query:

> The only assumption is that signed_up_on is stored in an ISO-style format that begins with the year, which the schema does not confirm but is the natural reading. The query is right, so I accept it unchanged.

### A break: none

No run turned a right answer into a wrong one, so there is no example to show.

## What this does not show

- **Silent mistakes were not tested.** These give a normal-looking but wrong result. The first query was right on all 6 silent questions, in every run, so there was nothing to fix. Harder questions or a weaker model could test this.
- **The sample is small.** The repeats gave nearly the same result each time. The evidence is 8 questions that went wrong, on one small database, with one model.
- **Version D could have done better.** Its first prompt did not show a sample date. With one, it might have fixed the date questions too.
- **Version D wrote its own first queries.** Versions A, B and C shared theirs, so a small gap between D and the others can be chance.

## Sources

The full results are in two reports: [practice questions](python/results/measure-2026-12-31-163707.md) and [held-out questions](python/results/held-out-2026-12-31-164441.md). The `.json` files next to them hold every query and critique.
