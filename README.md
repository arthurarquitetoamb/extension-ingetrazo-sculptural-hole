# Sculptural Hole

**Turn a simple planar profile into a sculpted opening or recess — complete with finished edges — in one operation.**

Sculptural Hole is an IngeTrazo plugin for converting circles, rectangles, and other planar profiles into through-openings, windows, niches, and blind recesses. Instead of manually building and positioning a cutting solid, select a profile and a target solid, choose the edge treatment, and let the plugin create the sculptural cut.

<img width="946" height="621" alt="View" src="https://github.com/user-attachments/assets/f6c76bde-e249-4584-9494-01f80118ade1" />


## Highlights

- **Easy plan-to-opening workflow:** use a planar face as the outline of the opening and subtract it directly from a solid.
- **Sculpted edge finishes:** choose arcs, angled chamfers, hyperbolic flaring, or a custom profile.
- **Through-openings or blind recesses:** independently enable or disable cutting through the top and base faces.
- **Independent top and base treatment:** combine an arc at one end with a chamfer at the other.
- **Angle-based chamfers:** set the chamfer angle and its start position without manually calculating width and height.
- **Expand or contract each edge:** create C-shaped, S-shaped, and mirrored profiles.
- **Flexible placement:** centre the bevel band automatically or position it with a top distance.
- **Clean geometry:** preserve profile corners, avoid unnecessary circular subdivision, and merge coplanar faces when safe.
- **Multiple profiles:** process one or more selected profile faces against one target solid.

## Compatibility

Tested with **IngeTrazo 0.6.4.2**.

## Installation

1. Copy `sculptural_hole.py` into the IngeTrazo plugins directory.
2. Restart IngeTrazo or reload the plugin if your installation supports plugin reloading.
3. Open **Sculptural Hole…** from the Plugins menu. The plugin adds a dockable control panel.

On Windows, the plugins directory is normally:

```text
%APPDATA%\ingetrazo\plugins\
```

No separate cutter model or additional asset is required.

## Quick start

1. Draw a planar face that describes the outline of the opening or recess. A circle or rectangle is a good starting point.
2. Select the profile face and **exactly one target solid group**. Multiple profile faces may be selected, but there must still be only one target group.
3. Open **Sculptural Hole…**.
4. Choose the projection **Direction**: `X`, `Y`, `Z`, or `Selected Line`.
5. Set **Bevel height** and choose a **Bevel mode**.
6. Configure the edge finish and decide whether the cut should pass through both ends.
7. Click **Create Sculptural Hole**.

The plugin projects the profile into a closed cutting solid and performs the Boolean subtraction for you.

### Through-opening

Keep both **Cut top end** and **Cut base end** checked. The profile passes through the target and receives the selected edge treatment.

### Blind recess

- For a recess entering from the **top**, keep **Cut top end** checked and uncheck **Cut base end**.
- For a recess entering from the **base**, keep **Cut base end** checked and uncheck **Cut top end**.

The complete edge-treatment band is preserved. The untouched end is capped to form a flat recess floor, and its edge controls remain effective.

At least one end must be enabled.

### Straight opening

Set **Bevel height** to `0.000` to create a straight hole without a sculpted bevel band.

## Bevel modes

### Recomposed

Recomposed provides the most direct control over the two ends of the opening. The top and base can independently use:

- **Arc:** a rounded fillet controlled by its radius.
- **Chamfer:** a straight angled run controlled by its angle, start position, and division count.

The central land follows the projected profile. The two end treatments can expand outward or contract inward, allowing rounded, chamfered, C-shaped, S-shaped, and mixed profiles.

### Hyperbolic

Creates a hyperbolic waist with flaring toward the band edges. **Hyperbolic strength** controls how sharply the profile flares.

### Custom Profile

Uses individually selected lines as a custom bevel curve. Select the curve as **individual lines, not a polyline**. **Custom segments** controls its sampling.

## Controls reference

