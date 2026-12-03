# Public-source replay eval (recorded once, replayed offline)

Generated: 2026-12-03T04:38:16+00:00 - as_of 2026-12-03 - replay deterministic: True

- Eval set: 58 rows (32 flagged wrong-company risk), sha256 `cd85da9bc8fbdcd1...`
- Snapshot: `data/public_snapshot_20261203.json` sha256 `c718688260b7faaa...`
- Sources: SEC EDGAR (US gov public data), GLEIF (public data), Wikidata (CC0)

| variant | answered | abstained | fields | correct | precision | wrong-company | ECE before | ECE after |
|---|---|---|---|---|---|---|---|---|
| naive_name | 0 | 58 | 0 | 0 | None | 0 | None | None |
| product | 57 | 1 | 171 | 171 | 1.0 | 0 | 0.0795 | 0.0 |
| offline_domain | 58 | 0 | 232 | 232 | 1.0 | 0 | 0.0795 | 0.0 |
| offline_facts | 56 | 2 | 177 | 177 | 1.0 | 0 | 0.0808 | 0.0 |

## product calibration (171 scored fields)
Note: calibrator fitted and scored on the same eval set: after numbers measure fit, not held-out generalisation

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
| 0.9-1.0 | 171 | 0.9205 | 1.0 |

### after (isotonic fit)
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
| 0.9-1.0 | 171 | 1.0 | 1.0 |


## offline_domain calibration (232 scored fields)
Note: calibrator fitted and scored on the same eval set: after numbers measure fit, not held-out generalisation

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
| 0.9-1.0 | 232 | 0.9205 | 1.0 |

### after (isotonic fit)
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
| 0.9-1.0 | 232 | 1.0 | 1.0 |


## offline_facts calibration (177 scored fields)
Note: calibrator fitted and scored on the same eval set: after numbers measure fit, not held-out generalisation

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
| 0.7-0.8 | 6 | 0.7762 | 1.0 |
| 0.8-0.9 | 0 | None | None |
| 0.9-1.0 | 171 | 0.9242 | 1.0 |

### after (isotonic fit)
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
| 0.9-1.0 | 177 | 1.0 | 1.0 |


Rows with a WRONG_ENTITY bind in any variant: 0
