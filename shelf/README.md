# Two-tier shelf for the MINISFORUM MS-S1 MAX

For two computers, print **two identical halves** and join them with **two M3 screws and two plain M3 nuts**. Each half includes the supports, stops and holes for adding another rack. One rack measures **254 × 222 × 246 mm** (width × depth × height).

| File | What to do |
| --- | --- |
| [Joint test · STL](print/joint-test.stl) | Print once first. The file contains both sides of one base joint. |
| [Rack half · 3MF](print/rack-half-256.3mf) or [STL](print/rack-half.stl) | Choose **one** format. Print it twice at 100%, one half per plate. |
| [OpenSCAD source](shelf.scad) | Preview the assembly or [adjust the fit](#adjust-the-fit). |

**Desktop prototype.** The stops resist sliding on both tiers, but lifting a computer releases it. The rack has no desk anchor or load rating. Check the fit, strength and cooling on your own setup. Expand sideways only.

![Two racks side by side hold four PCs. Each rack uses the same part twice.](images/overview.png)

## Check the fit before printing

- **Printer.** A half needs 222 × 246 mm of usable bed and 150 mm of height. The 3MF places one half on a 256 × 256 mm plate with just 5 mm to spare at the front and back. Check the slicer preview for excluded areas, the purge line and any brim. Scaling changes the screw holes and the fit of the computers.
- **Computer.** [MINISFORUM](https://store.minisforum.com/products/minisforum-ms-s1-max-mini-pc) lists 222.1 × 206.3 × 77.1 mm and 2.8 kg. Measure your unit including the rubber feet on the bottom and side. Each opening is 230 mm wide, 212 mm between stops and 88 mm from the pads to the tabs above. Allow room to lift over the 7 mm stops.
- **Hardware.** Use M3 × 10 mm or M3 × 12 mm screws, measured from the flat underside of the head. You can mix lengths. Heads must fit within 6.5 mm diameter and 3.2 mm height. Use plain hex nuts about 5.5 mm across the flats and 2.4 mm thick.

### Try one joint

Print the [two-piece test](print/joint-test.stl) with the same material and settings you plan to use for the rack. Slide the narrow tongue into the channel by hand. The holes should line up without forcing the pieces or pulling them together with the screw.

Seat the nut in the hexagonal recess underneath. Start the screw from the round recess above. Tighten gently by hand. The joint should sit flat without rocking. Check that the threads pass through the nut and that both ends stay recessed. **Prefer 10 mm for the base** if you have both lengths. A 12 mm screw leaves only 0.8 mm of nominal clearance above the desk.

## Print the two halves

Put the large flat outside face on the bed with the ledges pointing up. Keep the supplied orientation for **both** prints. Rotate the second half during assembly. Do not mirror it in the slicer.

| Setting | Starting point |
| --- | --- |
| Filament | Dry PETG |
| Nozzle / layer height | 0.4 mm / 0.20 mm |
| Walls / top layers / bottom layers | 6 / 6 / 6 |
| Infill | 35% gyroid |
| Supports / brim | Off / off for the reference slice |

Select your printer and filament in the slicer. The 3MF contains geometry and placement only. Bambu Studio 2.9.1.70 estimated **837 g of PETG and 25 h 39 min for both halves** on a P1S with Generic PETG and a textured PEI plate. Budget extra for the test and startup. Inspect both prints for warped arms, cracks and poor layer bonding around the upper pads.

## Assemble the rack

![The ledges face inward. Two vertical screws join the base. Two horizontal screws link adjacent racks.](images/assembly.png)

1. **Face the ledges inward.** Stand the halves upright on a flat desk. Turn one 180° so each tongue faces a channel. The front and rear overlaps point opposite ways.
2. **Slide both joints together.** Align both holes. Seat a nut under each joint. Removable tape can hold the nuts while you start the screws from above.
3. **Tighten evenly by hand.** Remove any tape. Check that the base sits flat, the posts are parallel and neither joint moves. Check underneath for protruding screw tips.

### Add more computers

Build a complete rack for each additional pair. Independent racks need only their two base screws each. To link two empty racks, bring the side walls flush and fit **two more screws and nuts** through the upper posts, one at the front and one at the rear. Insert each screw through the round pocket toward the hexagonal nut pocket. The direction reverses at the rear.

| Computers | Racks | Halves to print | Base screws | Link screws | Total nuts | Width |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1–2 | 1 | 2 | 2 | 0 | 2 | 254 mm |
| 3–4 | 2 | 4 | 4 | 2 | 6 | 508 mm |
| 5–6 | 3 | 6 | 6 | 4 | 10 | 762 mm |

Check that the link hardware clears the cases. The links align the racks. Every base needs full desk support. **Never stack a rack on another rack.**

## Load and check both tiers

1. **Test the empty rack first.** Leave the lower bay empty. Place a test board with feet matching the PC on the upper pads. Gradually add stable, nonfragile weights until the board and weights together match your computer's mass. Stop if the posts spread, joints move, pads sag or plastic cracks. This check cannot establish long-term strength.
2. **Load the bottom first.** Shut down and unplug each PC. Hold it level about 8.5 mm above the pads, slide it over the front stops, center it and lower it. To remove it, lift and slide forward. Leave the screws installed.
3. **Check every foot.** Each corner pad extends about 47 mm in from the side and 50 mm in from the end of a centered case. All four feet must stay fully supported throughout the available movement. Check that the stops catch the case edges and the tabs clear the vents.
4. **Check cooling under load.** Keep the [front and top intakes](https://www.servethehome.com/minisforum-ms-s1-max-review-the-best-ryzen-ai-max-mini-pc-yet/) clear. Leave space for the rear exhaust and cable bends. The nominal gap between cases is 56.4 mm at the center and smaller near the pads and braces. Compare temperatures, fan noise and throughput with the PCs separated and then racked under the same sustained workload. Separate them if cooling worsens.

Keep the rack away from desk edges, secure cable slack to the desk and unload both tiers before moving it. Check the pads, joints and screws again after the first warm run and periodically afterward.

## Adjust the fit

Open [shelf.scad](shelf.scad) in OpenSCAD. The default view shows one assembled rack. Set `columns = 2` to preview linked racks or `cases = false` to see the joints. For printing, export **one half** or the **joint test**. From this directory, run either command with the OpenSCAD CLI.

```sh
openscad -D 'part="test"' -o joint-test.stl shelf.scad
openscad -D 'part="half"' -o rack-half.stl shelf.scad
```

If the test binds, check the first layer for a flared edge before adjusting the model. The defaults are `play = 0.30` mm per side of the tongue, `bore = 3.6` mm for the screw and `nut_width = 5.9` mm across the pocket flats. Change one setting at a time and repeat the test. Export both halves from the same settings. The supplied 3MF and STL files keep the original dimensions.
