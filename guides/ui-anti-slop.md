# 6 rules for removing the AI look from your UI

AI-made screens tend to share the same tells: extra badges, long explanations, generic cards and gray, lifeless layouts. These rules show what to ask for instead, with a weak request and a better one for each.

**What you need:** a coding agent and a screen you want to improve. For rule 5, the agent also needs a browser.

If you want an outstanding product, bring a product designer into the process. Even with a clear design language AI gets things wrong, and you need to know how to correct it.

From the post: https://x.com/arielplk/status/2137491497151062072

## 1. Make every element earn its place

The same things show up again and again: small labels above titles (eyebrows), badges and chips nobody asked for. "It's crowded" does not get you closer to what you wanted.

**Weak request:** "It's crowded" or "This is bad"

**Better request:**

```text
Justify every element on the first screen, and remove everything that has no real job.
```

## 2. Show the product instead of explaining it

Many paragraphs on a page are a sign that the AI is explaining the product instead of showing it.

**Weak request:** "Make it shorter"

**Better request:**

```text
Replace the explanation with a real example of what the user gets, and choose one thing the eye should catch first.
```

If one word is left alone on the last line of the title, say that too. It makes the page look unfinished right away.

## 3. Keep what makes your product yours

A colored stripe on top of every card, heavy shadows, generic illustrations, and every product looks the same. If you ask for "modern", the AI will probably remove what is special about yours too.

**Weak request:** "Make it modern"

**Better request:** point it to an existing screen, and ask:

```text
Keep the shapes, borders and colors from this screen. Improve only spacing, typography and alignment.
```

## 4. Say what to remove and where to go

"Clean it up" usually ends in a gray, dead screen. The AI understood what to take away, but nobody told it what to aim for. Say both.

**Weak request:** "Clean it up"

**Better request:**

```text
Remove the colored background, keep one strong color for the main button, and make the contrast in the title stronger.
```

If it is hard to put into words, give it a reference you like.

## 5. Define how it behaves, not only how it looks

A screen can look great in a screenshot and feel broken the moment you touch it.

**Weak request:** one that describes only how the screen looks

**Better request:**

```text
Add a hover state to everything clickable, keep the modal at a fixed size, and use image placeholders so there is no layout shift. Before you say you are done, open a browser, move the mouse over everything and click everything.
```

## 6. Design mobile separately

"Make it work on mobile" often ends in a squeezed desktop page, with the most important content hidden in a sideways scroll.

**Weak request:** "Make it work on mobile"

**Better request:** fill in your own content:

```text
Design mobile separately. These must be seen first: <...>. These move down: <...>. These can be collapsed: <...>. Never make people scroll sideways to reach content.
```

## Copying someone else's skill will not fix your design

Every product has its own character. Describe what you want (hierarchy, spacing, contrast, hover), and put the basics in skills that fit your product.

In the end, AI aims for the average taste it was trained on. To get past the average, you need the taste of a designer who knows the craft.

## Bonus: one review prompt

Use this prompt to check a screen you already have against the six rules. Fill in the reference with a screen from your own product.

```text
Review this screen: <URL or file>. The style reference is: <an existing screen in our product>.
Do not change anything yet. Open it in a browser on desktop and on mobile, hover over and click everything, then list the problems:

1. Elements on the first screen that have no real job.
2. Text that explains the product where a real example could show it, and what the eye catches first.
3. Shapes, borders or colors that do not match the reference.
4. Weak contrast, or no clear main action.
5. Missing hover states, modals that change size, layout shift.
6. On mobile: important content that is hidden, or needs sideways scrolling.

For each problem, say what to remove or change and what to aim for. Wait for my OK before you edit.
```
