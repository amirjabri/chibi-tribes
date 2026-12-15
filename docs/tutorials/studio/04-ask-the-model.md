# 04 — Ask the model, then let the engine judge it

**Goal:** configure a provider, request a model-authored plan, and read exactly
how much of it the verifier accepted.

## 1. Configure a provider

Nothing is required for the rest of this tutorial to *run* — without a key the
engine simply returns its deterministic plan and says so. To use a model, put a
key in `.env` (git-ignored):

```bash
# option A: OpenRouter (default)
OPENROUTER_API_KEY=sk-or-v1-...
URP_LLM_MODEL=deepseek/deepseek-chat

# option B: DeepSeek directly
URP_LLM_BASE_URL=https://api.deepseek.com
URP_LLM_MODEL=deepseek-flash
URP_LLM_API_KEY=sk-...
URP_LLM_THINKING=1
URP_LLM_EFFORT=low
```

Restart the server. `/api/llm/health` reports `configured` plus a *masked* key —
no route ever echoes the key itself.

## 2. Request a model plan

```bash
curl -s -X POST http://127.0.0.1:8765/api/glyph/trace \
  -H 'Content-Type: application/json' \
  -d '{"preset": "watershed", "use_llm": true, "prompt": "groundwater vs irrigation entitlement"}' \
| python -c "
import json,sys
p = json.load(sys.stdin)
plan = p['plan']
print('source  :', plan['source'])
print('attempts:', plan['attempts'], 'warnings:', plan['warnings'])
print('forms   :', [s['form'] for s in plan['steps']])
print('h       :', [round(s['h'], 3) for s in p['trace']['steps']])
print('prov    :', {k: v for k, v in plan['provenance'].items() if k != 'reasoning_preview'})
"
```

A run from this repository looked like:

```text
source  : llm
attempts: 1 warnings: []
forms   : ['form_8', 'form_5', 'form_10', 'form_6']
h       : [-1.349, -0.773, -0.522, 0.058]
prov    : {'provider': 'https://openrouter.ai/api/v1', 'model': 'deepseek/deepseek-chat',
           'thinking': False, 'reasoning_chars': 0, 'reasoning_sha256': ''}
```

## 3. Read the three status fields

| field | meaning |
|---|---|
| `source` | `llm` if the model's plan survived the gate, `deterministic` if it did not |
| `attempts` | `1` on first acceptance, `2` when the repair retry was used |
| `warnings` | why a plan was rejected; the deterministic fallback always says so |

`source: "deterministic"` is not an error — it is the harness refusing to pass a
model's plan off as verified when it is not.

## 4. See a rejection

The fastest way to see the gate bite is the adversarial ablation:

```bash
python -m experiments.ablate --adversarial --presets lab
```

The model returns four *legal* steps that change nothing. They parse, they name
real glyphs, and a pipeline that treated "valid JSON" as safety would accept
them. The engine rejects them:

```text
final h -0.660676 does not clear the barrier; target h 0.050 not reached
```

The rejection is fed back for **one** repair attempt; if the second plan also
fails, the deterministic chain is returned instead.

## 5. What the model may not do

It may not send `h`, `score`, `cbf`, `weight`, `probability`, `stock_delta` or
any unknown key — those are rejected before the engine reads them. It may not
name a glyph outside the 24-glyph vocabulary. It may not move more than 25 % of
the mediator reservoir in one step (`draw ≤ 0.25`).

With thinking mode on, the provider's `reasoning_content` is stored as
**provenance** only: character count, a 600-character preview and a SHA-256. It is
never parsed, and never becomes a number.

Next: [05 — run the ablation](05-run-the-ablation.md).
