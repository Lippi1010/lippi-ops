# Open Source Notes

This directory is a cleaned source copy for publishing to GitHub.

Excluded from this repository:

- Runtime databases and local data under `data/`
- Preview workspaces and logs under `.tools/`
- Local workflow state under `.superpowers/`
- Generated release packages under `dist/` and `dist old/`
- Agent handoff archives and internal troubleshooting notes
- Third-party offline wheel packages under `deploy/offline_packages/`

The installer in this source copy falls back to installing Python dependencies from PyPI when offline wheels are not present. Release zip packages can still include `deploy/offline_packages/` for offline deployment.

Before making the GitHub repository public:

- Keep `LICENSE` and `THIRD_PARTY_NOTICES.md` in the public repository.
- Add a real public support contact later if the project needs one.
- Review `README.md` for project positioning and public-facing wording before major releases.
