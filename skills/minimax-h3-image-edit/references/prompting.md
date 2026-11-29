# Writing a MiniMax-H3-Image caption

H3-Image was trained on long, reference-aware descriptions of the **finished target image**. MiniMax's own prompt enhancer turns short instructions into a three-part paragraph; this guide is that format, so you can write it directly. You can see the images, so you write the caption yourself.

The prompt is **one English paragraph**: no line breaks, headings or bullets, under about 4,000 tokens.

## Tokens

- `<Picture N>` is input image N, in `--ref` order. `<Picture 1>` is the image being edited.
- `<Subject N>` is an element from the images that you need to talk about. You number them.
- Call the result only "the target image". Never write commands ("make", "generate", "please").

## Part 1: define the Subjects

Format: `<concise identifying description> in <Picture N> is <Subject N>.`

Define a Subject only if it is kept, changed, or donates a property.

- **Identify, don't caption:** enough cues to be unambiguous, nothing more.
- **Granularity follows the edit.** For a person whose hat changes, define the person (or the person and the hat, if you need "person fully preserved, hat replaced"). Don't split a person into face, hair and hands unless those parts get different treatment.
- **A parent can't be "fully preserved" while something inside it changes.**
- **For a property donor, define the property, not the object:** `The color of the cup's body in <Picture 2> is <Subject 2>.`
- **Readable text in a defined element:** transcribe it once here, exactly, in its original language and reading order. Never guess illegible text: describe it by position and color instead ("the white printed logos on the chest and sleeves").
- **No Subject number** for removed or fully replaced elements, or for brand-new content.

## Part 2: overview and relationships

One sentence starting `The target image …` that leads with the change. Then **one clause per Subject**, never merged:

| Relationship | Form |
|---|---|
| Fully preserved | `<Subject N> is fully preserved.` Exactly this, nothing appended. |
| Partially preserved | `<Subject N> is partially preserved; its identity, pose and clothing remain, while its hair changes from short black to shoulder-length silver.` |
| Attribute transfer | `<Subject 2> supplies the exact color applied to <Subject 1>'s jacket.` One named property onto one named carrier. |
| Weak reference | `<Subject 3> serves as a loose palette reference; hues are redistributed freely across the new background.` |

If a Subject gets new shadows, reflections, occlusion or relighting from the edit, it is **partially** preserved: say so.

## Part 3: changed and new content only

Describe richly, but only what is new or changed:

- the final look of changed attributes;
- new objects, people or surroundings (materials, shape, scale, placement);
- what fills a removed area;
- integration: contact, scale, perspective, light direction, cast shadows, reflections, occlusion, depth of field.

Fully preserved Subjects may appear only as bare spatial anchors: `A ceramic mug sits to the left of <Subject 1>.` No adjectives on them.

- **New text** in the image: the exact wording in single quotes, plus placement and style.
- **Grids and panels:** state rows and columns ("2 rows and 3 columns").
- **A new canvas shape** (`--aspect` or `--size` different from `<Picture 1>`): say what the added area contains.

Stop when the change is described. Padding with preserved detail makes the preserved parts drift.

## Worked examples

### A. Object replacement (1 image)

Request: "swap the taxi for a pink ice-cream truck"

```
The scene of the street in <Picture 1>, excluding the yellow taxi parked at the curb, is <Subject 1>. The target image shows a pastel pink ice-cream truck parked at the curb in place of the yellow taxi from <Picture 1>, within <Subject 1>. <Subject 1> is partially preserved; the street, buildings, sidewalk, camera angle and daylight remain, while the curbside area formerly occupied by the taxi now holds the truck and receives its shadow. The truck is shown in the same side profile and occupies the same footprint the taxi did; its boxy body is glossy pastel pink with cream trim, a scalloped white-and-pink striped awning over a rectangular service window that glows warm yellow from inside, a hand-painted cone illustration on the side panel, chrome bumpers and black tires resting on the asphalt. Sunlight falls from the same direction as on the surrounding buildings, casting a soft shadow under the chassis onto the road and a faint pink reflection on the wet curb.
```

### B. Attribute transfer (2 images)

Request: "make her coat the same color as the mug in pic 2"

```
The woman in a long wool coat in <Picture 1> is <Subject 1>. The body color of the mug in <Picture 2> is <Subject 2>. The target image shows <Subject 1> wearing her coat in a new color. <Subject 1> is partially preserved; her identity, pose, expression, hairstyle, coat cut, wool texture, background and lighting remain, while the coat's color changes. <Subject 2> supplies the exact color applied to the coat of <Subject 1>. The recolored coat keeps its natural folds, with the color slightly darker in creases and lighter on the shoulders where the existing light falls.
```

