# Model card: shop_model version 2

| | |
|---|---|
| Model | `shop_model`, version 2, alias `champion` |
| What it predicts | The probability that a listed item sells, based on its price |
| Algorithm | Logistic regression (scikit-learn), seed 42 |
| Trained from | Run `b57df49fca4e4642a5cdbdd09adb442f`, commit `db89f1e` |
| Owner | Romey Bajada |
| Card written | 22-11-2026 |

## Intended use

**Who uses it, and for what.** The person setting the price of a new listing in the shop.
Before choosing a price, they ask the model how likely an item at that price is to sell,
and pick a price whose chance of selling they are comfortable with. A probability of 0.75
means that, among similar listings at that price since the premium launch, about three in
four sold. It is an estimate for one shop, not a promise for one item.

**A tool, not a replacement.** The model sees only the price. It knows nothing about the
item's condition, its category, the season or what competitors charge, and the person
pricing the item does. The model therefore informs the decision; the person makes it and
remains accountable for the price chosen.

**It must not be used for:**

- **Judging staff or customers.** A low probability says nothing about a seller's effort
  or a buyer's behaviour: the model only knows the price, so blaming people for its output
  would be unfair and wrong.
- **Prices outside the training range, or other shops and products.** It learned from one
  shop's listings priced €8.28 to €68.65 before VAT, in August 2026. Above that range, or
  for another shop or a different kind of product, it is extrapolating, and its
  probabilities have no evidence behind them.
- **Setting prices automatically.** With no person checking, nothing would catch the
  factors the model cannot see.

## Data

| | Training | Holdout |
|---|---|---|
| File | `data/prices_v2.csv` | `data/holdout.csv` |
| Rows | Listings from 3 August 2026 to 30 August 2026: 60 in the window, 48 fitted (train_model holds back a random 20 %) | 120 listings from 31 August 2026, the eight weeks after training |
| SHA-256 | `3204454704...` (full value: `data_sha256` tag on the run) | `6f9f166ef89f71275397fdd2a8d5c5f3ce9544a79775944278824963aa072ec1` |
| Price range | €8.28 to €68.65 before VAT (€9.77 to €81.01 with VAT at 18 %) | €4.50 to €63.53 before VAT |

**Why training starts on 3 August 2026.** The premium range launched that day, and
buyers' behaviour changed with it, so older listings describe a different market. The
date was fixed by that business event before any model was scored, not chosen because it
gave the best holdout result. A run trained on every row before the holdout scored 0.617
and failed the gate, which is consistent with older rows misleading the model.

**What the data lacks.** The model uses only the price. It does not know the item's
condition, what competitors charge for something similar, or the season: four weeks of
August cannot show how sales change through the year. The data does include a
description of each item, but the model does not use it, so it cannot tell one kind of
product from another.

**Checking the data.** The SHA-256 fingerprint identifies the exact file the model
learned from: changing a single row changes it completely. To check that a copy of
`prices_v2.csv` is the one this model was trained on, run
`shasum -a 256 data/prices_v2.csv` and compare the result with the run's `data_sha256` tag.

## Metrics

Scored once on the frozen holdout, which the model never trained on.

| Metric | Value |
|---|---|
| Accuracy (gate metric) | 0.767, 95 % interval 0.683 to 0.842 |
| Gate threshold | 0.70 |
| Baseline (always predict the majority class) | 0.633 |
| Precision / recall / F1 | 0.779 / 0.882 / 0.827 |
| ROC-AUC | 0.829 |

**The gate.** The model passed: 0.767 on the holdout against a threshold of 0.70, set as
`gate_threshold` in `config/config.yaml`. But the holdout has only 120 rows, so the score
is uncertain: on another 120 listings it could plausibly fall anywhere from 0.683 to
0.842. The lower end is below 0.70, so the pass is real but does not prove the model's
true accuracy is above the threshold. Changing the threshold needs a written argument,
not a quiet edit.

**Better than guessing.** Always predicting the most common outcome scores 0.633. The
whole interval lies above that, so the price genuinely helps the prediction.

