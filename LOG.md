# LOG

## Assignment checklist
- [ ] A1 proof of concept (`assignment11-report.pdf`), due Nov 9, no-penalty late deadline Nov 16
- [ ] A2 iteration (`assignment12-report.pdf`), Nov 16
- [ ] A3 feature complete (`assignment13-report.pdf`), Nov 30
- [ ] A4 final report (`assignment14-final-report.pdf`), Dec 7
- [ ] A5 slides (`assignment15-slides.pdf`), Dec 7

---

## Step 0: Project setup
**What we did:** Reviewed the assignments, aligned the requirements with the professor's five staged assignments, chose the data source and stack, and created the setup files.

**How it works:** CLAUDE.md records the working rules, constraints, and decisions. `.gitignore` keeps `.env`, the RepDB data, and the vector DB out of Git. `pyproject.toml` pins the stack, modeled on the pokedex example.

**How it was tested:** `uv --version` (0.12.6) and `python --version` (3.12.10) confirmed the tools. `uv sync` checked 105 packages without errors. `git ls-files` showed `.env` is not tracked.

**AI vs. my contribution:**
- AI: compared the pokedex example, flagged where the professor's assignments differ from the original requirements, researched RepDB, drafted the files.
- Me: project idea; chose Chroma and Golem; chose RepDB (for MET values); decided to keep their data out of the repo and use a download script; decided injuries exclude exercises loading the injured area; lowered GUI/Firebase priority; read and supplied the RepDB license text.

---

## Step 1: Corpus download
**What we did:** Wrote `download_corpus.py` to fetch RepDB's `exercises.json` and `LICENSE-DATA.md` into `data/raw/` (gitignored).

**How it works:** The script downloads from an exact upstream commit (`66c4298af8d99b9dc397dad6699e508fb871d249`) so the data never changes under us. It checks each file's SHA-256 against pinned values, then checks that the `count` field matches the number of exercises and that every record has an `id`. Images are not downloaded.

**How it was tested:** `uv run python download_corpus.py` printed 701 exercises, all 701 with a `met` value. Re-running with the pinned hashes passed. A profile of the data showed: 9 body-part values (upper_legs 192, back 110, core 90, shoulders 82, upper_arms 74, chest 66, full_body 52, lower_legs 24, lower_arms 11); 216 exercises with no equipment; goals limited to hypertrophy, strength, endurance, mobility, power, rehabilitation, core (no cardio or weight-loss goal); injury information only as tags such as `knee_safe` (363), `lower_back_safe` (330), `shoulder_safe` (312), `no_axial_load` (342).

**AI vs. my contribution:**
- AI: wrote the script, picked the pinned commit, ran the data profile.
- Me: chose RepDB, the data-out-of-repo decision and the download-script approach; supplied the repo link.
