# Balanced weather layout

Approved direction: the user selected A from the 64×32 weather layout studies.

The full-panel Right now screen uses a 21×21 weather-icon region at (1,1), a
38×15 temperature region at (24,0), a 38×5 condition label at (24,17), and a
bottom row at y=25: a left-aligned high in a 29×5 region at x=2, and a
right-aligned low in a 29×5 region at x=33. Default primary text fits to a
14-pixel font rather than the previous 20-pixel temperature. Supporting text
uses the existing 3×5 font. Geometry is shared by preview and physical panel.

```text
weather icon     -3°
                 CLOUDY
H -3°                    L -6°
```

Condition/icon comes from the existing normalized weather code. High and low
use the existing configured Celsius/Fahrenheit conversion. Missing values show
dimmed placeholders individually; an unknown code must not claim CLOUDY. No
additional provider requests or fields are needed.

Default high is warm #FFB86B, low is cool #7CB8FF, condition is #B8BDC8. Existing
explicit accent, icon colour and palette choices retain precedence. Remove the
built-in's explicit grey accent so its new defaults are visible. Do not rewrite
saved custom colour choices. Font controls continue to affect only the main
temperature; their available height is bounded by the new primary region.

Apply to full-panel temperature blocks showing Now or Sky, including saved copies.
Compact multi-slot temperature blocks and standalone High/Low views keep their
existing layouts. Alternative B prioritized condition text; C added a forecast
trend. The user chose the balanced layout without adding more forecast detail.
