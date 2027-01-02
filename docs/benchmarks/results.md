# RelayIQ cost benchmark (measured on seeded synthetic data)

Generated: 2027-01-02T13:13:35+00:00  ·  seed 42  ·  431 contacts, 15% duplicate submissions

> Simulated providers (deterministic personalities). Normalization, reconciliation, confidence scoring and staleness thresholds are the production engine code; the cache, the pre-filters and the static route table are benchmark-local stand-ins for the production services. Quality is scored against known synthetic truth.

| Strategy | Provider calls | Cost (credits) | Fill rate | Precision vs truth | True usable deliveries | Unique true usable contacts | Cost / usable delivery | Cost / unique usable contact | Review load | Filtered |
|---|---|---|---|---|---|---|---|---|---|---|
| naive | 990 | 2886.8 | 0.9221 | 0.682 | 218 | 193 | 13.242 | 14.958 | 0 | 0 |
| cache_only | 862 | 2514.6 | 0.9221 | 0.682 | 218 | 193 | 11.535 | 13.029 | 0 | 0 |
| filter_cache | 456 | 1318.6 | 0.9221 | 0.682 | 218 | 193 | 6.049 | 6.832 | 0 | 235 |
| static_routing | 473 | 987.8 | 0.9317 | 0.773 | 243 | 212 | 4.065 | 4.659 | 4 | 235 |
| relayiq_full | 594 | 1097.8 | 0.924 | 0.7836 | 236 | 205 | 4.652 | 5.355 | 11 | 235 |
| dynamic_routing | 932 | 1329.8 | 0.9212 | 0.7276 | 224 | 198 | 5.937 | 6.716 | 9 | 235 |

Deliveries and contacts: the stream is 495 submissions of 431 contacts. A contact submitted twice is two deliveries and one contact. "True usable deliveries" counts every delivery; "Unique true usable contacts" counts each contact once, so repeats cannot raise it.

Cost per usable lead, naive ÷ strategy (higher is better):

| Strategy | Per usable delivery | Per unique usable contact |
|---|---|---|
| cache_only | 1.15× | 1.15× |
| filter_cache | 2.19× | 2.19× |
| static_routing | 3.26× | 3.21× |
| relayiq_full | 2.85× | 2.79× |
| dynamic_routing | 2.23× | 2.23× |

**Headline (this run):** full RelayIQ spent 1097.8 credits vs 2886.8 naive — **62% lower spend** — at 0.7836 field precision vs naive's 0.682.

Notes: review-queue records are conservatively excluded from RelayIQ's usable-lead count (human review is not simulated). Provider costs/latencies are simulator parameters, not real vendor pricing.
