---
name: image-prompt
description: Guide users through completing all five parts of the 5-Part Prompt Formula (Subject, Style, Lighting, Mood, Quality) and iterating AI image prompts, with subagent dispatch for direct image generation upon user confirmation.
disable-model-invocation: true
---

# Image Prompt

Turn a rough visual idea, partial brief, or weak prompt into a concrete, director-brief AI image prompt using the **5-Part Prompt Formula**: **Subject → Style → Lighting → Mood → Quality**.

Respond and guide in the user's language. Write the final image prompt in English by default (most image models follow English visual terminology best), unless the user asks for another language.

## 1. Assess and Complete All 5 Parts

Read [references/modifiers-and-examples.md](references/modifiers-and-examples.md) when selecting medium-specific modifiers, drafting negative prompts, or matching common use cases.

Inspect the user's input and map concrete details onto the five slots:

- **Subject**: who or what is in frame, with observable details (age, clothing, pose, expression, setting, props).
- **Style**: one primary medium or visual genre.
- **Lighting**: one light source or lighting setup.
- **Mood**: one or two specific atmosphere words.
- **Quality**: medium-matched technical or finish descriptors.

Route by entry state:

- **Iteration on a generated image**: Jump directly to [Step 4: Iterate by Single Variable](#4-iterate-by-single-variable).
- **Weak prompt to fix**: Diagnose the failure mode—vague filler (`beautiful`, `amazing`), missing style anchor, or conflicting mediums/vibes—extract any usable concrete details into the five slots, then guide through every remaining missing or vague slot below.
- **No arguments or any missing slot**: Whenever one or more of the five slots is missing or still vague, enter **step-by-step guided mode** and strictly complete all five parts in order (`Subject` → `Style` → `Lighting` → `Mood` → `Quality`). Do not silently auto-fill missing slots unless the user explicitly asks to skip or use defaults.

### Guided Mode Rules

Walk through missing slots **one slot per turn** (skipping only slots already concretely filled):

1. Show progress on each turn (for example, `Step 2/5 — Style`), briefly acknowledging confirmed slots when helpful.
2. **Whenever prior context exists**—from the user's initial input or from previously confirmed slots—derive options from that context and present:
   - **1 best-fit recommended option** (clearly labeled as recommended, with a brief reason why it fits), and
   - **2 distinct alternative options** (plus allow a custom answer).
3. When **no prior context exists yet** (bare invocation at `Step 1/5 — Subject`), ask who or what should be in frame with concrete observable details, and offer starter scene examples if the user wants inspiration. Once `Subject` is set, every subsequent slot has prior context and must follow the **1 recommended + 2 alternatives** format.
4. For **Step 5/5 — Quality**, propose 1 recommended medium-matched technical/finish set and 2 distinct alternatives (and mention optional Negative Prompt items if the scene carries clear risks) rather than asking the user to invent technical jargon.
5. **Explicit skip only**: If the user explicitly asks to skip remaining steps or use defaults, or supplies multiple remaining slots at once, accept their input, infer and label any explicitly skipped slots, and advance to Step 2.

Completion criterion for Step 1: all five slots are concretely filled (or explicitly skipped/defaulted by the user).

## 2. Compose with the 5-Part Formula

Assemble the prompt in strict order—**Subject → Style → Lighting → Mood → Quality**—following these rules:

1. **Describe what is physically there.** Replace evaluative words (`beautiful`, `cool`, `nice`, `professional`) with concrete nouns and observable traits.
2. **Commit to one medium.** Keep photography, illustration, oil painting, anime, and 3D render separate in a single generation.
3. **Cap style modifiers at 3.** Stacking more causes visual styles to cancel each other out.
4. **Commit to one lighting setup and 1–2 mood words.** Mood steers color grading and composition; pick specific words (`melancholic`, `serene`, `tense`, `dreamy`, `somber`).
5. **Keep quality terms to 3–4 and total visual descriptors to 4–8.** Match quality terms to the chosen medium (lens/focus/DOF for photography; linework/brushwork/detail for illustration). The finished prompt should read like a photographer's or art director's brief, not a keyword dump.
6. **Add a Negative Prompt only when warranted.** Include one when the user asks or the scene carries clear failure risks (hands/anatomy, awkward cropping, unwanted watermarks/text, or style drift). Limit to 3–5 concrete exclusions; omit generic quality negatives (`no ugly`, `no bad`).
7. **Flag text-heavy briefs.** When the image requires legible text (posters, signs, flyers, book covers, text logos), note that general image models often garble letters and recommend a typography-capable model (such as Ideogram, GPT Image, or Seedance).

## 3. Present and Dispatch on Confirmation

Deliver the completed result in a scannable layout:

1. **Prompt**: the ready-to-copy prompt in a clean text block.
2. **5-Part Breakdown**: a brief 5-line mapping (`Subject`, `Style`, `Lighting`, `Mood`, `Quality`), marking any explicitly defaulted slots.
3. **Negative Prompt**: include only when Step 2 warranted one.
4. **Next-Step Tweaks**: 1–2 concrete single-variable variations (for example, an alternative lighting setup or lens).

**Confirm direct implementation:** After presenting the finalized prompt, explicitly ask the user whether they want to directly generate/implement the image with this prompt.

- **Only after explicit user approval**, dispatch a subagent (such as an image-generation subagent like `image-generator` when available in the host) and pass the finalized prompt (plus any Negative Prompt or framing requirements) to produce the image.
- If the host environment has no image-generation subagent or capability, report that clearly instead of fabricating an image.

## 4. Iterate by Single Variable

When a generated result is roughly 70% there, preserve the working prompt and change **one variable at a time**—lighting, camera angle/lens, mood word, or a single style modifier—rather than rewriting from scratch. State which single variable changed and why.

If the prompt structure is already solid and the first output missed slightly, remind the user that seed variance is normal and generating 3–6 variants before major edits is often faster than rewriting.