| Control | Description |
| --- | --- |
| **Direction** | Projection direction: `X`, `Y`, `Z`, or a selected line. |
| **Bevel mode** | `Hyperbolic`, `Recomposed`, or `Custom Profile`. |
| **Bevel height** | Total height of the sculptural band along the projection direction. Zero creates a straight hole. |
| **Top arc side** | Determines whether the top treatment expands inside the volume or contracts outside it. |
| **Base arc side** | Equivalent side selection for the base treatment. |
| **Top run type** | Selects `Arc` or `Chamfer` independently for the top in Recomposed mode. |
| **Base run type** | Selects `Arc` or `Chamfer` independently for the base in Recomposed mode. |
| **Fillet top arc radius** | Radius of the top arc. Active only when the top run type is `Arc`. |
| **Fillet base arc radius** | Radius of the base arc. Active only when the base run type is `Arc`. |
| **Top chamfer angle** | Top chamfer angle measured from the hole wall. |
| **Base chamfer angle** | Base chamfer angle measured from the hole wall. |
| **Top chamfer start** | Position of the top chamfer's lower end within the bevel band. |
| **Base chamfer start** | Position of the base chamfer's upper end within the bevel band. |
| **Chamfer divisions** | Number of straight subdivisions in each active chamfer run. |
| **Hyperbolic strength** | Controls the curvature of the hyperbolic flare. |
| **Custom segments** | Sampling count for a custom bevel profile. |
| **Set top distance** | Positions the complete bevel band relative to the target's highest face instead of centring it automatically. |
| **Cut top end** | Enables a through-cut at the top face; disable it to preserve that face. |
| **Cut base end** | Enables a through-cut at the base face; disable it to preserve that face. |

Controls that do not apply to the current mode or run type are disabled but remain visible, making it easy to prepare a different configuration.

## Arc controls

Arc radii are independent:

- **Fillet top arc radius** affects only the top arc.
- **Fillet base arc radius** affects only the base arc.
- A radius of zero leaves that end on the projected profile.
- Radii are limited when necessary to fit within the available bevel band.

Use **Top arc side** and **Base arc side** to choose the direction of each curve:

- **Inside volume (expands):** opens the edge outward.
- **Outside volume (contracts):** mirrors the treatment and contracts the opening.

Opposite choices at the two ends produce an S-shaped wall; matching choices produce C-shaped or mirrored C-shaped behaviour.

## Chamfer controls

Chamfers are defined by **angle and position**, not by manually entering width and height.

### Angle

Each end has an independent angle from `1°` to `89°`, with a default of `45°`. The angle is measured from the hole wall:

- `45°` produces equal horizontal and vertical runs.
- Smaller angles produce a narrower chamfer.
- Larger angles produce a wider chamfer.

The horizontal width is calculated automatically from the available vertical run and the selected angle.

### Start position

The start controls are percentages of the total **Bevel height**:

- `0%` is the bottom of the band.
- `100%` is the top of the band.
- The default `50%` places the start at the centre.

**Top chamfer start** is the lower end of the top chamfer. **Base chamfer start** is the upper end of the base chamfer.

Different positions can leave a straight central land between the treatments. A chamfer may extend beyond the band centre if the other treatment leaves enough room. Overlapping runs are rejected with an explanatory message.

## Positioning the bevel band

By default, the bevel band is centred automatically. Enable **Set top distance** to position it relative to the target's highest face along the projection direction:

- `0.000` places the top of the band exactly at that face.
- A positive value moves the band downward.
- A negative value places the band top above the face.

The requested **Bevel height** is preserved whenever it fits; only an impossible height is limited.

## Examples

### Circular opening with rounded edges

1. Select a circular profile and a solid group.
2. Choose **Recomposed**.
3. Set both run types to **Arc**.
4. Enter the desired top and base radii.
5. Keep both cut-end options enabled for a through-opening.

### Recess with an angled entry

1. Select the recess outline and the target solid.
2. Choose **Recomposed** and set the entry end to **Chamfer**.
3. Set its angle, for example `45°`.
4. Adjust its start percentage to control the vertical extent.
5. Disable cutting at the opposite face to create a blind recess.

### Mixed finish

Use **Arc** at the top and **Chamfer** at the base. Each side retains its own radius or angle and start settings, so there is no need to create separate cutting tools.

## Geometry notes and limitations

- The target must be one closed solid group with directly accessible mesh vertices.
- At least one valid planar profile face is required.
- The profile must have a non-zero boundary and the target must have extent along the selected direction.
- Rectangular and other sharp profile corners are preserved during resampling.
- Circular profiles retain their source angular resolution instead of being multiplied into unnecessarily dense meshes.
- Coplanar faces are merged only when the resulting mesh remains a closed, consistently oriented solid; otherwise, the original watertight loft is retained.
- Complex Boolean results depend on the target geometry and profile placement. If a cut fails, check solid validity, profile position, bevel dimensions, and overlap between end treatments.

## License

**SPDX-License-Identifier: GPL-3.0-or-later**

Sculptural Hole is free software: you can redistribute it and/or modify it under the terms of the **GNU General Public License as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version**.

Sculptural Hole is distributed in the hope that it will be useful, but **WITHOUT ANY WARRANTY**; without even the implied warranty of **MERCHANTABILITY** or **FITNESS FOR A PARTICULAR PURPOSE**. See the GNU General Public License for more details.

You should have received a copy of the GNU General Public License along with this program. If not, see <https://www.gnu.org/licenses/>.
