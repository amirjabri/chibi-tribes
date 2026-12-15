# The five-minute tour

One command runs the three deterministic demonstrations and prints the studio
commands for the interactive half:

```bash
python demo/tour.py
```

Every line quoted below is printed by that command; `tests/test_tour.py`
asserts it.

## 1. The compiler: eight Ostrom invariants, measured

```text
topology bioregion_mesh  nodes=3 edges=3 sensors=2
  boundary         PASS
  congruence       PASS
  vector_choice    PASS
  telemetry        PASS
  sanctions        PASS
  pareto_gate      PASS
  regional_barrier PASS
  anti_contagion   PASS
  h_series         [-1.589286, -1.576421, -0.99927, -0.253072, 0.052519]
```

## 2. The field demos: four smart-grid scenarios

```text
PASS  100 A panel breaker guard      116.75 A peak -> 80.00 A certified, EV 14.00 A (duty 23.33 %)
PASS  allostatic solar islanding     certified at SOC 0.6941 after 13 attempt(s); worst point -1.090284 (+0.209639 vs reactive)
PASS  multi-suite LoRa mesh          2 frames / 380 bytes, 2 decisions, 0 cascade, radio cut survived
PASS  HVAC thermal guardrail         no plan exceeds 0.05/tick, comfort held, certified: harsh_full_on, staged_ramp
4/4 scenarios passed
```

## 3. The library: a conserved-flow DAG, four ticks

```text
key:      solar_battery
title:    Solar array feeding a battery buffer
nodes:    ['solar', 'battery']
issues:   none -- the graph passed validate_dag()
safe:     True
monotone: True
target:   0.05
drift:             +0.000000001000  (tolerance 1e-6)
```

## 4. The studio (interactive)

```bash
python -m backend --serve            # http://127.0.0.1:8765/
#   /              radical-algebra studio
#   /?demo=1       silent demo: every word suppressed
#   /?selftest=1   in-browser render self-test
```

The studio route is the only part that needs a browser; the tour deliberately
leaves it to you.

## 5. The whole gate

```bash
python -m unittest discover -s tests
```
