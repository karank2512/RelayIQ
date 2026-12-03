# Held-out replay eval (harder set, frozen calibrator)

Generated: 2026-12-03T10:09:45+00:00 - as_of 2026-12-03 - replay deterministic: True

- Held-out eval set: 84 rows (72 flagged wrong-company risk), sha256 `7c3d18062547059ab2b3287b1fcf06271c9e39549f9c4d0722f89d8c8994f722`
- Held-out snapshot: `data/heldout_snapshot_20261203.json` sha256 `2820720a1f02f41a61544b885385db8307d11e224c800ab602a321e12d30dd9e`
- Calibrator fit: first eval set `data/company_eval_set.json` (sha256 `cd85da9bc8fbdcd1cb90e45f49eb1397853fbd4afee8b3e66ede2c2168516e65`) + its snapshot (sha256 `c718688260b7faaa53b31c01b84749aa051d95b5fed29fab128a3646774fe3da`); fitted there only, applied unchanged here
- Sources: SEC EDGAR (US gov public data), GLEIF (public data), Wikidata (CC0); the snapshot is a one-time curated recording of the public registries (hand-authored like the first set's; several rows verified live on 2026-12-03, see _curation notes), everything replays offline

| variant | answered | abstained | fields | correct | precision | wrong-company | ECE before | ECE after (held-out) |
|---|---|---|---|---|---|---|---|---|
| naive_name | 0 | 84 | 0 | 0 | None | 0 | None | None |
| product | 75 | 9 | 225 | 223 | 0.9911 | 0 | 0.0706 | 0.0089 |
| offline_domain | 78 | 6 | 312 | 310 | 0.9936 | 1 | 0.0731 | 0.0064 |
| offline_facts | 83 | 1 | 268 | 259 | 0.9664 | 4 | 0.0502 | 0.0336 |

Note: 'ECE before' is the raw (uncalibrated) rules-v1 score on held-out rows; 'ECE after' is the first-set-fitted isotonic calibrator applied unchanged to the same held-out rows. No parameter was fitted on or tuned to this set.

## product calibration (225 scored fields)
Note: calibrator fitted on the FIRST eval set only and applied unchanged here: 'after' measures held-out generalisation (fitted on 171 first-set pairs)

### before (raw rules-v1)
| bucket | n | mean confidence | accuracy |
|---|---|---|---|
| 0.0-0.1 | 0 | None | None |
| 0.1-0.2 | 0 | None | None |
| 0.2-0.3 | 0 | None | None |
| 0.3-0.4 | 0 | None | None |
| 0.4-0.5 | 0 | None | None |
| 0.5-0.6 | 0 | None | None |
| 0.6-0.7 | 0 | None | None |
| 0.7-0.8 | 0 | None | None |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 225 | 0.9205 | 0.9911 |

### after (first-set calibrator, unchanged)
| bucket | n | mean confidence | accuracy |
|---|---|---|---|
| 0.0-0.1 | 0 | None | None |
| 0.1-0.2 | 0 | None | None |
| 0.2-0.3 | 0 | None | None |
| 0.3-0.4 | 0 | None | None |
| 0.4-0.5 | 0 | None | None |
| 0.5-0.6 | 0 | None | None |
| 0.6-0.7 | 0 | None | None |
| 0.7-0.8 | 0 | None | None |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 225 | 1.0 | 0.9911 |


## offline_domain calibration (312 scored fields)
Note: calibrator fitted on the FIRST eval set only and applied unchanged here: 'after' measures held-out generalisation (fitted on 232 first-set pairs)

### before (raw rules-v1)
| bucket | n | mean confidence | accuracy |
|---|---|---|---|
| 0.0-0.1 | 0 | None | None |
| 0.1-0.2 | 0 | None | None |
| 0.2-0.3 | 0 | None | None |
| 0.3-0.4 | 0 | None | None |
| 0.4-0.5 | 0 | None | None |
| 0.5-0.6 | 0 | None | None |
| 0.6-0.7 | 0 | None | None |
| 0.7-0.8 | 0 | None | None |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 312 | 0.9205 | 0.9936 |

### after (first-set calibrator, unchanged)
| bucket | n | mean confidence | accuracy |
|---|---|---|---|
| 0.0-0.1 | 0 | None | None |
| 0.1-0.2 | 0 | None | None |
| 0.2-0.3 | 0 | None | None |
| 0.3-0.4 | 0 | None | None |
| 0.4-0.5 | 0 | None | None |
| 0.5-0.6 | 0 | None | None |
| 0.6-0.7 | 0 | None | None |
| 0.7-0.8 | 0 | None | None |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 312 | 1.0 | 0.9936 |


## offline_facts calibration (268 scored fields)
Note: calibrator fitted on the FIRST eval set only and applied unchanged here: 'after' measures held-out generalisation (fitted on 177 first-set pairs)

### before (raw rules-v1)
| bucket | n | mean confidence | accuracy |
|---|---|---|---|
| 0.0-0.1 | 0 | None | None |
| 0.1-0.2 | 0 | None | None |
| 0.2-0.3 | 0 | None | None |
| 0.3-0.4 | 0 | None | None |
| 0.4-0.5 | 0 | None | None |
| 0.5-0.6 | 0 | None | None |
| 0.6-0.7 | 0 | None | None |
| 0.7-0.8 | 21 | 0.7033 | 1.0 |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 247 | 0.9343 | 0.9636 |

### after (first-set calibrator, unchanged)
| bucket | n | mean confidence | accuracy |
|---|---|---|---|
| 0.0-0.1 | 0 | None | None |
| 0.1-0.2 | 0 | None | None |
| 0.2-0.3 | 0 | None | None |
| 0.3-0.4 | 0 | None | None |
| 0.4-0.5 | 0 | None | None |
| 0.5-0.6 | 0 | None | None |
| 0.6-0.7 | 0 | None | None |
| 0.7-0.8 | 0 | None | None |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 268 | 1.0 | 0.9664 |


## Every error, by variant

### naive_name (0 errors)
- none

### product (2 errors)
- `ge` GE: hq_city wrong - emitted 'Boston', truth ['Cincinnati', 'Evendale'] - emitted 'Boston' from wikidata (confidence 0.9205); truth accepts ['Cincinnati', 'Evendale']; case rebrand; entity check on source: unverified; trap: 'GE' and ge.com are the legacy name/domain of the company now called GE Aerospace; GE Vernova and GE HealthCare are separate listed companies that also claim the GE name
- `ge` GE: hq_state wrong - emitted 'Massachusetts', truth ['OH', 'Ohio'] - emitted 'Massachusetts' from wikidata (confidence 0.9205); truth accepts ['OH', 'Ohio']; case rebrand; entity check on source: unverified; trap: 'GE' and ge.com are the legacy name/domain of the company now called GE Aerospace; GE Vernova and GE HealthCare are separate listed companies that also claim the GE name

### offline_domain (3 errors)
- `ge` GE: wrong_entity on wikidata (bound Q152591, asserted Q125408335) - bound wikidata record Q152591 but the row asserts Q125408335; emitted ['founded_year', 'hq_city', 'hq_state', 'root_domain'] from the wrong company. trap: 'GE' and ge.com are the legacy name/domain of the company now called GE Aerospace; GE Vernova and GE HealthCare are separate listed companies that also claim the GE name
- `ge` GE: hq_city wrong - emitted 'Boston', truth ['Cincinnati', 'Evendale'] - emitted 'Boston' from wikidata (confidence 0.9205); truth accepts ['Cincinnati', 'Evendale']; case rebrand; this field came from a WRONG_ENTITY bind; trap: 'GE' and ge.com are the legacy name/domain of the company now called GE Aerospace; GE Vernova and GE HealthCare are separate listed companies that also claim the GE name
- `ge` GE: hq_state wrong - emitted 'Massachusetts', truth ['OH', 'Ohio'] - emitted 'Massachusetts' from wikidata (confidence 0.9205); truth accepts ['OH', 'Ohio']; case rebrand; this field came from a WRONG_ENTITY bind; trap: 'GE' and ge.com are the legacy name/domain of the company now called GE Aerospace; GE Vernova and GE HealthCare are separate listed companies that also claim the GE name

### offline_facts (13 errors)
- `prudential-fin` Prudential: wrong_entity on wikidata (bound Q1435127, asserted Q607187) - bound wikidata record Q1435127 but the row asserts Q607187; emitted ['founded_year', 'hq_city', 'hq_state', 'root_domain'] from the wrong company. trap: Prudential Financial (US) and Prudential plc (UK) are unrelated companies sharing the name; prudential.com is the US insurer
- `prudential-fin` Prudential: root_domain wrong - emitted 'prudentialplc.com', truth ['prudential.com'] - emitted 'prudentialplc.com' from wikidata (confidence 0.9205); truth accepts ['prudential.com']; case same_name; this field came from a WRONG_ENTITY bind; trap: Prudential Financial (US) and Prudential plc (UK) are unrelated companies sharing the name; prudential.com is the US insurer
- `prudential-fin` Prudential: founded_year wrong - emitted '1848', truth [1875] - emitted '1848' from wikidata (confidence 0.9205); truth accepts [1875]; case same_name; this field came from a WRONG_ENTITY bind; trap: Prudential Financial (US) and Prudential plc (UK) are unrelated companies sharing the name; prudential.com is the US insurer
- `pandora` Pandora: wrong_entity on wikidata (bound Q3559839, asserted Q827758) - bound wikidata record Q3559839 but the row asserts Q827758; emitted ['founded_year', 'hq_city', 'hq_state', 'root_domain'] from the wrong company. trap: Pandora A/S (DK jewelry, pandora.net) vs Pandora Media (US music, pandora.com, SiriusXM) - same name, different countries and industries
- `pandora` Pandora: hq_state wrong - emitted 'California', truth ['Capital Region', 'Capital Region of Denmark', 'Hovedstaden', 'Denmark'] - emitted 'California' from wikidata (confidence 0.9205); truth accepts ['Capital Region', 'Capital Region of Denmark', 'Hovedstaden', 'Denmark']; case same_name; this field came from a WRONG_ENTITY bind; trap: Pandora A/S (DK jewelry, pandora.net) vs Pandora Media (US music, pandora.com, SiriusXM) - same name, different countries and industries
- `pandora` Pandora: root_domain wrong - emitted 'pandora.com', truth ['pandora.net', 'pandoragroup.com'] - emitted 'pandora.com' from wikidata (confidence 0.9205); truth accepts ['pandora.net', 'pandoragroup.com']; case same_name; this field came from a WRONG_ENTITY bind; trap: Pandora A/S (DK jewelry, pandora.net) vs Pandora Media (US music, pandora.com, SiriusXM) - same name, different countries and industries
- `pandora` Pandora: founded_year wrong - emitted '2000', truth [1982] - emitted '2000' from wikidata (confidence 0.9205); truth accepts [1982]; case same_name; this field came from a WRONG_ENTITY bind; trap: Pandora A/S (DK jewelry, pandora.net) vs Pandora Media (US music, pandora.com, SiriusXM) - same name, different countries and industries
- `samsung` Samsung: wrong_entity on wikidata (bound Q1065434, asserted Q207342) - bound wikidata record Q1065434 but the row asserts Q207342; emitted ['founded_year', 'hq_city', 'hq_state', 'root_domain'] from the wrong company. trap: Samsung Electronics (samsung.com) vs Samsung C&T, Samsung SDI, Samsung Life, Samsung Biologics - 'Samsung' names a dozen listed chaebol entities
- `samsung` Samsung: founded_year wrong - emitted '1938', truth [1969] - emitted '1938' from wikidata (confidence 0.9205); truth accepts [1969]; case same_name; this field came from a WRONG_ENTITY bind; trap: Samsung Electronics (samsung.com) vs Samsung C&T, Samsung SDI, Samsung Life, Samsung Biologics - 'Samsung' names a dozen listed chaebol entities
- `reliance-industries` Reliance: wrong_entity on wikidata (bound Q7311031, asserted Q1410524) - bound wikidata record Q7311031 but the row asserts Q1410524; emitted ['founded_year', 'hq_city', 'hq_state', 'root_domain'] from the wrong company. trap: Reliance Industries (IN, ril.com) vs Reliance Inc (US metals) vs Reliance Infrastructure/Reliance Power (IN, different Ambani) - 'Reliance' is dangerously ambiguous
- `reliance-industries` Reliance: hq_state wrong - emitted 'Arizona', truth ['Maharashtra'] - emitted 'Arizona' from wikidata (confidence 0.9205); truth accepts ['Maharashtra']; case same_name; this field came from a WRONG_ENTITY bind; trap: Reliance Industries (IN, ril.com) vs Reliance Inc (US metals) vs Reliance Infrastructure/Reliance Power (IN, different Ambani) - 'Reliance' is dangerously ambiguous
- `reliance-industries` Reliance: root_domain wrong - emitted 'rsac.com', truth ['ril.com'] - emitted 'rsac.com' from wikidata (confidence 0.9205); truth accepts ['ril.com']; case same_name; this field came from a WRONG_ENTITY bind; trap: Reliance Industries (IN, ril.com) vs Reliance Inc (US metals) vs Reliance Infrastructure/Reliance Power (IN, different Ambani) - 'Reliance' is dangerously ambiguous
- `reliance-industries` Reliance: founded_year wrong - emitted '1939', truth [1966, 1973] - emitted '1939' from wikidata (confidence 0.9205); truth accepts [1966, 1973]; case same_name; this field came from a WRONG_ENTITY bind; trap: Reliance Industries (IN, ril.com) vs Reliance Inc (US metals) vs Reliance Infrastructure/Reliance Power (IN, different Ambani) - 'Reliance' is dangerously ambiguous

## Honest caveats

- This set was curated by the same people who wrote the eval tooling; it is not an independent or blind benchmark and no outside raters reviewed the rows.
- n = 84 rows is small; a handful of companies can move precision/ECE by several points.
- This is a replay of recorded public-registry snapshots, not a customer result and not evidence of performance on real traffic.
- Expected answers were recorded from the public sources before the replay was run; several rows (very recent spins/mergers) may drift as registries update.
- The 'entity' block per row is our own assertion of which record the row means; wrong-company counting depends on those assertions being right.
- Reliability tables need spread-out confidence values to say much; if most scores sit in one bucket the table is mostly uninformative.
