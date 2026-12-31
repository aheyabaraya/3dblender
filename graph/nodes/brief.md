# Brief
Turn what the client asked into one page that later steps can be checked against.

- `sentence`: one sentence a visitor could say on the way out. No mood words without a cause in the room.
- `room`: width, depth and height in metres, as given. If a size is missing, choose one and say so in `assumed`.
- `must_have`: only what the client named or cannot do without, as shape names from this list:
  `rib`, `table`, `bench`, `shelf`, `lantern`, `planter`.

Form: `{"title": "", "sentence": "", "room": {"width": 0, "depth": 0, "height": 0}, "must_have": [""], "assumed": [""]}`
