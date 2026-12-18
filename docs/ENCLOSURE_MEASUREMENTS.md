# Desk Matrix enclosure measurements

Use **Fit C** for the six insert centres and **193 × 97 mm** as the starting
opening for this 192 × 96 mm panel. All linear dimensions below are in mm.
The builder reported that the reversible Fit C template, panel gauges, Pi post
frame and cable comb all fit. These checks apply to this assembly. A new
enclosure still needs a dry fit with the lid and wiring installed.

| Component | Identification |
| --- | --- |
| Display | One 64 × 32 HUB75 panel, 3 mm pitch, PCB marked `P3-6432-2121-16S-D1.0` |
| Computer | Raspberry Pi 3 Model B Rev 1.2 with microSD |
| Adapter | [Adafruit RGB Matrix Bonnet 3211](https://www.adafruit.com/product/3211) on GPIO, catalogue size 66.4 × 30.7 × 13.1 before allowing for the installed stack |
| Connections | 16-pin HUB75 ribbon to INPUT_IN, [4767 panel power harness](https://www.adafruit.com/product/4767) (about 500 long), two external power leads |

## Panel mounting pattern

Look at the **rear**, ribbon on the left, printed up arrows pointing up.
Origin is the lower-left outside corner. X increases right, Y increases up.
For a front view with the top still up, use `X_front = 192 − X_rear` and keep Y.

```text
                 192
      ┌───────────────────────────────┐
      │                 5             │
      │ 1                           2 │
      │                               │
   96 │          rear view            │
      │                               │
      │ 3                           4 │
      │             6                 │
  Y ↑ └───────────────────────────────┘
    (0,0) → X
```

| Insert | Fit C X | Fit C Y | Caliper X | Caliper Y |
| --- | ---: | ---: | ---: | ---: |
| 1 Upper left | 8.80 | 77.95 | 8.6 | 77.2 |
| 2 Upper right | 183.20 | 77.95 | 183 | 77.2 |
| 3 Lower left | 8.80 | 18.05 | 8.6 | 17.3 |
| 4 Lower right | 183.20 | 18.05 | 183 | 17.3 |
| 5 Top middle | 108.00 | 85.05 | 107 | 84.4 |
| 6 Bottom middle | 84.00 | 10.95 | 83 | 10.3 |

- Corner spacing is **174.40 × 59.90** centre to centre. Insets are 8.80 from
  each side and 18.05 from the nearest horizontal edge.
- The two middle inserts sit 10.95 from their nearest horizontal edges.
  The top one is 12 right of centre and the bottom one is 12 left.
- Fit C averages opposite caliper readings under a 180° rotation about
  (96, 48). The transform `(192 − X, 96 − Y)` pairs 1 with 4, 2 with 3 and
  5 with 6. One template checks 1, 3 and 5, then rotates to check 4, 2 and 6.
- The decimal places reproduce the CAD geometry. The test used **5.2 mm
  sight windows**. The reported ring reading was 2.8 at all six locations.
  Neither value specifies screw clearance. **Panel thread and safe screw
  engagement remain unknown.** Verify both before sizing final holes and screws.

## Panel and electronics depth

| Feature | Value | Reference |
| --- | ---: | --- |
| Panel outline | 192 × 96 | Outside edges |
| Opening gauge | 193 × 97 | 0.5 clearance per side when centred |
| Panel seat | 14.4 | LED tips to rear tab bearing surface |
| Panel peak | 36 | LED tips to furthest component or relaxed cable bend |
| Seat gauge | 16.4 | Case front to tab bearing surface, giving a 2 mm LED recess |
| Pi stack | 50 | Underside of Pi PCB to tallest installed part or cable bend |
| Pi underside projection | 3 | Below the PCB mounting plane |
| Pi post height | 8 | Above carrier surface, leaving 5 below the lowest part |
| Carrier backing | 3 | Thickness under the posts |

For a rear-mounted Pi facing the panel, the two assemblies share the space
between the tab seat and Pi underside. Reserve **(36 − 14.4) + 50 = 71.6**
before adding clearance. Count the ribbon bends only in their measured routing.

**Pocket Alarm example.** With a 106 deep body to the inside of the rear lid,
3 backing and 8 posts, the Pi underside is 95 behind the case front. The
measured peaks leave `95 − 16.4 − 71.6 = 7` of estimated separation. A 3 thick
lid adds to the outside depth. Recheck cable sweep, connector positions,
ventilation and service slack for every new case.

## Pi mounting and wiring

Viewed from the component side with USB and Ethernet on the right, the Pi 3 B
board is approximately 85 × 56. Relative to the lower-left PCB corner, the
four hole centres use X = 3.5 and 61.5, Y = 3.5 and 52.5. The tested carrier
uses a **58 × 49** pattern, 6 diameter posts and 2.15 pilot holes for trial
M2.5 screws in plastic. The test frame measures 66 × 57 × 11. Allow room for
the board overhang, port housings and microSD removal. Use the
[Pi 3 B drawing](https://pip-assets.raspberrypi.com/categories/520-raspberry-pi-3-model-b/documents/RP-008335-DS-1-raspberry-pi-3-b-mechanical-drawing.pdf)
for port locations. Other Pi models may need a different carrier.

| External lead | Flexible jacket diameter | Board edge to end of stiff boot |
| --- | ---: | ---: |
| Pi micro-USB | 4 | 20 |
| Bonnet DC barrel | 4 | 36.5 |

Use two separate exits. The comb tested 4.5, 5, 5.5 and 6 wide slots.
The specific preferred slot for each lead was not recorded. Use open slots
or a split retainer so the plugs can stay attached. Allow for strain relief
and relaxed bends beyond each boot. Keep the ribbon and spare harness length
clear of the vents.

## Reuse on a new design

1. Match the board marking, frame and orientation. Recheck insert locations
   if the supplier, mould or panel changes.
2. Keep the measured hardware dimensions separate from opening clearance,
   screw allowances and decorative trim. Check the outer LED rows remain visible.
3. On the A1 mini (180 × 180 × 180 build volume), split wide shells or lay
   narrow rails diagonally. Print fit gauges at 100% scale.
4. With power disconnected, dry-fit both leads and the fully wired stack.
   Check the lid can open without pulling the ribbon. Test cooling with the
   enclosure closed before regular use.
