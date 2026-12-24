# Check code comments

Keep comments whose removal would cost maintainers information. Review comments affected by your edit against the current code and apply these checks.

- Explain decisions, business rules, and historical compatibility reasons that the code alone cannot reveal. Keep concurrency, timing, and performance constraints that maintainers must preserve.
- Document public contracts, errors or exceptions, and boundary conditions that callers rely on. Keep each contract in one authoritative location unless the project requires duplication.
- Explain complex algorithms and cite relevant sources when they help readers understand or verify the implementation.
- Update comments affected by behavior changes. Prefer clear names and structure for operations that can explain themselves. Remove comments that repeat the code and commented-out implementations within the task's scope.
- Make `TODO` and `FIXME` comments state the unresolved problem and link to an issue when available.
- Follow the project's comment style and language. Otherwise use the language's standard documentation format and the user's requested language, defaulting to English.
