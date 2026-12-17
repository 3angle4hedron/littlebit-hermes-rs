# Contributing to A LittleBit Of Hermes

## Development Workflow
```bash
# Run unit & Abstain-First safety gate tests
make test

# Validate the Hermes plugin manifest & registrations
make doctor

# Launch local Mission Control UI (:11437) and OpenAI server (:11435)
make start
```

## Guidelines
- **Never commit model weights, build caches, or private Hermes datasets** (enforced by `.gitignore`).
- **Keep plugins isolated:** Hermes plugins must never modify Hermes Agent core files; integrate only via documented `ctx.register_*` APIs and hooks.
- **Test every safety gate:** Changes to `reflex/` must preserve strict abstention on untrained skills, low confidence, disallowed tools, and destructive commands.
- **Add new Business Skill Packs** as self-contained JSON files under `packs/` with at least 5 curated examples including at least 1 explicit `ABSTAIN:` boundary example.
