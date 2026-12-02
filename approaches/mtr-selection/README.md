# Language-guided MTR selection (Hyungjun Doh)

This approach has its own public repository:

**<https://github.com/hdoh-ucsd/ece191-language-guided-planning>**

In short, as that repository describes it: a frozen, pretrained MTR model predicts five candidate paths for the
scene; the instruction goes through a Word2Vec intent classifier; the classifier's intent re-ranks the candidates.
Nothing generates a new path: the language only chooses among what MTR predicted. The repository evaluates this
open-loop and in a closed-loop toy simulation.

Code, method details and results are there and are not repeated here. Read the numbers at their source.

## How the two approaches relate

| | MTR selection (Doh) | Map-based planning (this repository) |
|---|---|---|
| Where the path comes from | A learned model's predicted futures | A deterministic planner on the lane map |
| What language does | Re-ranks candidate paths | Becomes ordered discrete actions that the planner executes |
| Needs | Scene history, the pretrained model | Current pose, the lane map |

Both continue in parallel as parts of one team project. The map-based track began with experiments on MTR
candidates too and moved to the lane graph because the requested maneuver was often not among the predicted
futures. That was a decision for that track only. The team did not drop MTR.

A shared comparison needs shared scenes and instructions. The doPlan sets this repository uses are listed by
annotation id in [`evaluation/doplan/data`](../../evaluation/doplan/data), so both approaches can be scored on the
same instructions.
