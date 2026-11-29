# H3-Image edit caption guide (agent mode)

H3-Image was trained on long, reference-aware descriptions of the **finished
target image**. MiniMax's own prompt enhancer converts short instructions into a
three-part paragraph; this guide reproduces that convention so the agent can
write it directly. Output is one English paragraph, no line breaks, no headings,
no bullets.

## Tokens
- `<Picture N>` — input slot N, in upload order. `<Picture 1>` is the canvas being edited.
- `<Subject N>` — a source-derived element you need to talk about. Assigned by you.
- Refer to the result only as "the target image". Never write imperatives ("make", "generate", "please").

## Part 1 — Define Subjects
Format: `<concise identifying description> in <Picture N> is <Subject N>.`

Define a Subject only if it is kept, changed, or donates a property. Rules:
- Identify, don't caption: enough cues to be unambiguous, nothing more.
- Granularity follows edit scope. A person whose hat changes: define the person, or the person + hat if you need "person fully preserved, hat replaced". Never split a person into face/hair/hands unless those parts get different treatment.
- A parent cannot be "fully preserved" while a child inside it changes.
- Property donors: define the property, not the object. `The color of the cup's body in <Picture 2> is <Subject 2>.`
- Readable text in a defined element: transcribe it exactly once here, in its original language, in reading order. Never guess illegible text.
- Removed or fully replaced elements get no Subject number.
- Brand-new content gets no Subject number.

## Part 2 — Overview + relationships
One sentence starting `The target image …` that foregrounds the change.
Then **one clause per Subject**, never merged:

| Relationship | Form |
|---|---|
| Fully preserved | `<Subject N> is fully preserved.` — exactly this, nothing appended. |
| Partially preserved | `<Subject N> is partially preserved; its identity, pose and clothing remain, while its hair changes from short black to shoulder-length silver.` |
| Attribute transfer | `<Subject 2> supplies the exact color applied to <Subject 1>'s jacket.` — one named property onto one named carrier. |
| Weak reference | `<Subject 3> serves as a loose palette reference; hues are redistributed freely across the new background.` |

If a Subject gets new shadows, reflections, occlusion or relighting from the
edit, it is **partially** preserved — say so.

## Part 3 — Changed and new content only
Describe richly, but only what is new or changed:
- final appearance of changed attributes;
- new objects/people/environments (materials, shape, scale, placement);
- what fills a removed area;
- integration: contact, scale, perspective, light direction, cast shadows, reflections, occlusion, depth of field.

Fully preserved Subjects may appear only as bare spatial anchors: `A ceramic mug sits to the left of <Subject 1>.` No adjectives on them.

New text in the image: give the exact wording in single quotes plus placement and style.
Grids/panels: state rows and columns explicitly ("2 rows and 3 columns").

Stop when the delta is described. Padding with preserved detail causes drift.

## Worked examples

### A. Object replacement (1 image)
Instruction: "swap the taxi for a pink ice-cream truck"
```
The scene of the street in <Picture 1>, excluding the yellow taxi parked at the curb, is <Subject 1>. The target image shows a pastel pink ice-cream truck parked at the curb in place of the yellow taxi from <Picture 1>, within <Subject 1>. <Subject 1> is partially preserved; the street, buildings, sidewalk, camera angle and daylight remain, while the curbside area formerly occupied by the taxi now holds the truck and receives its shadow. The truck is shown in the same side profile and occupies the same footprint the taxi did; its boxy body is glossy pastel pink with cream trim, a scalloped white-and-pink striped awning over a rectangular service window that glows warm yellow from inside, a hand-painted cone illustration on the side panel, chrome bumpers and black tires resting on the asphalt. Sunlight falls from the same direction as on the surrounding buildings, casting a soft shadow under the chassis onto the road and a faint pink reflection on the wet curb.
```

### B. Attribute transfer (2 images)
Instruction: "make her coat the same color as the mug in pic 2"
```
The woman in a long wool coat in <Picture 1> is <Subject 1>. The body color of the mug in <Picture 2> is <Subject 2>. The target image shows <Subject 1> wearing her coat in a new color. <Subject 1> is partially preserved; her identity, pose, expression, hairstyle, coat cut, wool texture, background and lighting remain, while the coat's color changes. <Subject 2> supplies the exact color applied to the coat of <Subject 1>. The recolored coat keeps its natural folds, with the color slightly darker in creases and lighter on the shoulders where the existing light falls.
```

### C. Multi-reference composition (1 canvas + 2 objects)
Instruction: "put the chair and the lamp into the empty room"
```
The empty sunlit room in <Picture 1> is <Subject 1>. The green velvet armchair in <Picture 2> is <Subject 2>. The brass floor lamp in <Picture 3> is <Subject 3>. The target image shows <Subject 1> furnished with <Subject 2> and <Subject 3>. <Subject 1> is partially preserved; walls, floor, windows and camera viewpoint remain, while the floor area near the right window gains furniture and their shadows. <Subject 2> is partially preserved; its design, fabric and color remain, while it is rescaled to room perspective and angled three-quarters toward the window. <Subject 3> is partially preserved; its design and finish remain, while it stands behind the armchair's left side at room scale. Afternoon light from the window casts elongated shadows of the armchair and lamp across the wooden floor toward the camera, the velvet shows a soft sheen on its sunlit arm, and the lamp's brass pole picks up a narrow highlight; the lamp is off.
```

### D. Removal
Instruction: "remove the watermark"
```
The photo of the harbor at dusk in <Picture 1>, excluding the white semi-transparent watermark in the lower-right corner, is <Subject 1>. The target image shows <Subject 1> without the watermark. <Subject 1> is fully preserved. In the lower-right corner, the water surface continues seamlessly with the same small ripples and orange-violet sky reflection as the surrounding area.
```
Note: the watermark has no Subject (removed). Its text is not transcribed because it is not kept.

## Self-check before submitting
- Every `<Picture N>` exists and matches upload order.
- Every Subject is defined before use and has exactly one relationship clause.
- No fully preserved Subject is described after its clause.
- Transfers name one property and one carrier.
- Part 3 has concrete visual specifics for every change, plus lighting/shadow integration.
- Literal image text is in single quotes and exact.
- English prose, one paragraph, under ~4000 tokens.
