# Secure Database field guide

From the repository root:

```powershell
python -m http.server 8088 --bind 127.0.0.1 --directory documents
```

Open http://127.0.0.1:8088. Stop with Ctrl+C. No installation, AWS login, or internet is needed to read the guide. External reference and console links require internet. No commands in the guide execute automatically.

The AWS evidence is a dated snapshot from December 11, 2026, not live monitoring. Secrets are excluded. Source excerpts are embedded snapshots; regenerate after editing deployment files.

`build_guide.py` builds `index.src.html` from the guide content and an explicit allowlist of repository files. It never reads `.env` or AWS credentials. The delivered `index.html` is the rendered standalone guide. To rebuild with the visual-explainer kit installed locally:

```powershell
python documents/build_guide.py "$env:USERPROFILE/.agents/skills/visual-explainer/kit/render.mjs"
```

The renderer writes `index.html` beside the source. Serve the rendered file, not the source. Review the evidence date and source explanations when updating. No AWS operations are performed by the builder or the UI.
