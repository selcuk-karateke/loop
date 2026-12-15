# Agent notes — Loop

## Architecture vision (binding)

1. **Shared content core:** asset/metadata model + per-platform `publish` adapters + one job runner.  
   → `.cursor/rules/shared-content-core.mdc`, `docs/architecture-shared-core.md`

2. **Host plan:** Loop and Project Zero become **modules in `DachPRO/manager`** (like Tracker / Voice-Agent), not long-lived parallel repos.  
   → `.cursor/rules/shop-manager-content-integration.mdc`, `docs/shop-manager-content-integration-plan.md`

**Do not** blindly stitch systems together. Verify catalog, sales, settings, product care, funnels, integrations, channels first. **Do not** port Zero 1:1. Keep Loop runnable short-term; migrate only with a module spec.

3. **Seamless clip joins:** Seedance start=end + short FFmpeg xfade first; motion bridges (frame-handoff / VACE/SAGE) as a separate job; RIFE over `minterpolate` if interpolating.  
   → `.cursor/rules/seamless-video-transitions.mdc`

4. **Titelbild-Text:** Overlay optional; Standard = textfrei. Wenn Text: genau 2–4 Wörter, themenbezogen, gut lesbar, manuell — keine Auto-Phrasen.  
   → `.cursor/rules/thumbnail-text-overlay.mdc`
