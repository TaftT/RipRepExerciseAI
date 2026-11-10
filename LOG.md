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

**How it was tested:** `uv --version` (0.12.6) and `python --version` (3.12.10) confirmed the tools. `uv sync` result: TODO.

**AI vs. my contribution:**
- AI: compared the pokedex example, flagged where the professor's assignments differ from the original requirements, researched RepDB, drafted the files.
- Me: project idea; chose Chroma and Golem; chose RepDB (for MET values); decided to keep their data out of the repo and use a download script; decided injuries exclude exercises loading the injured area; lowered GUI/Firebase priority; read and supplied the RepDB license text.
