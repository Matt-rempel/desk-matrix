# Balanced Weather Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Implement the user-selected A weather layout on the existing 64×32 screen.

**Architecture:** Adjust only the full-panel Now/Sky branch of `blocks.b_temp`.
Use existing weather fields, colour resolution, font fitting, preview and renderer.
Update the built-in's metadata/default accent without migrating custom screens.

**Tech Stack:** Python 3.11-compatible standard library and the existing pixel renderer.

**Spec:** `docs/superpowers/specs/2026-11-30-balanced-weather-design.md`

## Global Constraints

- 64×32 pixels; shared preview/panel renderer; no new dependencies or provider calls.
- Supporting text uses the existing 3×5 font.
- Existing explicit accent, icon colour and palette choices retain precedence.
- Do not rewrite saved custom colour choices.

## Review Focus

- Missing one extreme: retain the known value and show a placeholder for the other.
- Unknown weather code: avoid a fabricated condition, even with a valid temperature.
- Fahrenheit/long negatives: fit the primary region without overlapping other content.
- Saved font choices: affect temperature only, preserving supporting labels.
- Compact layouts: retain their existing temperature/unit display.

## Task 1: Implement and verify the balanced full-panel weather screen

**Files:** modify `blocks.py`, `catalog.py`, and `test_blocks.py`.

**Interfaces:** consume `Slot.source('weather')`, `temp_value`, `Slot.accent`,
`Slot.icon_color`; produce layers from the unchanged `b_temp(s: Slot)` interface.

- [x] Add regression tests asserting CLOUDY, -3°, H -3°, L -6° in separated
  regions, warm/cool defaults, saved colour precedence, and font isolation.
- [x] Add missing/unknown/partial data, Celsius/Fahrenheit, long-negative and
  compact-layout checks. Observe new-layout tests fail before implementation.
- [x] Implement geometry/colours from the spec using existing auto-fit for the
  main value and fixed 3×5 support labels; retain compact branches.
- [x] Remove the built-in's grey accent and update its descriptive metadata.
- [x] Run `work/apple-music/venv/bin/python -m unittest test_blocks test_render test_library`.
- [x] Render the actual production screen with screenshot values, positive and
  cold examples, and missing data; inspect exported pixel previews.
- [x] Run the complete Python and web suites, Python 3.11 compilation,
  `sh -n install.sh`, and `git diff --check`; inspect every result.
- [x] Commit related changes, push a feature branch and open a PR with the
  approved layout, validation and physical-panel testing limitation.

## Validation results

109 focused tests, 365 full Python tests and 33 web tests passed. Python 3.11
compilation, installer shell syntax and diff checks passed. The production
cloudy example matches the approved A mockup pixel-for-pixel; rendered examples
were inspected for Celsius, Fahrenheit, cold and missing data. The code diff was
reviewed locally. Physical-panel deployment and visual confirmation remain for
the normal user merge/update workflow.
