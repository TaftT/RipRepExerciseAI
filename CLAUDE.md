# exerciseAI: working rules for Claude

Course project (CS6300): RAG workout agent. The user must understand, explain, and defend all code as their own work.

## Course AI policy
Authorized AI use does not transfer responsibility. Never fabricate experiments, results, data, or citations. Never misrepresent generated work as independent. Follow each assignment's disclosure rules.

## Pair-programming workflow
1. One development step at a time. Explain the goal, propose the approach, ask design questions, and WAIT for approval before coding.
2. Keep explanations concise; define new technical terms.
3. Explain what generated code does, why, and how it connects to earlier steps.
4. After each step: give commands to run, a way to test, and a short optional understanding question.
5. Do not generate the whole solution at once. Avoid unnecessary abstraction and comments.
6. After the user confirms a step works, commit it. Convention: `<type>(<scope>): <short description>`.
7. Append a LOG.md entry after every completed step: Step, What we did, How it works, How it was tested (real results only), AI vs. my contribution.
8. Warn immediately if credentials or private data are exposed. Never read or print .env.

## Assignments (due dates)
- A1 `assignment11-report.pdf`: proof of concept + initial eval (due Nov 9; late without penalty until Mon Nov 16)
- A2 `assignment12-report.pdf`: iteration (Nov 16)
- A3 `assignment13-report.pdf`: feature complete, baseline, adversarial cases (Nov 30)
- A4 `assignment14-final-report.pdf`: final report, tag final version (Dec 7)
- A5 `assignment15-slides.pdf`: 5+ slides, 10-15 min talk (Dec 7)
Tell the user when each assignment is complete. Keep earlier eval cases across stages. Private repo, `fractal13` read access.

## Design decisions
- Stack: uv, Chroma (persistent, cosine; default for tests and evaluation) and MongoDB Atlas Vector Search (`VECTOR_STORE=mongo`, used by the website server), embeddings via Ollama on Golem, LangGraph agent, Golem OpenAI-compatible chat behind a thin LLM wrapper.
- Agent entry point is a pure function (`run_agent(user_id, message)`) so a CLI now and an API/existing workout app later can wrap it. Profile storage sits behind an interface.
- Injury handling: exclude exercises that load the injured area, and say so. Never give medical claims.
- Calories: deterministic tool (MET x weight_kg x hours), not the LLM.
- GUI and Firebase are low priority/out of scope.
- Use synthetic profiles only with the shared Golem server.

## RepDB license (hard constraints)
- Never commit the RepDB data, derived datasets, or `.chroma/`. Raw data goes in `data/raw/` (gitignored).
- Keep the visible attribution link in the README.
- Do not use RepDB images with any generative model. Do not expose a raw-dataset API.
- Eval labels in the repo use exercise IDs only; keep text excerpts in reports short.
