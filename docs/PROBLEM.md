# Following an instruction means executing its actions in order

The input is a natural-language instruction from a passenger, the current pose and speed of the car, and a road
map. nuPlan supplies the map and recorded drives; doPlan supplies instructions that people wrote for those drives.
The output is a connected path whose execution respects the instruction: the right actions, in the stated order, at
the stated intersection, lane, distance or place.

"Turn right" requires a right turn that can be reached. It may require changing lanes first. "Then stop" must wait
for the turn to finish. "At the second light" names one particular intersection, and "drop me off at the Luxor"
names a place the lane map has no name for. People also write carelessly: "hey can u take me to tresure island when
you get a chance" is the same request as "Take me to Treasure Island."

Trajectory prediction and instruction following answer different questions. A predicted future can fit the recorded
drive and still not be the route the passenger asked for, and a plausible curve can fail to execute the requested
maneuver. An instruction follower needs explicit action state, map connectivity, and evidence that each step was
completed.

The team works on this in two ways, in parallel:

- **Language-guided selection among predicted paths** (Hyungjun Doh). A frozen pretrained MTR model predicts
  candidate paths; a Word2Vec intent classifier of the instruction re-ranks them.
  [Repository](https://github.com/hdoh-ucsd/ece191-language-guided-planning).
- **Map-based planning** (Yushan Xian, this repository). A language model turns the sentence into ordered discrete
  actions; a deterministic planner builds a checked path for each action on the lane map.

Yushan's first experiments also selected among MTR's predicted paths. MTR predicts likely futures from the scene's
history, so the requested maneuver was often not among them, and the map-based track builds the route from the lane
graph instead. The MTR track continues in Doh's repository; the team did not drop MTR.

Outside the scope of the current system: other road users, the colour of traffic lights, right-of-way decisions,
vehicle dynamics, and a real vehicle.
