# Layout
Place every piece and set the cameras.

- Metres, z up. The middle of the floor is `[0, 0, 0]`. The room is open at -y; its back wall is at +y and its side wall at -x.
- `at` is the middle of the underside of a piece. A lantern hangs, so its z is above zero. `turn` is in degrees.
- As many placements as the element list counts. Nothing outside the room, nothing inside something else.
- Two or three cameras: one as a visitor comes in, one from a seat. Every element has to be seen well from one of them.
  Look for what stands in front: a piece behind a rib counts as hidden.

If your last version came back, change what the reason names and keep the rest.

Form: `{"placements": [{"id": "", "element": "", "at": [0, 0, 0], "turn": 0}],
"cameras": [{"id": "", "at": [0, 0, 0], "look_at": [0, 0, 0], "lens": 30}]}`
