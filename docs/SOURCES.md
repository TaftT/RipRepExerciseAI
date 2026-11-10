# Source summaries and design implications

Retrieved 2026-11-10. Each summary says what the source states and what we build from it. Anything not stated in the source is marked as our decision.

## 1. RepDB free tier (exercise data)
- **What it is:** 701 exercises (commit `66c4298`), JSON. License: attribution required, no redistribution of the dataset or derived datasets, no generative-AI use of images.
- **Useful fields:** `body_part` (9 values), `equipment` (absent = bodyweight, 216 exercises), `primary_muscles`, `secondary_muscles`, `difficulty`, `goals`, `category`, `force_type`, `met` (1.3-11.8), `tags`.
- **Gaps found in the data:** no reps, sets, rest, or durations. 27 exercises have no `tags`, and 40 have no `secondary_muscles`. Only 19 exercises are in the cardio category. Injury information exists only as positive tags (`shoulder_safe`, `knee_safe`, `lower_back_safe`, `no_axial_load`).

**Design implications**
| Finding | Design decision |
|---|---|
| Injury info is positive tags only, many safe exercises are untagged, and a safe tag means shoulder-friendly rather than shoulder-free | Two injury levels per area. **Go easy:** allowed if the exercise has the area's safe tag **or** lists no muscle in that area as primary or secondary (shoulder: 546 of 701). **Avoid:** allowed only if it lists no muscle in that area (shoulder: 430). Known weakness: a missing muscle field counts as "no muscle listed" |
| No reps or durations in the data | Prescriptions come from the guideline table (below) and the `estimate_duration` tool |
| `force_type == "static"` (166 exercises) marks holds | Static exercises are prescribed in seconds (e.g. plank), others in repetitions |
| `met` on every exercise | Calories are computed by code: MET × weight in kg × hours |
| Few cardio exercises | "Burn calories" requests rank by MET across categories; report the thin cardio set as a limitation |
| Attribution and no redistribution | README attribution link; data and Chroma DB stay out of Git; no raw-dataset endpoint if exposed through an API |

## 2. CDC: "What Counts as Physical Activity for Adults" (page dated Dec 6, 2023)
- **States:** adults should do muscle-strengthening at least 2 days a week. "Try to do 8-12 repetitions per activity, which counts as one set." Start with one set; for more benefit, do two or three.

**Design implications**
- Default prescription is 8-12 repetitions per set, 1 set for the easiest level and 2-3 sets for harder levels.
- Weekly planning (after the PoC) includes at least 2 strengthening days.

## 3. HHS: *Physical Activity Guidelines for Americans*, 2nd edition (Executive Summary)
- **Adults:** 150-300 minutes a week of moderate aerobic activity (or 75-150 vigorous), plus muscle strengthening of all major muscle groups on 2 or more days.
- **Ages 6-17:** 60 minutes or more daily; muscle strengthening on at least 3 days a week.
- **Older adults:** the adult guidelines plus multicomponent activity that includes balance training.
- **Not stated:** repetition or set guidance (it's in the CDC page, not here).

**Design implications**
- **Age scope: adults 18-64.** Younger and older users get a polite decline and a pointer to a professional, because the guidelines differ and we don't implement them.
- Planned: a weekly summary that checks whether the user's logged workouts cover all major muscle groups on 2 or more days.
- Planned: a weekly aerobic-minutes target (150-300) as a gentle reminder, never a promise of results.

## 4. ACSM 2026 resistance-training position stand (secondary source: Newswise)
- **Reported by the summary:** strength: heavier loads (about 80% of 1RM), 2-3 sets per exercise; hypertrophy: about 10 sets per muscle group per week; power: moderate loads (30-70% of 1RM), moved quickly.
- **Status:** **unverified.** We have only a news summary. Read the paper before putting any number in code or a report. Copyrighted, so paraphrase and cite only.

**Design implications (planned, after verification)**
- Goal-specific programs: a strength program (fewer reps, heavier loads), a hypertrophy program (weekly volume per muscle group), and a power program.
- The agent doesn't track the weights a user lifts, so a "heavier load" is not directly available; see the progression levers below.

## 5. Progression levers (our design decisions)
When a user needs "harder", or a heavier load isn't available (bodyweight, no heavier dumbbell), the agent increases difficulty in this order. "Easier" reverses it.
1. Heavier load (when equipment allows).
2. Slower tempo (more time under tension). The duration estimator must use a longer seconds-per-repetition value.
3. More repetitions.
4. More sets.
5. Longer holds for static exercises (e.g. plank 30 s → 45 s).

**Starting prescription from the user's ability (planned for Assignment 2):**
- With no information, use the CDC default of 8-12 repetitions.
- If the user reports a maximum below 8 (e.g. "I managed 4 push-ups"), prescribe a little above it (for example 5-6) instead of 8-12, then move toward 8-12 as the user gives feedback such as "6 push-ups was too easy." The "+1 to +2" step is our starting guess and will be tuned from feedback.
- Never prescribe more than the bounds we set for reps, sets and hold time [bounds TBD].
