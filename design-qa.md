# Tarsky Dashboard Design QA

- source visual truth path: `C:\Users\Toochukwu\Documents\New project\TARS\mode-ui-check.png`
- secondary density reference: `C:\Users\Toochukwu\Documents\New project\Blitz\ui\trading-site-preview-ready.png`
- implementation screenshot path: `docs/qa/dashboard-idle-1440x1200.png`
- combined comparison path: `docs/qa/design-comparison.png`
- viewport: `1440x1200`
- state: idle, paper-only, all five engines enabled

**Full-View Comparison Evidence**

The side-by-side comparison preserves the TARS command-desk structure: fixed
left navigation, dark green surfaces, warm yellow primary actions, compact
uppercase labels, bordered panels, and dense operational controls. Tarsky
intentionally replaces the research form with portfolio metrics, autonomous
run configuration, selectable workers, and risk controls. The card density and
at-a-glance trading metrics also follow the useful information hierarchy of the
Blitz reference.

**Focused Region Comparison Evidence**

The native-resolution implementation capture was reviewed separately for the
hero controls, metric cards, mission setup form, engine toggles, and empty
portfolio state. A separate crop was not needed because these controls are
legible at native resolution and the combined image establishes the overall
layout relationship.

**Findings**

- No actionable P0, P1, or P2 findings.
- Fonts and typography: IBM Plex Sans and IBM Plex Mono provide the compact,
  technical hierarchy visible in the references. Labels, metrics, and actions
  remain readable without unintended wrapping.
- Spacing and layout rhythm: panel padding, grid gaps, borders, and radii are
  consistent. The denser Tarsky metric row is an intentional product adaptation.
- Colors and visual tokens: deep green backgrounds, muted cyan copy, yellow
  actions, green success states, and restrained red emergency controls map
  cleanly to the source language with sufficient contrast.
- Image and asset fidelity: the references contain no required photographic or
  illustrative assets. Interface symbols use Phosphor icons rather than
  handcrafted SVG or CSS drawings.
- Copy and content: labels describe Tarsky's actual paper execution behavior,
  including Bybit mainnet public data, 15-minute execution, 4-hour confirmation,
  central risk, and next-cycle engine changes.

**Patches Made Since Previous QA Pass**

- Replaced the unavailable activity icon with the matching Phosphor `Pulse`
  icon so the production build completes.
- Preserved the reference navigation and panel language while adapting the
  content to autonomous portfolio operation.
- Added explicit paper-only and system-readiness indicators.

**Implementation Checklist**

- [x] Full-view comparison completed.
- [x] Native-resolution control regions inspected.
- [x] Primary, disabled, success, and emergency states are visually distinct.
- [x] Dashboard controls are connected to the local API.
- [x] No blocking visual mismatch remains.

**Follow-up Polish**

- P3: capture populated portfolio and active-cycle states after a live public
  market-data smoke run is available.

final result: passed