**The mistakes it makes.** Recall (0.882) is higher than precision (0.779): the model
finds most items that will sell, but when it is wrong it is more often saying an item
will sell when it will not. It leans optimistic. Someone relying on it without thought
would price some items too high and see them go unsold, so a high probability should be
read with some caution.

## Limitations

- **Few examples.** The model was fitted on 48 listings. It learns only two numbers from
  the price, so it has little room to memorise noise, but with so few examples those
  numbers could have come out noticeably different from another 48 listings. Its
  probabilities are rough estimates, as the wide interval under Metrics shows.
- **Outside the training range it is guessing.** It learned from prices of €8.28 to
  €68.65 before VAT (€9.77 to €81.01 with VAT, the scale the model itself sees). Asked
  about €100, or €4, it still returns a probability, with no warning, by extending its
  curve beyond the data. Those probabilities have no evidence behind them.
- **One feature.** Two items at the same price get the same probability, whatever they
  are. Everything listed under "What the data lacks" is invisible to it.
- **It assumes VAT at 18 %.** Training and serving both add VAT at the rate in
  `config/config.yaml`. If the rate changes, the model must be retrained with the new
  rate, or it will see prices on a different scale from the one it learned.
- **The market moves on.** It describes buyers in August 2026. A change of season, or
  another shift in behaviour like the premium launch, will make it describe a market
  that no longer exists, without any error to show it.

## Monitoring

**What to watch.** The input-price histogram and the average input price on the
**Model service** dashboard in Grafana (http://localhost:3000). Training prices averaged
about €38 before VAT. If the histogram shifts right and the average climbs well above
that, customers are asking about prices the model knows little about.

**When to act.**

| Signal | Trigger | Action |
|---|---|---|
| Prices above the training range | More than 10 % of a week's requests above €68.65 (before VAT) | Retrain on recent listings that include those prices |
| Accuracy on real outcomes | Once sales are known, accuracy on the last four weeks of predictions (probability of 0.5 or more counted as "will sell") falls below 0.70, the gate threshold | Retrain; meanwhile consider rolling back |
| VAT rate | The legal rate differs from `vat_rate` in config.yaml | Update the rate, retrain and register a new version |

The dashboard's price buckets jump from €60 to €80, so the first trigger is checked
exactly against the predictions table:

```sql
SELECT round(100.0 * avg((price > 68.65)::int), 1) AS percent_above_range
FROM predictions WHERE created_at > now() - interval '7 days';
```

Real outcomes are the strongest signal: the inputs show what the model is asked, but
only the items that did or did not sell show whether it is still right.

## Rollback

**Who may move the champion alias.** The model owner, named at the top of this card. If
the owner cannot be reached and predictions are clearly wrong, the engineer on call may
roll back to the `challenger` and must tell the owner straight away. Whoever moves the
alias records why: in MLflow, under **Models**, `shop_model`, the version now serving,
add a tag `rollback_reason` with the date and the reason.

**When to roll back, and when to retrain.**

- **Roll back** when this version is the problem and an earlier one was fine: for
  example, accuracy on real outcomes drops soon after it became champion.
- **Retrain** when the world has moved past every version: prices above the training
  range (version 1 also tops out at €68.65, so rolling back does not help), a new VAT
  rate, or a new season.

**How to roll back.** From the project folder, with the virtual environment active and
MLflow running:

```bash
shop-registry show            # which version holds which alias
make champion V=1             # point champion at version 1 and restart the API
curl localhost:8888/ready
curl -X POST localhost:8888/predict -H "Content-Type: application/json" -d '{"price": 40}'
```

It worked if `/ready` answers
`{"ready":true,"model_version":"shop_model/1","app_version":"0.6.0"}` and the prediction
says `"model_version":"shop_model/1"` (probability 0.418 for €40, where version 2 gives
0.554). No image is rebuilt and the code version stays the same. If `/ready` answers 503,
the API is still loading: wait a few seconds; if it persists, check that MLflow is
running (`docker compose ps`). To undo the rollback, `make champion V=2`.
