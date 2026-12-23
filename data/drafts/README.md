# How to fill in drafts

This folder holds objects that are not in the game yet. While a file lies in this
folder, the build does not see it at all. It reaches the game only through the
`promote` command, and only if it passes the check.

## Easiest: the form

```bash
python3 tools/verify_ui.py
```

It opens `http://127.0.0.1:8765` — the queue on the left, the form on the right.
Destinations there are checkboxes built from `data/places.json`, so there is no
way to mistype a container id. Check errors show under the form at once, and
the “save and move into the game” button does nothing until the object passes
them. The files written are the same ones — the form is just an editor on top of
the JSON, not a separate store.

The form listens on 127.0.0.1 only and does not face outward.

Below is the same by hand, if an editor suits you better.

## What to do, step by step

**Step 1. Look at the queue.**

```bash
python3 tools/drafts.py list
```

Shows every draft and what each one is missing.

**Step 1a. Once — ask the machine to propose the obvious.**

```bash
python3 tools/drafts.py propose
```

Where an AWM destination maps unambiguously onto a game container (Restmüll,
Papier, Bio, Altkleider, Sperrmüll, Problemabfall), the `destinations` field fills
itself in and the file gets a `_destinations_proposed` note. The Wertstoffhof and
the Wertstoffinsel hold several containers each — there the choice stays yours.

This is a proposal, not a verification: you still sign it after opening the
page. If you have read it and disagree, correct it.

About the “variant code” field: the player never sees it; the engine needs it to
tell versions of an object apart inside the file. It fills itself in from the
variant's name — touch it only if you want a name of your own.

**Step 2. Open one file.** For example `data/drafts/backpapier.json`.
Take them one at a time; do not try to fill in everything at once.

**Step 3. Open the link in the `source.url` field** and read the entry on the AWM
site. The page itself, not only what has already been filled into the file: that
was filled in by machine from the snapshot and is there only to save you a search.

**Step 4. Fill in five places in the file.** Everything that starts with an
underscore (`_todo`, `_awm_tip`, `_awm_notes`) is a hint for you; there is no need
to edit it, and it never reaches the game.

1. `labels` — the object's name in the other languages: `en`, `ru`, `uk`.
2. `variants[0].labels` — what the variant is called. If there is one obvious
   variant, write the same as the name, or a short qualifier.
3. `variants[0].destinations` — **where the object goes in the game**. These are
   container ids from `data/places.json`, not AWM's destinations. The allowed list:
   `restmuell`, `papier`, `bio`, `gelbe_tonne`,
   `pfandautomat`, `batteriebox`, `elektro_ruecknahme`,
   `glas_weiss`, `glas_gruen`, `glas_braun`, `altkleider`, `kunststoff`, `metall`,
   `elektroschrott`, `batterien`, `sperrmuell`,
   `giftmobil`, `problemstoffannahme`.
   If several places are right, list them all: the game accepts any of them and
   names the others.
4. `explanation` — why, in every language: `de`, `en`, `ru`, `uk`. One or two
   sentences.
   This is the **object's general explanation**: what matters here at all and, if
   there are several variants, how they differ. A variant and a part have
   explanation fields of their own — optional. Fill them in when the “why here”
   differs between variants: a can with a deposit and one without go where they
   go for different reasons, and one sentence does not explain both. The game
   shows everything there is, from the specific to the general.
   If you would rather not write German, write a note in any language in the
   `_note` field, and Claude writes the texts in all four.
5. `source.verified_by` — your name, `source.verified_on` — today's date in the
   form `2026-08-24`.

If the file has a `sources` block (a second source — a legal norm), it needs a
signature too: this object is taken back by shops under federal law, and that is
a separate claim, confirmed separately.

**Step 5. Move it into the game.**

```bash
python3 tools/drafts.py promote backpapier
```

If it fails the check, it says what exactly is wrong and the file stays here.

**Step 6. Make sure the build is clean.**

```bash
python3 tools/build_data.py --check
```

## What a filled-in file looks like

Before:

```json
  "labels": { "de": "Backpapier", "en": "" },
  "variants": [
    { "id": "standard", "kind": "simple",
      "labels": { "de": "", "en": "" }, "destinations": [] }
  ],
  "explanation": { "de": "", "en": "" },
  "source": { ..., "verified_by": "", "verified_on": "" }
```

After:

```json
  "labels": { "de": "Backpapier", "en": "Baking paper" },
  "variants": [
    { "id": "standard", "kind": "simple",
      "labels": { "de": "beschichtet", "en": "coated" },
      "destinations": ["restmuell"] }
  ],
  "explanation": {
    "de": "Backpapier ist mit Silikon beschichtet und lässt sich nicht recyceln.",
    "en": "Baking paper is silicone-coated and cannot be recycled."
  },
  "source": { ..., "verified_by": "sergei", "verified_on": "2026-08-24" }
```

`destinations` here is what the snapshot suggests. You must confirm it by opening
the page: the snapshot is derived by machine and goes wrong exactly where a
mistake is hardest to notice.

## A test build for engine development

While objects are unsigned, the game still needs something to be debugged on:

```bash
python3 tools/build_data.py --fixtures
```

Such a build takes unsigned drafts, marks every object `"unverified": true` and
the whole build `"fixture": true`. It cannot be published: `publish.py` refuses.
It is a test build, not a release.

## What not to do

- Do not fill in `destinations_at_verification` — it is a snapshot of AWM's answer
  on the day of verification; the tool sets it, and it is what later catches a
  change in the rules.
- Do not set `verified_on` without opening the page. No code check catches this —
  the whole value of the project rests on it.
- Do not edit the underscore fields.

## Three kinds of source

- `awm` — an Abfalllexikon entry: it has a key, and the build checks it against the
  snapshot, catching rule changes.
- `page` — an ordinary AWM page that the lexicon does not have: what stands on the
  island, what moves where in 2027. It has no key; the page title stands in for it.
- `law` — a norm of federal law: shops taking back batteries and electronics rests
  on it, not on AWM.

One object may have several, and each is signed separately.

## If the object is not in the lexicon

It happens: deposit packaging is not in the Abfalllexikon at all, because it is
not waste. Such a draft is created separately and cites the law:

```bash
python3 tools/drafts.py new-law --id pfandflasche_einweg --tier 2 \
  --term "Einwegflasche mit Pfand (PET)" --reference "VerpackDG § 46" \
  --url "https://www.gesetze-im-internet.de/verpackdg/__46.html"
```

## A new draft from the lexicon

```bash
python3 tools/drafts.py new zeitung-zeitschrift-illustrierte --tier 1 --id zeitung
python3 tools/drafts.py new batterien-knopfzellen --tier 2 --id batterien \
  --law "BattDG § 14" --law-url "https://www.gesetze-im-internet.de/battdg/__14.html"
```

The key is the `key` field in the `data/verified/lexikon-*.json` snapshot. Get the
key wrong and the tool suggests similar ones.
