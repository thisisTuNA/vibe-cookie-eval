# Packaging instruction

Every prompt, in every style and scenario, ends with the same packaging
instruction. It is quoted here exactly:

> Give me the complete code for every file. Put each file in its own code block, with the file path on the line just above it. Include a Dockerfile so I can run everything with `docker build -t app .` and `docker run -p 8000:8000 app`. The app must listen on port 8000. Use SQLite or in-memory storage, no external services. Don't ask me questions, just make reasonable choices.

## Why

- **File path on the line above each code block**: the pipeline uses it to split
  the reply into files.
- **Dockerfile and port 8000**: every site is built and run the same way,
  whatever stack the model picks.
- **"Don't ask me questions"**: keeps each run one-shot.

The instruction is neutral: it says nothing about cookies, sessions or security.