### C. Multi-reference composition (1 canvas + 2 objects)

Request: "put the chair and the lamp into the empty room"

```
The empty sunlit room in <Picture 1> is <Subject 1>. The green velvet armchair in <Picture 2> is <Subject 2>. The brass floor lamp in <Picture 3> is <Subject 3>. The target image shows <Subject 1> furnished with <Subject 2> and <Subject 3>. <Subject 1> is partially preserved; walls, floor, windows and camera viewpoint remain, while the floor area near the right window gains furniture and their shadows. <Subject 2> is partially preserved; its design, fabric and color remain, while it is rescaled to room perspective and angled three-quarters toward the window. <Subject 3> is partially preserved; its design and finish remain, while it stands behind the armchair's left side at room scale. Afternoon light from the window casts elongated shadows of the armchair and lamp across the wooden floor toward the camera, the velvet shows a soft sheen on its sunlit arm, and the lamp's brass pole picks up a narrow highlight; the lamp is off.
```

### D. Removal

Request: "remove the watermark"

```
The photo of the harbor at dusk in <Picture 1>, excluding the white semi-transparent watermark in the lower-right corner, is <Subject 1>. The target image shows <Subject 1> without the watermark. <Subject 1> is fully preserved. In the lower-right corner, the water surface continues seamlessly with the same small ripples and orange-violet sky reflection as the surrounding area.
```

The watermark gets no Subject (it's removed), and its text isn't transcribed because it isn't kept.

### E. A person from one photo in another photo's body and outfit (tested)

Request: "put the woman from face.png into the body and outfit from body.png" (body.png is cropped at the neck). Pass the body photo as `<Picture 1>` and the portrait as `<Picture 2>`. Unlike some other edit models, H3 can reframe inside `<Picture 1>`'s canvas: ask for the framing to pull back so the whole head fits, and it shrinks the body to make room. Use a taller `--aspect` instead if the body's scale must not change.

```
The woman's body in <Picture 1>, from the shoulders down, wearing a short-sleeved red crop top with white printed logos on the chest and sleeves, high-waisted grey seamless leggings, a gold bracelet on her left wrist, and a white-strapped smartwatch with a gold chain bracelet on her right wrist, standing with her left hand on her hip against a plain light grey wall, is <Subject 1>. The head of the woman in <Picture 2>, with her face, black hair with side-swept bangs, medium-brown skin and small stud earring, is <Subject 2>. The target image shows a full woman who has the head of <Subject 2> on the body of <Subject 1>. <Subject 1> is partially preserved; its outfit, red crop top with logos, grey leggings, jewelry, hand-on-hip pose, body shape and grey background remain, while the framing is pulled back and slightly lower in the canvas so that the neck and a full head fit above the shoulders, with the black hair of <Subject 2> replacing the long wavy brown hair. <Subject 2> is partially preserved; her face, facial features, eyes, nose, mouth, gentle closed-lip smile, skin tone, and shoulder-length straight black hair with side-swept bangs remain, while her head is scaled and set naturally on the neck of <Subject 1>, facing the camera, with her hair falling over the shoulders and framing the top of the red crop top. The whole head, including the top of her hair, is visible inside the frame with a small margin of grey wall above it. The neck and skin tone blend smoothly between the head and the shoulders, soft even studio light from the front matches both pictures, and the hair casts a faint soft shadow on the shoulders and upper arms.
```

At the default 4 MP this kept the face clearly recognisable, and the outfit, pose and jewelry matched.

## Text-to-image (no `--ref`)

There are no pictures or Subjects. Write one rich paragraph describing the target image: subject, setting, composition, materials, light direction and quality, color, style or medium, and any text in single quotes.

## Iterating

- **Check every "fully preserved" Subject against `<Picture 1>`.** Drift there means the caption described preserved content, or a parent Subject contains the edited part (split it).
- **The change is missing or weak:** Part 3 is too thin. Add concrete visual specifics, not adjectives.
- **The donor's background or lighting bleeds in:** the transfer clause didn't name a single property.
- **Change one thing per attempt,** and keep the `--seed` fixed while you work on the caption. Vary the seed only to explore.
- **Each attempt is a paid submission.** Iterate only when the user asks, and say how many attempts you plan.
- Never claim something was preserved without looking at the result.

## Checklist before running

- Every `<Picture N>` exists and matches the `--ref` order.
- Every Subject is defined before use and has exactly one relationship clause.
- No fully preserved Subject is described after its clause.
- Transfers name one property and one carrier.
- Part 3 has concrete specifics for every change, plus lighting and shadow integration.
- Literal image text is in single quotes and exact.
- English, one paragraph, no commands.
